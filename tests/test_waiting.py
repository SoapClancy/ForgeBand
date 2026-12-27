"""Nothing free: the tool tries again for whoever waits, then asks those who have it."""
import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import unittest

import test_models
from test_models import OLD, P1, P2, P3, PAD, PHONE
from util import until


class Waiting(test_models.Models):
    """b is in another project than a and c."""

    def setUp(self):
        super().setUp()
        self.c = self.chat('claude-3').join()
        for chat in (self.a, self.c):
            chat.run('inbox')
        self.b.run('inbox', cwd=self.other)

    def news(self, chat):
        return chat.run('inbox', cwd=self.other if chat is self.b else self.project)

    def queue(self, chat=None, *things):
        return self.claim(chat or self.b, *things or (PHONE,), more=['--wait'], code=2)

    def beat(self, seconds=0):
        """What every listener does, whichever project it is in."""
        self.later(seconds)
        subprocess.run([sys.executable, '-B', '-c', 'from forgeband import waiting; waiting.beat()'],
                       cwd=self.tool, env=dict(self.env, PYTHONPATH=self.tool), check=True)

    def all_taken(self):
        self.claim(self.a, P1, P2, more=['--minutes', '200'])
        self.claim(self.c, P3, OLD, more=['--minutes', '200'])

    def test_it_is_told_how_to_wait(self):
        self.all_taken()
        self.assertIn('--wait', self.claim(self.b, PHONE, code=2))
        self.beat(1000)
        self.assertNotIn('你等的', self.news(self.b))      # it did not want to

    def test_again_every_five_minutes(self):
        self.all_taken()
        self.assertIn('替你排上队了', self.queue())
        self.a.run('device', 'release', P1, '--leave-on')      # an older tool would do no more:
        self.assertIn('领到了', self.news(self.b))      # it has it at once
        self.assertIn('other', self.a.run('device', 'list'))

    def test_who_lets_its_time_pass(self):
        self.claim(self.a, P1, P2)
        self.claim(self.c, P3, OLD, more=['--minutes', '200'])
        self.queue()
        for minutes in range(5, 30, 5):
            self.beat(300)
            self.assertNotIn('领到了', self.news(self.b), minutes)
        self.beat(400)
        self.assertRegex(self.news(self.b), '你排队等的设备：领到了')
        self.beat(400)
        self.assertNotIn('领到了', self.news(self.b))      # once is enough

    def test_after_fifteen_minutes_the_others_are_asked(self):
        self.all_taken()
        self.queue()
        self.beat(301)
        self.beat(301)
        self.assertNotIn('有人等你', self.news(self.a) + self.news(self.c))
        self.beat(301)
        for chat, some in ((self.a, 'ForgeBand 01'), (self.c, 'ForgeBand 03')):
            said = self.news(chat)
            self.assertIn('有人等你占着的设备：%s（other）要 %s' % (self.b.name, PHONE), said)
            self.assertIn(some, said.split('你占着')[1])
        said = self.news(self.b)
        self.assertIn('已经请 %s（project）、%s（project） 让出来' % (self.a.name, self.c.name), said)
        self.beat(301)
        self.assertNotIn('有人等你占着的设备', re.sub('你上次没做完的.*', '', self.news(self.a), flags=re.S))
        self.assertNotIn('已经请', self.news(self.b))

    def test_it_says_about_when(self):
        self.all_taken()
        self.queue()
        for _ in range(3):
            self.beat(301)
        self.news(self.a)
        self.assertIn('告诉在等的了', self.a.run('device', 'later', '30'))
        self.assertNotIn('有人等你', self.a.run('inbox'))      # that was the answer
        said = self.news(self.b)
        self.assertRegex(said, r'%s（project）说大约 .* 用完你在等的 %s' % (self.a.name, PHONE))
        for _ in range(5):
            self.beat(301)
            self.assertNotIn('有人等你', self.news(self.a))
        self.beat(301)
        self.assertIn('有人等你', self.news(self.a))      # the time it named has come
        self.a.run('device', 'release', P2, '--leave-on')
        self.assertNotIn('有人等你', self.a.run('inbox'))      # and that is an answer as well
        self.assertIn('领到了', self.news(self.b))

    def test_nobody_waits_for_it(self):
        self.all_taken()
        self.assertIn('没人在等', self.a.run('device', 'later', '30', code=2))
        for bad in ('0', '-5', '1000'):
            self.assertIn('几分钟', self.a.run('device', 'later', '--', bad, code=2))

    def test_the_first_to_come_gets_it_first(self):
        self.all_taken()
        d = self.chat('claude-4').join()
        d.run('inbox')
        self.queue(d)
        self.later(1)
        self.queue(self.b)
        self.a.run('device', 'release', P1, '--leave-on')
        self.assertIn('领到了', self.news(d))
        self.assertNotIn('领到了', self.news(self.b))
        self.a.run('device', 'release', P2, '--leave-on')
        self.assertIn('领到了', self.news(self.b))

    def test_it_waits_no_longer(self):
        self.all_taken()
        self.queue()
        self.assertIn('不再替你排队', self.b.run('device', 'release', cwd=self.other))
        self.a.run('device', 'release', '--leave-on')
        self.assertNotIn('领到了', self.news(self.b))
        self.queue(self.a, OLD)
        self.later(1)
        self.c.run('device', 'release', '--leave-on')
        self.assertIn('领到了', self.claim(self.b, PHONE))      # by itself, without waiting

    def test_whoever_left_or_was_stopped_gets_nothing(self):
        self.all_taken()
        self.queue()
        self.b.run('leave', '走了', cwd=self.other)
        self.a.run('device', 'release', P1, '--leave-on')
        self.assertNotIn('other', self.a.run('device', 'list'))
        self.queue(self.a, OLD)
        self.a.run('pause')
        self.c.run('device', 'release', '--leave-on')
        self.assertNotIn(self.a.name + '｜', self.c.run('device', 'list'))

    def test_whoever_took_over_waits_on(self):
        self.all_taken()
        self.queue()
        d = self.chat('claude-9')
        d.run('join', '--takeover', self.b.name, cwd=self.other)
        d.run('inbox', cwd=self.other)
        self.a.run('device', 'release', P1, '--leave-on')
        self.assertIn('领到了', d.run('inbox', cwd=self.other))

    def test_open_and_nobody_claimed_them(self):
        """No AI can be asked for these: maybe the user has them."""
        self.sims(PAD)
        self.queue(self.b, 'iPad Pro')
        for _ in range(3):
            self.beat(301)
        said = self.news(self.b)
        self.assertIn('没有能请的 AI', said)
        self.assertIn('band device ask', said)

    def test_after_hours_it_is_over(self):
        self.all_taken()
        self.queue()
        self.beat(4 * 3600 + 1)
        self.claim(self.a, P1, P2, more=['--minutes', '200'])
        self.claim(self.c, P3, OLD, more=['--minutes', '200'])
        self.assertIn('领到了' if '领到了' in self.b.run('state', cwd=self.other) else '不再替你排',
                      self.news(self.b))

    def test_everybody_can_see_who_waits(self):
        self.all_taken()
        self.queue()
        for _ in range(3):
            self.beat(301)
        self.assertIn('%s（other）在等 %s，15 分钟了，已经请 %s、%s 让出来' % (
            self.b.name, PHONE, self.a.name, self.c.name), self.a.run('device', 'list'))

    def test_an_older_tool_goes_on(self):
        """It writes all columns of the claims it knows, so there may be no new one."""
        self.all_taken()
        self.queue()
        with contextlib.closing(sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))) as db:
            self.assertEqual(len(db.execute('PRAGMA table_info(uses)').fetchall()), 8)

    def test_from_a_sandbox(self):
        """It may not write what is shared: somebody outside does all of it."""
        self.all_taken()
        self.sandboxed()
        self.assertIn('代办', self.claim(self.b, PHONE, more=['--wait']))
        os.rename(os.path.join(self.tmp, 'sims-2'), os.path.join(self.tmp, 'sims'))
        self.outside(self.c)
        with contextlib.closing(sqlite3.connect(os.path.join(self.other, '.forgeband', 'band.db'))) as db:
            asked = [json.loads(r[0]) for r in db.execute("SELECT value FROM meta WHERE key LIKE 'device-%'")]
        self.assertEqual(asked, [['claim', [[PHONE], '跑界面测试', None, False, True]]])
        d = self.chat('claude-8')
        d.run('join', cwd=self.other)
        d.run('inbox', cwd=self.other)
        d.watch(cwd=self.other)      # somebody outside of the sandbox, in that project
        until(lambda: '替你排上队了' in self.b.run('inbox', cwd=self.other))
        self.a.run('device', 'release', P1, '--leave-on')
        self.assertIn('领到了', self.news(self.b))


for name in [n for n in dir(test_models.Models) if n.startswith('test_')]:
    setattr(Waiting, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
