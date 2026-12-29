"""Every task can come to an end, and nobody waits for something that will not happen.

Each test is one dead end or wrong word that a second round of attacks found."""
import contextlib
import json
import os
import sys
import unittest

from test_mail import Mail
from test_panel import Panel
from test_rounds import Rounds
from util import START, until

DAY = 86400


class Ends(Rounds):
    """x can be woken from outside, so its wake-ups can be counted; a and b listen for themselves."""

    def setUp(self):
        super().setUp()
        self.x, self.a, self.b = (self.chat(n).join() for n in ('acme-1', 'claude-1', 'claude-2'))
        for chat in (self.x, self.a, self.b):
            chat.run('inbox')

    def hours(self, n):
        """Time goes by, and another chat runs a command now and then. How often was x woken?"""
        before = len(self.woken())
        for _ in range(4 * n):
            self.later(900)
            self.b.run('who')
        return len(self.woken()) - before

    def delivered(self, who, *args, to=None):
        i = self.task(who, *args)
        who.run('deliver', i, '--commit', self.first, *(['--to', to.name] if to else []))
        return i

    def needs(self, text):
        page = self.b.run('state')
        self.assertIn('需要用户', page)
        self.assertIn(text, page.split('谁在', 1)[0])

    def test_the_whole_waits_for_its_parts(self):
        self.task(self.x)
        self.a.run('task', 'add', '一半', '--parent', 1)
        self.a.run('task', 'claim', 2)
        self.x.run('deliver', 1, '--commit', self.first, '--to', self.b.name)
        self.b.run('review', 1, '--commit', self.first, '--ok')
        self.assertIn('子任务：2', self.b.run('task', 'list'))
        self.assertNotIn('请收尾', self.x.run('inbox'))
        self.a.run('deliver', 2, '--commit', self.first, '--to', self.b.name)
        self.b.run('review', 2, '--commit', self.first, '--ok')
        self.a.run('task', 'close', 2, '好了')
        self.assertIn('请收尾', self.x.run('inbox'))
        self.x.run('task', 'close', 1, '完')

    def test_told_again_when_a_late_objection_is_gone(self):
        self.delivered(self.x, to=self.a)
        self.a.run('review', 1, '--commit', self.first, '--ok')
        self.b.run('item', 'add', '问题', '挡住：断电会丢数据', '--task', 1)
        self.assertIn('又有一个挡路的问题：#1', self.x.run('inbox'))
        self.x.run('task', 'close', 1, '完', code=2)
        before = len(self.woken())
        self.b.run('item', 'close', 1, '看错了')
        self.assertEqual(len(self.woken()), before + 1)
        self.assertIn('请收尾', self.x.run('inbox'))

    def test_who_takes_over_a_refused_version_gets_its_letter(self):
        self.delivered(self.a, to=self.b)
        self.b.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：会崩')
        self.a.run('leave', '走了')
        self.x.run('task', 'claim', 1)
        self.assertIn('任务 1 要修改', self.x.run('inbox'))
        self.assertEqual(self.hours(3), 3)      # it died with the work unfinished
        self.needs('看一下 ' + self.x.name)

    def test_another_reviewer_is_asked_when_the_first_leaves(self):
        self.delivered(self.a, to=self.b)
        self.a.run('leave', '走了')
        c = self.chat('claude-3').join()
        c.run('task', 'claim', 1)
        self.b.run('leave', '额度没了')
        self.assertIn('请审任务 1', self.x.run('inbox'))
        self.assertIn('在等 ' + self.x.name, c.run('task', 'list'))

    def test_another_reviewer_is_asked_when_the_first_is_gone(self):
        self.delivered(self.a, to=self.x)
        self.assertNotIn('请审', self.b.run('inbox'))
        self.hours(2)
        self.assertIn('请审任务 1', self.b.run('inbox'))

    def test_a_refusal_is_not_asked_again(self):
        self.delivered(self.a, to=self.x)
        self.b.run('leave', '走了')
        self.x.run('inbox')
        n = self.one("SELECT max(id) FROM messages WHERE job = 'review'")[0]
        self.x.run('send', '--re', n, '我不懂这块，换个人')
        self.a.run('inbox')
        before = len(self.woken())
        for _ in range(8):
            self.later(900)
            self.a.run('who')
        self.assertEqual(len(self.woken()), before)
        self.assertIn('再开一个聊天来审', self.a.run('state'))
        self.assertIn(self.x.name, self.a.run('deliver', 1, '--commit', self.first,
                                              '--to', self.x.name))      # asking by name still works

    def test_nobody_left_to_review(self):
        self.x.run('leave', '走了')
        self.task(self.a)
        self.a.run('task', 'release', 1, '写了一半，你接着')
        self.b.run('task', 'claim', 1)
        self.assertIn('审查的人不够', self.b.run('deliver', 1, '--commit', self.first))
        self.needs('再开一个聊天来审：任务 1 活')
        c = self.chat('claude-3').join()
        self.assertIn('请审任务 1', c.run('inbox'))
        self.assertNotIn('需要用户', self.b.run('state'))

    def test_the_reviewer_reviews_before_it_takes_the_task(self):
        self.delivered(self.a, to=self.b)
        self.a.run('leave', '走了')
        self.assertIn('先审完', self.b.run('task', 'claim', 1, code=2))
        self.b.run('review', 1, '--commit', self.first, '--ok')
        self.b.run('task', 'claim', 1)
        self.b.run('task', 'close', 1, '完')

    def test_who_becomes_an_author_no_longer_counts_as_reviewer(self):
        self.delivered(self.a, to=self.b)
        self.a.run('leave', '走了')
        self.b.run('join', '--takeover', self.a.name)
        self.assertIn('请审任务 1', self.x.run('inbox'))
        self.assertNotIn('请审任务 1', self.b.run('inbox'))

    def test_a_withdrawn_objection_still_needs_an_approval(self):
        self.delivered(self.a, to=self.x)
        self.x.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：会丢数据')
        self.x.run('item', 'close', 1, '看错了')
        self.assertIn('请审任务 1', self.x.run('inbox'))
        self.x.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('task', 'close', 1, '完')

    def test_low_risk_with_a_real_problem(self):
        self.delivered(self.a, '--risk', '低', to=self.x)
        self.x.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：会崩')
        self.a.run('inbox')
        out = self.a.run('deliver', 1, '--commit', self.commit('two'))
        self.assertIn('请了 %s 审' % self.x.name, out)
        self.assertNotIn('收尾', out)
        self.assertIn('请审任务 1', self.x.run('inbox'))

    def test_the_other_side_has_to_write_before_the_owner_decides(self):
        self.delivered(self.a, to=self.x)
        self.x.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：断电会丢')
        self.a.run('inbox')
        self.a.run('item', 'dispute', 1, '不会丢')
        self.b.run('item', 'dispute', 1, '听着像不会')
        self.assertIn('先各写一句', self.a.run('item', 'decide', 1, '保持原样', code=2))
        self.x.run('item', 'dispute', 1, '我重现了')
        self.assertIn('由你定', self.a.run('inbox'))
        self.a.run('item', 'decide', 1, '保持原样')
        got = self.x.run('inbox')
        self.assertIn('负责人定了：保持原样', got)
        self.assertIn('请审任务 1', got)      # who objected looks at it again

    def test_a_disputed_decision_of_the_user_goes_to_the_user(self):
        self.task(self.a)
        self.a.run('item', 'add', '决定', '用红色', '--task', 1, '--user')
        self.a.run('item', 'dispute', 1, '看不清')
        self.needs('定一下：#1 用红色')

    def test_what_the_user_asked_of_a_chat_that_left(self):
        with contextlib.closing(self.db()) as db:
            sys.path.insert(0, self.tool)
            from forgeband import mail
            os.environ['BAND_CLOCK'] = self.clock
            self.addCleanup(os.environ.pop, 'BAND_CLOCK', None)
            x = db.execute('SELECT id FROM agents WHERE name = ?', (self.x.name,)).fetchone()[0]
            mail.post(db, None, [x], 'user', '把图改成蓝色')
            self.x.run('inbox')
            self.x.run('leave', '满了')
            self.needs('重发一次：%s 走了，你让它做的没做完：把图改成蓝色' % self.x.name)
            self.later(60)
            mail.post(db, None, [x - 1 or x + 1], 'user', '把图改成蓝色')
        self.assertNotIn('重发一次', self.b.run('state'))

    def test_who_confirms_is_named(self):
        self.delivered(self.a, to=self.b)
        self.x.run('item', 'add', '问题', '挡住：会崩', '--task', 1)
        self.a.run('inbox')
        self.a.run('deliver', 1, '--commit', self.commit('two'), '--to', self.b.name)
        self.assertIn('由 %s 确认' % self.x.name, self.a.run('task', 'list'))
        self.x.run('leave', '走了')
        self.assertIn('由没写过它的人确认：band item close 1', self.a.run('task', 'list'))

    def test_not_fixed_after_all(self):
        self.delivered(self.x, to=self.a)
        self.b.run('item', 'add', '问题', '挡住：会崩', '--task', 1)
        self.x.run('inbox')
        self.x.run('deliver', 1, '--commit', self.commit('two'), '--to', self.a.name)
        self.x.run('inbox')
        self.b.run('item', 'bounce', 1, '还是崩')
        self.assertIn('#1 没修好：还是崩', self.x.run('inbox'))


class Quota(Mail):
    """Out of quota in the middle of something, and every way in which it can come back."""

    def tick(self, seconds=0):
        self.later(seconds)
        self.a.run('who')

    def busy(self, *chats):
        for chat in chats or (self.x,):
            chat.run('task', 'claim', chat.run('task', 'add', '活').split('任务 ')[1].split(' ')[0])

    def test_the_second_chat_of_the_account_is_not_forgotten(self):
        y = self.chat('acme-2').join()
        y.run('inbox')
        self.busy(self.x, y)
        before = len(self.woken())
        self.quota((300, 100, self.t + 3600))
        self.tick(700)
        self.tick(3300)
        self.assertEqual(len(self.woken()) - before, 1)
        self.quota((300, 3, self.t + 18000))      # the first one works, which replaces the reading
        self.tick(1)
        self.assertEqual(len(self.woken()) - before, 2)

    def test_back_early_wakes_who_was_cut_off(self):
        self.busy()
        self.quota((10080, 100, self.t + 4 * DAY))
        self.tick(700)
        self.quota((10080, 0, self.t + 7 * DAY))
        self.tick(1)
        self.assertEqual(self.pokes(), 1)
        self.assertIn('接着做手上的事', self.x.run('inbox'))

    def test_a_long_job_survives_many_limits(self):
        self.letter()
        self.x.run('inbox')
        for _ in range(5):
            before = self.pokes()
            self.quota((300, 100, self.t + 3600))
            self.tick(700)
            self.tick(3300)
            self.assertEqual(self.pokes() - before, 1)
            self.x.run('inbox')

    def test_small_letters_do_not_use_up_the_reminders_of_a_big_one(self):
        self.letter()
        self.x.run('inbox')
        for _ in range(3):
            n = self.letter()
            self.x.run('inbox')
            self.x.run('done', n)
        before = self.pokes()
        self.tick(700)
        self.assertEqual(self.pokes() - before, 1)

    def test_who_said_it_waits_is_left_alone(self):
        self.busy()
        self.x.run('wait', '等用户给图', 5000)
        self.quota((300, 100, self.t + 3600))
        self.tick(700)
        self.tick(3300)
        self.assertEqual(self.pokes(), 0)

    def test_odd_numbers_from_a_vendor_mean_unknown(self):
        for window in ({'minutes': None, 'used': 95, 'resets': START},
                       {'minutes': 300, 'used': 95, 'resets': '2027-01-15T09:00:00Z'},
                       {'minutes': 300, 'used': 'x', 'resets': START}):
            with open(os.path.join(self.files, 'quota'), 'w') as f:
                json.dump({'at': self.t, 'windows': [window]}, f)
            self.assertIn('额度未知', self.a.run('who'))

    def test_full_without_a_time(self):
        """Never longer than the window itself, and a new reading ends it at once."""
        self.quota((300, 100, None))
        self.letter()
        self.assertEqual(self.pokes(), 0)
        self.tick(17000)
        self.assertEqual(self.pokes(), 0)
        self.tick(1400)
        self.assertEqual(self.pokes(), 1)

    def test_a_time_that_has_just_passed(self):
        self.a.run('usage', '5h:92:07:59')
        self.assertEqual(self.one('SELECT resets FROM readings')[0], START - 60)
        self.assertIn('还远', self.a.run('usage', '5h:92:%d000' % START, code=2))

    def test_a_limit_of_one_model_is_not_that_of_the_account(self):
        b = self.chat('claude-2').join()
        self.a.run('usage', '7d:41:%d' % (self.t + DAY), '模型7d:98:%d' % (self.t + 2 * DAY))
        self.assertIn('不接新任务', self.a.run('task', 'next', code=2))
        self.assertIn('没有能接的任务', b.run('task', 'next'))
        b.run('usage', '7d:42:%d' % (self.t + DAY))
        self.assertIn('不接新任务', self.a.run('task', 'next', code=2))

    def test_the_others_follow_as_soon_as_the_first_one_works(self):
        b = self.chat('claude-2').join()
        self.a.run('usage', '5h:100:%d' % (self.t + 3600))
        for chat, other in ((self.a, b), (b, self.a)):
            chat.run('inbox')
            self.x.run('send', '--to', chat.name, 'x')
        first, second = self.a.watch(), b.watch()
        self.later(3901)
        until(lambda: first.poll() is not None or second.poll() is not None)
        waiting = second if first.poll() is not None else first
        self.assertIsNone(waiting.poll())
        self.later(5)
        (self.a if waiting is second else b).run('inbox')      # no new reading, but it is running
        until(lambda: waiting.poll() is not None)

    def test_continuing_leaves_the_others_alone(self):
        b = self.chat('claude-2').join()
        self.busy()
        self.a.run('resume', '--all')      # nobody was stopped
        self.assertEqual(self.pokes(), 0)
        self.a.run('pause', '--all')
        b.run('resume')      # one goes on, the others stay stopped
        self.assertNotIn('叫停', b.run('task', 'next'))
        self.assertIn('叫停', self.x.run('task', 'next', code=2))
        self.assertEqual(self.pokes(), 0)
        self.a.run('resume', '--all')
        self.assertEqual(self.pokes(), 1)


class Shown(Panel):
    """The dashboard says what is true, and a click reaches everyone it is meant for."""

    def setUp(self):
        super().setUp()
        self.x = self.chat('acme-1').join()
        self.x.run('inbox')
        self.open()
        self.key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]

    def act(self, do, body='', **to):
        return json.loads(self.ask('/do', 'POST', json.dumps(
            {'do': do, 'to': to, 'body': body}).encode(), X_Band=self.key)[2])

    def words(self):
        return {a['name']: a['words'] for a in self.project_data()['agents']}[self.x.name]

    def test_one_broken_project_does_not_keep_the_others_from_stopping(self):
        for name in ('two', 'three'):
            folder = self.folder(name)
            self.git('init', '-q', cwd=folder)
            self.x.run('join', cwd=folder)
        with open(os.path.join(self.tmp, 'two', '.forgeband', 'band.db'), 'wb') as f:
            f.write(b'nonsense' * 1000)
        for side in ('-wal', '-shm'):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(self.tmp, 'two', '.forgeband', 'band.db' + side))
        two, three = (os.path.join(self.tmp, name) for name in ('two', 'three'))
        out = [self.act('stop', project=p) for p in (two, three)]
        self.assertEqual([o['done'] for o in out], [[], ['three']])
        self.assertIn('two', out[0]['bad'][0])
        self.assertIn('叫停', self.x.run('task', 'next', code=2,
                                       cwd=os.path.join(self.tmp, 'three')))
        self.assertIn('要你决定', self.project_data(1)['needs'][0])
        os.remove(os.path.join(self.tmp, 'two', '.forgeband', 'band.db'))
        self.assertIn('要你决定', self.project_data(1)['needs'][0])      # not simply out of sight

    def test_a_project_that_could_not_put_itself_on_the_list(self):
        from forgeband import base
        db = base.raw(os.path.join(self.tmp, 'local', 'machine.db'))
        db.execute("UPDATE projects SET root = '/nowhere'")
        self.x.run('panel')      # there is one already, which now hears of this folder
        self.assertEqual(db.execute('SELECT count(*) FROM projects WHERE root = ?',
                                    (self.project,)).fetchone()[0], 1)
        db.close()

    def test_stopped_means_stopped(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.later(1)
        self.act('stop', project=self.project)
        self.later(400)
        self.assertIn('还没停', self.words())      # a long command may still be running
        self.x.run('end')
        self.assertEqual(self.words(), '已停下')
        self.later(400)
        self.active(self.x)
        self.app(self.x, True)
        until(lambda: '还没停' in self.words())      # it saw the notice and went on all the same

    def test_only_one_goes_on(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.act('stop', project=self.project)
        before = len(self.woken())
        self.act('continue', agents=[2], project=self.project)
        until(lambda: len(self.woken()) == before + 1)
        self.assertIn('叫停', self.a.run('task', 'next', code=2))

    def test_the_last_sign_of_life_is_not_made_up(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.later(9 * 3600)
        self.act('stop')
        self.act('continue')
        x = [a for a in self.project_data()['agents'] if a['name'] == self.x.name][0]
        self.assertEqual(x['quiet'], 9 * 3600)
        self.assertEqual(x['words'], '说不准，9 小时没动静')

    def test_where_a_task_stands(self):
        stand = lambda: [t['stand'] for t in self.project_data()['tasks']][0]
        self.a.run('task', 'add', '画图')
        self.assertEqual(stand(), '没人接')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', self.first)
        self.assertEqual(stand(), '等 %s 审' % self.x.name)
        b = self.chat('claude-2').join()
        b.run('item', 'add', '问题', '挡住：会崩', '--task', 1)
        self.x.run('review', 1, '--commit', self.first, '--ok')
        self.assertEqual(stand(), '有问题没解决')
        b.run('item', 'close', 1, '看错了')
        self.assertEqual(stand(), '审过了，等它自己收尾')
        t = self.project_data()['tasks'][0]
        self.assertEqual((t['waits'], t['why'], t['since'] > 0), ([], None, True))      # nobody else
        self.assertIn('没收尾的任务 1', self.a.run('wait', '真机测试', 60))
        self.assertIn('没收尾的任务 1', self.a.run('end') + self.a.run('end'))
        self.a.run('task', 'note', 1, '在等真机测试')
        self.assertEqual(self.project_data()['tasks'][0]['why'], '在等真机测试')
        self.assertNotIn('没收尾', self.a.run('wait', '完了', 0) + self.a.run('end') + self.a.run('end'))
        b.run('task', 'add', '深色模式')
        b.run('task', 'drop', 2, '不要了')
        self.assertEqual(self.project_data()['steps'][0]['who'], b.name)


if __name__ == '__main__':
    unittest.main()
