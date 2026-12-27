import os
import sqlite3
from unittest import mock
from unittest.mock import patch

from util import Case
from forgeband import base, people, quota, work


class Words(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.db1 = self.db()
        self.addCleanup(self.db1.close)
        self.agent = people.team(self.db1)[0]

    def test_age(self):
        with patch.object(quota, 'now', return_value=self.t):
            self.assertEqual(quota.old(dict(at=self.t-1800)), '')
            for age in (1801, 172800):
                at = self.t-age
                self.assertEqual(quota.old(dict(at=at)), '（%s 的数）' % base.clock(at))

    def test_manual(self):
        db, a = self.db1, self.agent
        with patch.object(people.adapter(a).mod, 'MANUAL_QUOTA', True, create=True), \
                patch.object(quota, 'now', return_value=self.t):
            self.assertFalse(quota.advice(db, a, remind=False))
            db.execute("DELETE FROM meta WHERE key = 'quota-hint-1'")
            self.assertIn('登记', quota.advice(db, a))
            self.assertFalse(quota.advice(db, a))
            quota.keep(db, [(quota.account(a), 300, 25, self.t+900, self.t-3601)])
            self.assertIn(base.clock(self.t-3601), quota.advice(db, a))
            quota.keep(db, [(quota.account(a), 300, 26, self.t+900, self.t-3600)])
            self.assertFalse(quota.advice(db, a))

    def test_summary(self):
        b = self.chat('claude-2').join()
        self.a.run('task','add','画图')
        self.a.run('task','claim',1)
        self.a.run('deliver',1,'--commit',self.first,'--to',b.name)
        db = self.db1
        self.assertEqual(work.since_review(db,2,work.live(db,1)), '')
        b.run('inbox')
        b.run('review',1,'--commit',self.first,'--change','--issue','挡住：缺图')
        self.a.run('inbox')
        self.a.run('item','fixed',1,'补图')
        new = self.commit('done')
        self.a.run('deliver',1,'--commit',new)
        c = work.live(db,1)
        s = work.since_review(db,2,c)
        for part in (self.first[:7], 'code.txt', '#1'):
            self.assertIn(part, s)
        self.assertFalse(work.since_review(db,1,c))
        with patch.object(work,'git',side_effect=base.Stop('不可用')):
            self.assertIn('#1', work.since_review(db,2,c))
        with base.tx(db), patch.object(work,'git') as g:
            self.assertIn(self.first[:7], work.since_review(db,2,c))
            g.assert_not_called()

    def test_more_files_than_it_names(self):
        b = self.chat('claude-2').join()
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', self.first, '--to', b.name)
        b.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：缺图')
        for i in range(6):
            with open(os.path.join(self.project, 'f%d' % i), 'w') as f:
                f.write('x')
        self.git('add', '.')
        self.git('commit', '-qm', 'many')
        self.a.run('inbox')
        self.a.run('item', 'fixed', 1, '补图')
        self.a.run('deliver', 1, '--commit', self.git('rev-parse', 'HEAD'))
        out = b.run('inbox')      # as the reviewer reads it
        self.assertIn('改动 6 个文件：f0、f1、f2、f3、f4、…\n等你确认：#1', out)
        self.assertIn('你上次审的是 ' + self.first, out)

    def test_who_may_not_write_still_gets_the_page(self):
        db = mock.Mock()
        db.execute.side_effect = sqlite3.OperationalError('attempt to write a readonly database')
        with patch.object(quota, 'known', return_value=[]), \
                patch.object(quota, 'until', return_value=None):
            self.assertEqual(quota.advice(db, self.agent), '')
