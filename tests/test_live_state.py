"""An AI says itself when it begins and when it stops, and is woken by that."""
import contextlib
import json
import multiprocessing
import os
import signal
import subprocess
import sys
import time
from unittest import mock

from util import REPO, Case, ends, until
from forgeband import base, mail, people
from forgeband.adapters import chatgpt, claude


class Live(Case):
    """a listens and may wake x, who can only be woken from outside."""

    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join()
        self.x = self.chat('acme-1').join()
        self.a.run('inbox')
        self.x.run('inbox')

    def listen(self):
        self.a.run('end')
        return self.a.watch()

    def state(self, chat=None):
        """(does its turn run, since when), as a new process of the tool sees it."""
        out = subprocess.run([sys.executable, '-c', '''
import json, sys
sys.path.insert(0, sys.argv[1])
from forgeband import base, people
db = base.open_box(sys.argv[2])
print(json.dumps(people.turn(db, base.one(db, 'SELECT * FROM agents WHERE name = ?', sys.argv[3]))))
''', self.tool, self.project, (chat or self.x).name], env=self.env, stdout=subprocess.PIPE)
        return json.loads(out.stdout.decode())

    def ask(self, text='看一下'):
        return self.a.run('send', '--to', self.x.name, text)

    def pass_by(self, seconds):
        """In steps: a jump of the clock would look like a computer that slept."""
        for _ in range(seconds // 100):
            self.later(100)
            time.sleep(0.2)

    def quiet(self, before):
        """Several rounds of whoever listens go by, and nobody is woken."""
        for _ in range(4):
            self.later(16)
            time.sleep(0.25)
        self.assertEqual(len(self.woken()), before)


class Turns(Live):
    def test_what_it_runs_says_that_it_works_and_only_end_says_that_it_stops(self):
        self.a.run('task', 'add', '画图')
        self.assertIs(self.state()[0], True)
        self.assertIn('收工了', self.x.run('end'))
        self.assertIs(self.state()[0], False)
        for look in (('state',), ('who',), ('task', 'show', 1)):
            self.x.run(*look)
            self.assertIs(self.state()[0], False, look)
        self.x.run('task', 'note', 1, '先画线')
        self.assertIs(self.state()[0], True)

    def test_nobody_wakes_it_while_it_works_and_end_hands_it_the_letter(self):
        self.listen()
        before = len(self.woken())
        self.ask('先看登录页')
        self.ask('再看首页')
        self.quiet(before)
        out = self.x.run('end')
        self.assertIn('先别收工', out)
        self.assertIn('先看登录页', out)
        self.assertIn('再看首页', out)
        self.assertIs(self.state()[0], True)
        self.assertIn('没办完的：信', self.x.run('end'))      # it was told, and may stop now
        self.assertIs(self.state()[0], False)
        self.quiet(before)

    def test_one_command_after_the_other_costs_no_step(self):
        n = self.ask().split('信 ', 1)[1].split(' ', 1)[0]
        self.x.run('inbox')
        self.x.run('done', n)
        self.assertNotIn('没办完的', self.x.run('end'))

    def test_a_letter_after_the_end_wakes_it_at_once(self):
        self.listen()
        self.x.run('end')
        before = len(self.woken())
        self.ask()
        until(lambda: len(self.woken()) == before + 1)
        self.quiet(before + 1)

    def test_with_nobody_to_do_it_later_it_is_woken_at_once(self):
        before = len(self.woken())
        self.ask()
        self.assertEqual(len(self.woken()), before + 1)

    def test_information_keeps_nobody_at_work(self):
        self.a.run('send', '--to', self.x.name, '--info', '首页改了颜色')
        out = self.x.run('end')
        self.assertIn('收工了', out)
        self.assertIn('未读 1', out)

    def test_the_end_says_what_could_go_on(self):
        """The user: one thing that waits, also for the user, is no reason to stop with the rest."""
        self.assertNotIn('接着做', self.x.run('end'))
        self.a.run('task', 'add', '做首页')
        self.a.run('task', 'add', '只给设计', '--role', '设计')
        out = self.x.run('end')
        self.assertIn('没人接的任务 1 个', out)
        self.assertIn('卡住的只停那一件', out)
        self.x.run('task', 'claim', 1)
        self.assertIn('没办完的：任务 1。卡住的只停那一件', self.x.run('end'))
        self.a.run('task', 'add', '做尾页')
        self.x.run('usage', '5h:96:%d' % (self.t + 3600))
        out = self.x.run('end')      # it is to stop, and could not take one
        self.assertNotIn('接着做', out)
        self.assertNotIn('没人接的任务', out)

    def test_stopped_by_the_user_or_the_quota_it_may_end_with_letters_unread(self):
        self.x.run('pause')
        with contextlib.closing(self.db()) as db:
            mail.post(db, 1, [2], 'ask', 'x')
        self.assertIn('收工了', self.x.run('end'))
        self.assertIs(self.state()[0], False)
        self.x.run('resume')
        self.assertIsNot(self.state()[0], False)      # what it said before counts no more

    def test_who_forgets_the_end_is_found_by_the_record_of_its_app(self):
        self.listen()
        before = len(self.woken())
        self.app(self.x, True)
        self.ask()
        self.quiet(before)
        self.app(self.x, False)
        time.sleep(2.1)      # so long it is not read again
        self.later(16)
        until(lambda: len(self.woken()) == before + 1)

    def test_who_goes_on_after_the_end_is_at_work(self):
        self.app(self.x, True)
        self.later(5)
        self.x.run('end')
        self.assertIs(self.state()[0], False)
        self.later(60)
        self.active(self.x)
        self.assertIs(self.state()[0], True)
        self.later(5)
        self.app(self.x, False)
        self.assertIs(self.state()[0], False)

    def test_the_user_gives_it_work_and_it_never_runs_a_command_of_ours(self):
        self.x.run('end')
        self.listen()
        self.later(100)
        self.app(self.x, True)
        self.active(self.x)
        before = len(self.woken())
        self.ask()
        self.quiet(before)

    def test_the_late_record_of_an_old_turn_does_not_end_a_new_one(self):
        old = self.t - 50
        self.x.run('task', 'add', '画图')
        self.app(self.x, False, old)
        self.assertIs(self.state()[0], True)

    def test_crashed_it_is_unclear_after_ten_minutes_and_woken(self):
        self.listen()
        before = len(self.woken())
        self.ask()
        self.quiet(before)
        self.pass_by(500)
        self.assertIs(self.state()[0], True)
        self.pass_by(100)
        self.assertIsNone(self.state()[0])
        until(lambda: len(self.woken()) == before + 1)
        self.assertIn('没动静', self.a.run('state'))

    def test_a_long_job_it_registered_is_no_silence(self):
        self.x.run('wait', '编译', '60')
        self.later(3000)
        self.assertIs(self.state()[0], True)
        self.later(700)
        self.assertIsNone(self.state()[0])

    def test_who_takes_over_does_not_inherit_it(self):
        self.x.run('end')
        self.later(4000)
        y = self.chat('acme-2').join('--takeover', self.x.name)
        self.assertIs(self.state(y)[0], True)
        self.app(self.x, False)      # the old chat's record comes late
        self.active(self.x)
        self.assertIs(self.state(y)[0], True)


class Leaving(Live):
    """Whoever put a wake-up off is not there any more."""

    def test_the_last_one_who_listens_ends(self):
        p = self.listen()
        before = len(self.woken())
        self.ask()
        self.quiet(before)
        with contextlib.closing(self.db()) as db:
            mail.post(db, None, [1], 'ask', '回来')
        self.assertIn('1 封新信', ends(p))
        self.assertEqual(len(self.woken()), before + 1)

    def test_somebody_else_still_listens(self):
        b = self.chat('claude-2', CLAUDE_PID=str(os.getpid())).join()
        b.run('inbox')
        b.run('end')
        p, _ = self.listen(), b.watch()
        before = len(self.woken())
        self.ask()
        with contextlib.closing(self.db()) as db:
            mail.post(db, None, [1], 'ask', '回来')
        ends(p)
        self.quiet(before)
        self.x.run('end')

    def test_killed_the_next_one_who_listens_does_it(self):
        p = self.listen()
        before = len(self.woken())
        self.ask()
        self.quiet(before)
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.app(self.x, False)
        self.later(60)
        self.a.watch()
        until(lambda: len(self.woken()) == before + 1)


class Race(Live):
    def test_a_letter_at_the_very_moment_of_the_end(self):
        """Either end hands it over, or the sender sees that it has to wake: never none, never
        both."""
        both, fork = 250, multiprocessing.get_context('fork')
        gate, says = fork.Barrier(2), fork.Queue()

        def side(who):
            db, out = self.db(), []
            for n in range(both):
                gate.wait(20)
                if who == 'x':
                    me = db.execute('SELECT * FROM agents WHERE id = 2').fetchone()
                    out.append(mail.finish(db, me))
                else:
                    mail.post(db, 1, [2], 'ask', str(n))
                    me = db.execute('SELECT * FROM agents WHERE id = 2').fetchone()
                    out.append(mail.due(db, me))
                gate.wait(20)
                if who == 'x':
                    mail.inbox(db, 2)
                    people.says(db, 2, 'busy')
                gate.wait(20)
            says.put((who, out))

        with mock.patch.object(mail, 'reachable', lambda db, agent: True), \
                mock.patch.dict(os.environ, self.env):
            for who in ('x', 'a'):
                p = fork.Process(target=side, args=(who,), daemon=True)
                p.start()
                self.addCleanup(p.join, 5)
            got = dict(says.get(timeout=180) for _ in range(2))      # only against hanging
        self.assertEqual(got['x'], got['a'])
        self.assertEqual(len(got['x']), both)
        self.assertEqual(len(set(got['x'])), 2, '两种先后都要碰到，不然什么也没证明')

    def test_the_real_commands_at_the_same_time(self):
        self.listen()
        for n in range(8):
            before = len(self.woken())
            sender = self.a.start('send', '--to', self.x.name, '第 %d 封' % n)
            time.sleep(0.02 * n)
            out = self.x.run('end')
            ends(sender)
            if '第 %d 封' % n in out:
                time.sleep(0.2)
                self.assertEqual(len(self.woken()), before)
            else:
                until(lambda: len(self.woken()) == before + 1)
                self.assertIn('第 %d 封' % n, self.x.run('inbox'))


class Records(Case):
    """What the two real apps write down."""

    def turns(self, module, folder, name, *lines):
        path = os.path.join(self.home, folder)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, name), 'w', encoding='utf-8') as f:
            f.write(''.join(json.dumps(dict(d, timestamp='2026-12-27T10:00:%02d.5Z' % i)) + '\n'
                            for i, d in enumerate(lines)))

    def test_chatgpt(self):
        begin = {'type': 'turn_context', 'payload': {'model': 'm'}}
        end = {'type': 'event_msg', 'payload': {'type': 'task_complete'}}
        died = {'type': 'event_msg', 'payload': {'type': 'task_complete', 'error': {
            'codex_error_info': 'usage_limit_exceeded'}}}
        with mock.patch.object(chatgpt, 'HOME', self.home):
            self.assertIsNone(chatgpt.turn('c-1'))
            for lines, runs, cut in (((begin,), True, False), ((begin, end), False, False),
                                     ((begin, end, begin), True, False),
                                     ((begin, died), False, True)):
                self.turns(chatgpt, 'sessions/2026/12/27', 'rollout-1-c-1.jsonl', *lines)
                got = chatgpt.turn('c-1')
                self.assertIs(got[0], runs)
                self.assertEqual(got[1] % 60, len(lines) - 0.5)
                self.assertIs(chatgpt.cut('c-1'), cut)

    def test_claude(self):
        def says(reason):
            return {'type': 'assistant', 'message': {'stop_reason': reason, 'content': []}}

        def user(text, **more):
            return dict({'type': 'user', 'message': {'content': text}}, **more)
        for lines, runs in (
                ((user('做登录页'),), True), ((says('tool_use'),), True), ((says('end_turn'),), False),
                ((says('end_turn'), user('还有首页')), True),
                ((says('tool_use'), user('[Request interrupted by user]')), False),
                ((user([{'type': 'tool_result', 'content': '[Request interrupted by user]'}]),),
                 True),
                ((user([{'type': 'text', 'text': '[Request interrupted by user]'}]),), False),
                ((user([{'type': 'text', 'text': '[Request interrupted by user for tool use]'}]),),
                 False),
                ((user('引用 [Request interrupted by user]'),), True),
                ((says('end_turn'), user('<command-name>/compact</command-name>')), False),
                ((says('end_turn'), user('x', isMeta=True)), False),
                ((says('end_turn'), dict(says('tool_use'), isSidechain=True)), False)):
            with mock.patch.object(claude, 'tail', lambda s: [
                    dict(d, timestamp='2026-12-27T10:00:00Z') for d in reversed(lines)]):
                self.assertIs(claude.turn('c-1')[0], runs, lines)


class Mixed(Live):
    def test_an_older_copy_works_in_the_same_project(self):
        """Version 0.3.0 knows nothing of this: it wakes at once, as before, and breaks nothing."""
        old = os.path.join(self.tmp, 'old')
        os.makedirs(old)
        tar = subprocess.run(['git', '-C', REPO, 'archive', '9b1457e', 'band', 'forgeband'],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if tar.returncode:
            self.skipTest('这份副本里没有旧版本')
        subprocess.run(['tar', '-x', '-C', old], input=tar.stdout, check=True)
        with open(os.path.join(self.tool, 'forgeband', 'adapters', 'acme.py')) as f, \
                open(os.path.join(old, 'forgeband', 'adapters', 'acme.py'), 'w') as g:
            g.write(f.read())
        new, self.tool = self.tool, old
        before = len(self.woken())
        self.ask('旧的发的')
        self.assertEqual(len(self.woken()), before + 1)
        self.assertIn('旧的发的', self.x.run('inbox'))
        self.tool = new
        self.assertIs(self.state()[0], True)      # it said so when it still ran the new one
        self.x.run('end')
        self.ask('新的发的')
        self.assertEqual(len(self.woken()), before + 2)
        self.tool = old
        self.assertIn('新的发的', self.x.run('inbox'))
