"""Letters, waking, listening, and what happens when a chat dies half way."""
import contextlib
import json
import os
import signal
import subprocess
import sys
import time
import unittest

from util import Case, ends, until


class Mail(Case):
    """a listens for itself, x can only be woken from outside."""

    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join()
        self.x = self.chat('acme-1').join()
        self.a.run('inbox')
        self.x.run('inbox')
        self.x.run('end')      # it does not work now: nobody has to put anything off
        self.sent = 0
        self.sent = self.pokes()

    def pokes(self):
        """How often x was woken since the start of the test."""
        return sum(1 for w in self.woken() if w.startswith('acme-1 ')) - self.sent

    def quota(self, *windows):
        with open(os.path.join(self.files, 'quota'), 'w') as f:
            json.dump({'at': self.t, 'windows': [
                {'minutes': m, 'used': u, 'resets': r} for m, u, r in windows]}, f)

    def write(self, sql, *args):
        with contextlib.closing(self.db()) as db, db:
            db.execute(sql, args)

    def state(self, n):
        return self.one('SELECT state FROM letters WHERE message = ?', n)[0]

    def letter(self, chat=None, to=None, *more):
        out = (chat or self.a).run('send', '--to', (to or self.x).name, '做这个', *more)
        return int(out.split('信 ', 1)[1].split(' ', 1)[0])


class Letters(Mail):
    def test_stored_told_read_handled(self):
        n = self.letter()
        self.assertEqual(self.state(n), 'notified')
        self.assertEqual(self.pokes(), 1)
        self.assertIn('-C %s inbox' % self.project, self.woken()[-1])
        self.assertIn('还没读', self.x.run('done', n, code=2))
        self.x.run('inbox')
        self.assertEqual(self.state(n), 'read')
        self.assertIn('上次没做完', self.x.run('inbox'))
        self.x.run('done', n)
        self.x.run('done', n)
        self.assertEqual(self.state(n), 'handled')
        self.assertIn('没有信', self.x.run('inbox'))
        self.assertIn('不是给你的', self.a.run('done', n, code=2))

    def test_information_wakes_nobody_and_needs_nothing(self):
        n = self.letter(None, None, '--info')
        self.later(5000)
        self.a.run('state')
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 0)
        self.assertIn('只是知会', self.x.run('inbox'))
        self.assertEqual(self.state(n), 'handled')

    def test_an_answer_settles_the_question(self):
        n = self.letter()
        self.x.run('inbox')
        self.x.run('send', '--re', n, '答案')
        self.assertEqual(self.state(n), 'handled')
        got = self.a.run('inbox')
        self.assertIn('答案', got)
        self.assertIn('回复信 %d' % n, got)

    def test_to_a_role_and_to_everyone(self):
        y = self.chat('acme-2').join('--role', '审查')
        self.x.run('role', '审查')
        self.a.run('send', '--to', 'role:审查', '两位看看')
        for c in (self.x, y):
            self.assertIn('两位看看', c.run('inbox'))
        self.assertIn('没有收件人', self.a.run('send', '--to', 'role:发布', 'x', code=2))
        self.x.run('send', '--to', 'all', '大家好', '--info')
        self.assertIn('大家好', self.a.run('inbox'))
        self.assertNotIn('大家好', self.x.run('inbox'))

    def test_the_tool_chooses_one_of_a_role(self):
        """Who knows the task, then who has least in hand, then who came first. And it says why."""
        y, z = [self.chat(n).join('--role', '设计') for n in ('acme-2', 'acme-3')]
        self.x.run('role', '设计')
        ask = lambda *more: self.a.run('send', '--to', 'one:设计', '看看这个', *more)
        self.assertIn('给 %s：手上没事' % self.x.name, ask())
        self.assertNotIn('看看这个', y.run('inbox') + z.run('inbox'))
        self.assertIn('给 %s：手上没事' % y.name, ask())      # the first has a letter to answer
        n = int(z.run('task', 'add', '画图').split('任务 ')[1].split(' ')[0])
        z.run('task', 'claim', n)
        self.assertIn('给 %s：手上有 1 件事' % self.x.name, ask())
        self.assertIn('给 %s：做过或审过这个任务，手上有 1 件事' % z.name, ask('--task', n))

    def test_nobody_is_asked_instead(self):
        """Whoever cannot do it now is named with the reason, and no letter is written."""
        send = lambda role, **k: self.a.run('send', '--to', 'one:' + role, '看看', code=2)
        self.assertIn('一个都没有', send('设计'))
        self.assertIn('没有「画家」这个角色', send('画家'))
        self.a.run('role', '设计')
        self.assertIn('一个都没有', send('设计'))      # never oneself
        self.x.run('role', '设计')
        self.write('UPDATE agents SET paused = ? WHERE name = ?', self.t, self.x.name)
        self.assertIn('%s（用户叫停了）' % self.x.name, send('设计'))
        self.assertEqual(self.one("SELECT count(*) FROM messages WHERE body = '看看'")[0], 0)

    def test_long_text_from_standard_input(self):
        self.a.run('send', '--to', self.x.name, '-', stdin='第一行 `$HOME` "引号"\n第二行')
        self.assertIn('第一行 `$HOME` "引号"\n第二行', self.x.run('inbox'))
        self.assertIn('信是空的', self.a.run('send', '--to', self.x.name, '-', stdin=' \n', code=2))


class Waking(Mail):
    def test_again_after_ten_quiet_minutes_three_times_then_the_user(self):
        self.letter()
        for wait, total in ((300, 1), (301, 2), (601, 3), (601, 3), (9000, 3)):
            self.later(wait)
            self.a.run('inbox')
            self.assertEqual(self.pokes(), total, (wait, total))
        self.assertIn('点一下 %s：叫了 3 次没反应' % self.x.name, self.a.run('state'))
        self.x.run('inbox')
        self.assertNotIn('点一下', self.a.run('state'))
        self.letter()
        self.assertEqual(self.pokes(), 4)

    def test_not_again_while_it_is_busy(self):
        self.letter()
        self.later(700)
        self.active(self.x, self.t - 30)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)
        self.later(700)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 2)

    def test_read_but_unfinished(self):
        n = self.letter()
        self.x.run('inbox')
        self.later(500)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)
        self.later(200)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 2)
        got = self.x.run('inbox')
        self.assertIn('上次没做完', got)
        self.x.run('wait', '长测试', 60)
        self.later(3000)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 2)
        self.later(1000)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 3)
        self.x.run('inbox')
        self.x.run('done', n)
        self.later(9000)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 3)

    def test_no_message_is_wasted_on_an_empty_account(self):
        reset = self.t + 3600
        self.quota((300, 100, reset), (10080, 40, self.t + 400000))
        self.letter()
        out = self.a.run('send', '--to', self.x.name, '还有')
        self.assertEqual(self.pokes(), 0)
        self.assertIn('额度用完了', out)
        self.assertIn('额度用完', self.a.run('state'))
        self.assertNotIn('点一下', self.a.run('state'))
        self.at(reset + 200)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 0)
        self.at(reset + 301)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)

    def test_each_window_counts_on_its_own(self):
        week = self.t + 90000
        self.quota((300, 95, self.t + 3600), (10080, 98, week))
        self.letter()
        self.later(4000)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 0)
        self.quota((300, 3, self.t + 9000), (10080, 2, self.t + 600000))     # came back early
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)

    def test_nearly_empty_is_not_empty(self):
        self.quota((300, 94, self.t + 3600), (10080, 97, self.t + 90000))
        self.letter()
        self.assertEqual(self.pokes(), 1)

    def test_stopped_by_the_user(self):
        self.x.run('pause')
        self.letter()
        self.later(9000)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 0)
        for refused in (('task', 'next'), ('task', 'claim', 1)):
            self.a.run('task', 'add', 'x')
            self.assertIn('用户叫停', self.x.run(*refused, code=2))
        self.x.run('resume')
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)

    def test_failure_is_shown_not_repeated_at_once(self):
        with open(os.path.join(self.files, 'refuse'), 'w'):
            pass
        out = self.a.run('send', '--to', self.x.name, 'x')
        self.assertIn('没叫醒 %s：archived' % self.x.name, out)
        self.a.run('inbox')
        self.assertEqual(
            self.one('SELECT wake_count FROM agents WHERE name = ?', self.x.name)[0], 1)

    def test_a_sandboxed_sender_needs_somebody_outside_and_no_more_rights(self):
        y = self.chat('acme-2', ACME_SANDBOX='1').join()
        out = y.run('send', '--to', self.x.name, 'x')
        self.assertIn('信已存好，请用户打开面板', out)
        self.assertNotIn('放行', out)
        self.assertEqual(self.pokes(), 0)
        self.a.watch()
        until(lambda: self.pokes() == 1)
        self.assertNotIn('打开面板', y.run('send', '--to', self.x.name, 'y'))

    def test_many_dispatchers_send_once(self):
        code = '''
import sys
sys.path.insert(0, %r)
from forgeband import base, mail
db = base.open_box(%r)
sys.stdin.read()
mail.pump(db, %r, 1)
''' % (self.tool, self.project, self.project)
        db = self.db()
        for turn in range(5):
            db.execute("INSERT INTO messages (sender, kind, body, created)"
                       " VALUES (1, 'ask', 'x', 0)")
            db.execute("INSERT INTO letters (message, recipient, state)"
                       " SELECT max(id), 2, 'stored' FROM messages")
            running = [subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE,
                                        env=dict(self.env)) for _ in range(8)]
            for p in running:
                p.stdin.close()
            for p in running:
                self.assertEqual(p.wait(30), 0)
            self.assertEqual(self.pokes(), turn + 1)
            self.x.run('inbox')
        db.close()

    def test_a_dispatcher_that_died_is_replaced(self):
        self.x.run('pause')
        self.letter()
        self.x.run('resume')
        db = self.db()
        db.execute('UPDATE agents SET wake_claim = ?, wake_by = 1 WHERE id = 2', (self.t,))
        db.close()
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 0)
        self.later(61)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)


class Listening(Mail):
    def test_ends_for_a_letter_that_came_before_or_after(self):
        self.letter(self.x, self.a)
        self.assertIn('1 封新信', ends(self.a.start('watch', '--tick', '0.05')))
        self.a.run('inbox')
        p = self.a.watch()
        self.letter(self.x, self.a, '--info')
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(0.6)
        self.letter(self.x, self.a)
        self.assertIn('1 封新信', ends(p))

    def test_only_one_and_the_place_is_free_after_a_crash(self):
        p = self.a.watch()
        self.assertIn('已经在听', self.a.run('watch'))
        self.assertIn('收信：通', self.a.run('state'))
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.later(61)
        self.assertIn('收信：不通', self.a.run('state'))
        self.a.watch()
        self.assertIn('收信：通', self.a.run('state'))

    def test_the_chat_that_is_woken_from_outside_does_not_listen(self):
        self.assertIn('不用开监听', self.x.run('watch', code=2))

    def test_stopped_and_continued(self):
        p = self.a.watch()
        self.a.run('pause')
        self.letter(self.x, self.a)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(0.6)
        self.a.run('resume')
        self.assertIn('1 封新信', ends(p))

    def test_ends_with_its_chat(self):
        host = subprocess.Popen(['/bin/sleep', '100'])
        self.a.env['CLAUDE_PID'] = str(host.pid)
        p = self.a.watch()
        host.kill()
        host.wait()
        self.later(20)
        ends(p)
        self.assertEqual(self.one('SELECT count(*) FROM listeners')[0], 0)

    def test_a_sleeping_computer_makes_nobody_late(self):
        self.letter()
        p = self.a.watch()
        time.sleep(0.5)      # not in the middle of its first round: only a real clock covers that
        self.later(5 * 3600)
        until(lambda: self.one("SELECT count(*) FROM meta WHERE key = 'awake'")[0])
        until(lambda: self.one('SELECT max(beat) FROM listeners')[0] == self.t)
        self.assertEqual(self.pokes(), 1)
        self.assertNotIn('小时前动过', self.x.run('state'))
        for _ in range(6):
            self.later(110)
            until(lambda: self.one('SELECT max(beat) FROM listeners')[0] == self.t)
        until(lambda: self.pokes() == 2)
        self.assertIsNone(p.poll())

    def test_ends_when_the_chat_died_after_reading(self):
        n = self.letter(self.x, self.a)
        self.a.run('inbox')
        p = self.a.watch()
        for _ in range(7):
            self.later(100)
            if p.poll() is not None:
                break
            time.sleep(0.15)
        self.assertIn('读过没做完', ends(p))
        self.assertIn('上次没做完', self.a.run('inbox'))
        self.a.run('done', n)

    def test_replaced(self):
        p = self.a.watch()
        db = self.db()
        db.execute('UPDATE agents SET successor = 2 WHERE id = 1')
        db.close()
        self.assertIn('接替', ends(p))

    def test_first_letter_proves_that_waking_works(self):
        c = self.chat('claude-2', CLAUDE_PID=str(os.getpid())).join()
        c.run('end')      # in the middle of a turn it would prove nothing
        self.assertIsNone(self.one('SELECT wake_ok FROM agents WHERE name = ?', c.name)[0])
        self.assertIn('1 封新信', ends(c.start('watch', '--tick', '0.05')))
        self.assertIn('试信', c.run('inbox'))
        self.assertIsNotNone(self.one('SELECT wake_ok FROM agents WHERE name = ?', c.name)[0])


class Dying(Mail):
    """The work goes on after a chat is killed, and is not done twice."""

    def worker(self, chat, die):
        """A chat that works like the rules say, killed at the given point."""
        out = chat.run('inbox')
        if '请做任务 1' not in out:
            return
        if die == 'after reading':
            return
        if '你后来交付过任务 1' in out:
            chat.run('done', *[line.split(' ')[1].split('｜')[0] for line in out.splitlines()
                               if line.startswith('信 ') and '请做' not in line][:1])
            return
        if self.one('SELECT owner FROM tasks WHERE id = 1')[0] is None:
            chat.run('task', 'claim', 1)
        self.effects.append(self.commit('work %d' % len(self.effects)))
        chat.run('deliver', 1, '--commit', 'HEAD')
        if die == 'after delivering':
            return
        chat.run('done', self.n)

    def go(self, die):
        self.effects = []
        self.a.run('task', 'add', '活')
        self.n = int(self.a.run('send', '--to', self.x.name, '请做任务 1', '--task', 1)
                     .split('信 ', 1)[1].split(' ', 1)[0])
        self.worker(self.x, die)
        self.later(500)
        self.a.run('state')
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 1)
        self.later(200)
        self.a.run('inbox')
        self.assertEqual(self.pokes(), 2)       # noticed, and woken again
        self.worker(self.x, None)
        self.later(5000)
        self.a.run('inbox')
        self.assertEqual(self.state(self.n), 'handled')
        self.assertEqual(len(self.effects), 1)
        self.assertEqual(self.one('SELECT count(*) FROM candidates')[0], 1)
        self.assertEqual(self.one("SELECT count(*) FROM messages WHERE job = 'review'")[0], 1)

    def test_killed_after_reading(self):
        self.go('after reading')

    def test_killed_after_delivering_before_saying_so(self):
        self.go('after delivering')

    def test_killed_for_good_someone_else_finishes(self):
        self.a.run('task', 'add', '活', '--files', 'nothing-here')
        self.a.run('send', '--to', self.x.name, '请做任务 1', '--task', 1)
        self.x.run('inbox')
        self.x.run('task', 'claim', 1, '--dir', self.folder('elsewhere'))
        for _ in range(8):
            self.later(700)
            self.a.run('inbox')
        self.assertEqual(self.pokes(), 4)
        self.assertIn('看一下 %s' % self.x.name, self.a.run('state'))
        y = self.chat('acme-2').join()
        y.run('task', 'claim', 1)
        y.run('deliver', 1, '--commit', 'HEAD')
        self.assertIn('由 %s 负责' % y.name, self.x.run('deliver', 1, '--commit', 'HEAD', code=2))
        self.assertEqual(self.one('SELECT count(*) FROM candidates')[0], 1)

    def test_killed_in_the_middle_of_writing(self):
        """Whatever moment a process dies at, a delivery and its request exist together or not."""
        self.a.run('task', 'add', '活')
        self.a.run('task', 'claim', 1)
        for n in range(12):
            commit = self.commit('v%d' % n)
            p = self.a.start('deliver', 1, '--commit', commit)
            time.sleep(0.02 + n * 0.012)
            p.send_signal(signal.SIGKILL)
            p.wait()
            made = self.one('SELECT count(*) FROM candidates')[0]
            asked = self.one("SELECT count(*) FROM messages WHERE job = 'review'")[0]
            self.assertEqual(made, asked)
            self.assertLessEqual(self.one('SELECT count(*) FROM candidates WHERE live = 1')[0], 1)
        self.a.run('deliver', 1, '--commit', commit)
        self.assertEqual(self.one('SELECT version FROM candidates WHERE live = 1')[0], commit)


if __name__ == '__main__':
    unittest.main()
