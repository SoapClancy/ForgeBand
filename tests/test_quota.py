"""Running out of quota, coming back, and the user stopping and starting everyone."""
import json
import os
import subprocess
import time
import unittest

from test_mail import Mail
from test_panel import Panel
from util import Case, ends, until

DAY = 86400


class Back(Mail):
    """x runs out and must be woken when, and only when, it can work again."""

    def tick(self):
        self.a.run('state')      # any command of an agent outside a sandbox passes messages on

    def test_short_window_back_but_long_one_not(self):
        self.quota((300, 100, self.t + 3600), (10080, 98, self.t + 2 * DAY))
        self.assertIn('额度用完了', self.a.run('send', '--to', self.x.name, 'x'))
        self.later(3600 + 301)
        self.tick()
        self.assertEqual(self.pokes(), 0)
        self.later(2 * DAY - 3600 - 2)
        self.tick()
        self.assertEqual(self.pokes(), 0)
        self.later(2)
        self.tick()
        self.assertEqual(self.pokes(), 1)

    def test_back_earlier_than_published(self):
        self.quota((300, 10, self.t + 3600), (10080, 99, self.t + 2 * DAY))
        self.letter()
        self.later(600)
        self.tick()
        self.assertEqual(self.pokes(), 0)
        self.quota((300, 1, self.t + 9000), (10080, 0, self.t + 7 * DAY))
        self.tick()
        self.assertEqual(self.pokes(), 1)

    def test_an_old_reading_changes_nothing(self):
        self.quota((300, 100, self.t + 3600))
        self.tick()
        with open(os.path.join(self.files, 'quota'), 'w') as f:
            json.dump({'at': self.t - 60, 'windows': [
                {'minutes': 300, 'used': 5, 'resets': self.t + 3600}]}, f)
        self.letter()
        self.assertEqual(self.pokes(), 0)

    def test_stopped_by_the_user_stays_stopped(self):
        self.quota((300, 100, self.t + 3600))
        self.letter()
        self.x.run('pause')
        self.later(9000)
        self.tick()
        self.assertEqual(self.pokes(), 0)

    def test_stopping_in_time_saves_where_it_was(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.assertIn('没到停下线', self.x.run('usage', '--stop', 'x', code=2))
        self.quota((300, 85, self.t + 3600))
        self.assertIn('别接大任务', self.x.run('state'))
        self.assertIn('别给它大任务', self.a.run('who'))
        self.later(60)
        self.quota((300, 94, self.t + 3600))
        self.assertIn('没到停下线', self.x.run('usage', '--stop', 'x', code=2))
        self.later(1)
        self.quota((300, 95, self.t + 3600))
        self.x.run('task', 'add', '另一件')
        self.assertIn('不接新任务', self.x.run('task', 'next', code=2))
        self.assertIn('叫你', self.x.run('usage', '--stop', '画到一半，下一步上色'))
        self.later(2999)
        self.tick()
        self.assertEqual(self.pokes(), 0)      # not even for the letter it left itself
        self.later(901)
        self.tick()
        self.assertEqual(self.pokes(), 1)
        self.assertIn('接着做：画到一半，下一步上色', self.x.run('inbox'))

    def test_cut_off_in_the_middle_of_a_task(self):
        """It said nothing: the turn just died. Nobody wrote to it either."""
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.quota((300, 100, self.t + 3600))
        self.tick()
        self.later(3901)
        self.tick()
        self.assertEqual(self.pokes(), 1)
        self.assertIn('你手上的：任务 1 画图', self.x.run('inbox'))
        self.later(700)
        self.tick()
        self.assertEqual(self.pokes(), 1)

    def test_nothing_to_do_no_wake_up(self):
        self.quota((300, 100, self.t + 3600))
        self.tick()
        self.later(9000)
        self.tick()
        self.assertEqual(self.pokes(), 0)

    def test_one_of_the_account_first(self):
        y = self.chat('acme-2').join()
        y.run('inbox')
        before = len(self.woken())
        self.quota((300, 100, self.t + 3600))
        self.a.run('send', '--to', 'all', 'x')
        self.later(3901)
        self.tick()
        self.assertEqual(len(self.woken()) - before, 1)
        self.later(60)
        self.tick()
        self.assertEqual(len(self.woken()) - before, 1)
        self.quota((300, 1, self.t + 18000))      # the first turn left a new reading
        self.tick()
        self.assertEqual(len(self.woken()) - before, 2)

    def test_the_next_one_tries_when_the_first_stays_silent(self):
        y = self.chat('acme-2').join()
        y.run('inbox')
        before = len(self.woken())
        self.quota((300, 100, self.t + 3600))
        self.a.run('send', '--to', 'all', 'x')
        self.later(3901)
        self.tick()
        self.later(601)
        self.tick()
        self.assertIn('acme-2', ''.join(self.woken()[before:]))

    def test_two_projects_share_what_they_know(self):
        other = self.folder('other')
        self.git('init', '-q', cwd=other)
        self.quota((300, 100, self.t + 3600))
        self.tick()
        os.remove(os.path.join(self.files, 'quota'))
        self.a.run('join', cwd=other)
        self.x.run('join', cwd=other)
        self.assertIn('额度用完', self.a.run('who', cwd=other))


class Told(Mail):
    """Quota that only the agent itself can see, and a listener that waits for it."""

    def test_what_may_be_written(self):
        out = self.a.run('usage', '5h:12:11:30', '7d:41.5%:2027-01-20T05:00:00.000Z')
        self.assertIn('5 小时 已用 12%；每周 已用 41%', out)
        row = self.one('SELECT * FROM readings WHERE minutes = 10080')
        self.assertEqual(row['resets'], 1800421200)
        short = self.one('SELECT * FROM readings WHERE minutes = 300')['resets']
        self.assertEqual(time.strftime('%H:%M', time.localtime(short)), '11:30')
        self.assertTrue(self.t < short <= self.t + DAY)
        for wrong in ('5h:12', 'x:1:19:30', '5h:12:soon', '12'):
            self.a.run('usage', wrong, code=2)
        self.later(60)
        self.assertIn('没到停下线', self.a.run('usage', '5h:79:未知', '--stop', 'x', code=2))
        self.later(60)
        self.assertIn('预计 13:07', self.a.run('usage', '5h:99:未知', '--stop', 'x'))

    def test_an_account_with_only_so_much_money_a_month(self):
        self.assertIn('每月 已用 98% ($984.65 / $1000.00)', self.a.run('usage', '月:984.65/1000'))
        row = self.one('SELECT * FROM readings WHERE minutes = 44640')
        first = time.gmtime(row['resets'])
        self.assertEqual((first.tm_mday, first.tm_hour, first.tm_min), (1, 0, 0))
        self.assertTrue(self.t < row['resets'] <= self.t + 31 * DAY)
        self.later(60)
        self.assertIn('每月 已用 0% ($12.50)', self.a.run('usage', 'month:$12.5/-'))      # no limit
        self.later(60)
        self.assertIn('(12 / 50)', self.a.run('usage', '月:12/50点'))
        for wrong in ('月:12', '月:12%:19:30', '月:x/5'):
            self.a.run('usage', wrong, code=2)

    def test_a_listener_waits_for_the_quota(self):
        self.a.run('usage', '5h:95:%d' % (self.t + 3600))
        p = self.a.watch()
        self.letter(self.x, self.a)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(0.6)
        self.later(3500)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(0.6)
        self.later(401)
        self.assertIn('1 封新信', ends(p))

    def test_a_listener_gives_its_chat_time_to_come_back_alone(self):
        self.a.run('task', 'add', 'x')
        self.a.run('task', 'claim', 1)
        self.a.run('usage', '5h:100:%d' % (self.t + 3600))
        p = self.a.watch()
        self.later(3700)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(0.6)
        self.later(201)
        self.assertIn('1 封新信', ends(p))
        self.assertIn('接着做手上的事', self.a.run('inbox'))

    def test_a_reading_is_shown_and_none_is_called_unknown(self):
        self.quota((300, 85, self.t + 3600), (10080, 40, self.t + DAY))
        seen = self.a.run('who').splitlines()
        self.assertTrue(any(self.x.name in s and '已用 85%' in s for s in seen), seen)
        self.assertTrue(any(self.a.name in s and '额度未知' in s for s in seen), seen)

    def test_continuing_wakes_only_who_was_busy(self):
        self.a.run('pause', '--all')
        self.a.run('resume', '--all')
        self.assertEqual(self.pokes(), 0)
        self.x.run('task', 'add', 'x')
        self.x.run('task', 'claim', 1)
        self.a.run('pause', '--all')
        self.assertIn('用户叫停', self.x.run('deliver', 1, '--commit', 'HEAD', code=2))
        self.assertIn('用户叫停中', self.x.run('state'))
        self.a.run('resume', '--all')
        self.assertEqual(self.pokes(), 1)
        self.assertIn('接着做手上的事', self.x.run('inbox'))


class Writing(Panel):
    """The user acts on the dashboard."""

    def setUp(self):
        super().setUp()
        self.x = self.chat('acme-1').join('--role', '审查')
        self.x.run('inbox')
        self.x.run('end')
        self.before = len(self.woken())
        self.open()
        self.key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]

    def act(self, do, body='', key=None, **to):
        if do in ('send', 'stop', 'continue'):
            to.setdefault('project', self.project)
        status, _, out = self.ask('/do', 'POST', json.dumps(
            {'do': do, 'to': to, 'body': body}).encode(), X_Band=self.key if key is None else key)
        return status, json.loads(out)

    def sent(self):
        return {t['name']: t['state'] for t in self.project_data()['sent'][0]['to']}

    def test_only_the_page_itself_may_act(self):
        for bad in ('', 'x', self.key[:-1]):
            self.assertEqual(self.act('stop', key=bad)[0], 403)
        body = json.dumps({'do': 'stop', 'to': {}}).encode()
        self.assertEqual(self.ask('/do', 'POST', body, X_Band=self.key,
                                  Origin='http://evil.example')[0], 403)
        self.assertEqual(self.ask('/do', 'POST', b'[]', X_Band=self.key)[0], 400)
        self.assertEqual(self.act('rm')[0], 400)
        self.assertEqual(self.act('send', ' ')[0], 400)
        self.assertFalse(self.project_data()['paused'])

    def test_one_message_to_all(self):
        self.assertEqual(self.act('send', '先做登录页')[0], 200)
        until(lambda: len(self.woken()) - self.before == 1)
        self.assertEqual(self.sent(), {self.a.name: '还没看', self.x.name: '还没看'})
        out = self.a.run('inbox')
        self.assertIn('用户', out)
        self.assertIn('先做登录页', out)
        self.a.run('done', 3)
        self.x.run('inbox')
        self.assertEqual(self.sent(), {self.a.name: '它说办完了', self.x.name: '看到了'})

    def test_to_one_and_never_to_all_by_mistake(self):
        self.act('send', 'y', project=self.project, agents=[1])
        self.assertEqual(list(self.sent()), [self.a.name])
        self.assertIn('error', self.act('send', 'z', project=self.project, agent=self.a.name)[1])
        self.assertEqual(list(self.sent()), [self.a.name])
        self.assertIn('error', self.act('send', 'z', project='/nowhere')[1])

    def test_waiting_for_quota_is_shown_and_can_be_ended(self):
        with open(os.path.join(self.files, 'quota'), 'w') as f:
            json.dump({'at': self.t, 'windows': [
                {'minutes': 300, 'used': 100, 'resets': self.t + 3600}]}, f)
        self.act('send', 'x', project=self.project, agents=[2])
        until(lambda: '等额度' in self.sent()[self.x.name])
        self.assertEqual(len(self.woken()), self.before)
        self.later(60)
        self.act('back', account='acme')
        until(lambda: len(self.woken()) - self.before == 1)

    def test_stop_and_continue(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.later(1)
        self.act('stop')
        words = {a['name']: a['words'] for a in self.project_data()['agents']}
        self.assertIn('还没停', words[self.x.name])
        self.assertIn('用户叫停', self.x.run('task', 'claim', 1, code=2))
        self.later(1)
        self.assertIn('停下手上的事', self.x.run('state'))
        self.x.run('end')
        self.later(1)
        words = {a['name']: a['words'] for a in self.project_data()['agents']}
        self.assertEqual(words[self.x.name], '已停下')
        self.act('continue')
        until(lambda: len(self.woken()) - self.before == 1)
        self.act('stop', agents=[1], project=self.project)
        self.assertIn('用户叫停', self.a.run('task', 'next', code=2))
        self.assertNotIn('用户叫停', self.x.run('task', 'next'))


class Moments(Case):
    def test_of_two_at_the_same_moment_the_fuller_one_holds(self):
        from forgeband import quota
        self.chat('claude-1').join()
        db = self.db()
        for used, holds in ((20, 20), (100, 100), (20, 100)):
            quota.keep(db, [('acme', 300, used, self.t + 9000, self.t)])
            self.assertEqual(self.one('SELECT used FROM readings')[0], holds)
        quota.keep(db, [('acme', 300, 1, self.t + 9000, self.t + 0.001)])
        self.assertEqual(self.one('SELECT used FROM readings')[0], 1)
        db.close()


if __name__ == '__main__':
    unittest.main()
