"""What all projects share is copied too: into one folder, not too often, and not without end."""
import os
import re
import shutil
import sqlite3
import time
import unittest
from unittest import mock

from util import Case

from forgeband import board, panel

HOUR = 3600


class Shared(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.local = os.path.join(self.tmp, 'local')
        self.shared = os.path.join(self.local, 'machine.db')
        self.folder = os.path.join(self.local, 'backup')
        self.a.run('board', 'say', '第一条留言')

    def close(self, before=lambda: None):
        i = self.a.run('task', 'add', '活', '--risk', '低').split('任务 ')[1].split(' ')[0]
        self.a.run('task', 'claim', i)
        self.a.run('deliver', i)
        before()
        out = self.a.run('task', 'close', i, '好了')
        self.assertIn('关闭了', out)
        return out

    def saved(self):
        """Oldest first."""
        some = os.listdir(self.folder) if os.path.isdir(self.folder) else []
        return sorted(n for n in some if re.fullmatch(r'machine-\d{6}-\d{8}-\d{6}-\d{3}\.db', n))

    def age(self, name, hours):
        t = time.time() - hours * HOUR
        os.utime(os.path.join(self.folder, name), (t, t))

    def words(self, path):
        db = sqlite3.connect(path)
        try:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            return [r[0] for r in db.execute('SELECT body FROM remarks ORDER BY id')]
        finally:
            db.close()

    def spoil(self):
        with open(self.shared, 'r+b') as f:
            f.write(b'rubbish' * 200)

    def test_a_whole_copy_in_one_place_and_none_too_soon(self):
        self.assertNotIn('没备份成', self.close())
        one, = self.saved()
        self.assertEqual(os.listdir(self.folder), [one])      # and nothing half done
        self.assertEqual(self.words(os.path.join(self.folder, one)), ['第一条留言'])
        teams = os.listdir(os.path.join(self.project, '.forgeband', 'backup'))
        self.assertTrue(teams and all(n.startswith('band-') for n in teams), teams)
        self.close()
        self.assertEqual(self.saved(), [one])
        self.age(one, 3.9)
        self.close()
        self.assertEqual(self.saved(), [one])
        self.age(one, 4.1)
        self.close()
        self.assertEqual(len(self.saved()), 2)

    def test_a_clock_that_was_put_back_does_not_end_it(self):
        self.close()
        self.age(self.saved()[0], -30)
        self.close()
        self.assertEqual(len(self.saved()), 2)

    def test_only_ten_and_only_its_own(self):
        os.makedirs(self.folder)
        for n in range(12):
            name = 'machine-%06d-20260101-000000-000.db' % (n + 1)
            open(os.path.join(self.folder, name), 'w').close()
            self.age(name, 100 + n)      # the clock went back all the time
        for name in ('我的.db', 'band-20260101-000000-000.db', 'part-1'):
            open(os.path.join(self.folder, name), 'w').close()
        self.age('part-1', 2)      # somebody was killed there
        self.close()
        saved = self.saved()
        self.assertEqual(len(saved), 10)
        self.assertEqual(saved[0], 'machine-000004-20260101-000000-000.db')
        self.assertTrue(saved[-1].startswith('machine-000013-'), saved)
        self.assertEqual(sorted(set(os.listdir(self.folder)) - set(saved)),
                         ['band-20260101-000000-000.db', '我的.db'])

    def test_a_damaged_one_does_not_push_out_the_good_copies(self):
        self.close()
        one, = self.saved()
        self.age(one, 5)
        self.spoil()
        out = self.close()      # the task is closed all the same
        self.assertIn('共用数据库没备份成：坏的是几个项目共用的 ' + self.shared, out)
        self.assertIn('最新的是 ' + os.path.join(self.folder, one), out)
        self.assertIn('占着设备的要重新登记', out)
        self.assertEqual(os.listdir(self.folder), [one])
        os.remove(self.shared)      # what the words say, step by step
        shutil.copy(os.path.join(self.folder, one), self.shared)
        self.assertIn('第一条留言', self.a.run('board', 'list'))
        self.assertNotIn('没备份成', self.close())

    def test_only_a_part_is_damaged(self):
        """Most commands still work then, so it has to be said in full where it is found."""
        self.close()
        one, = self.saved()
        self.age(one, 5)
        db = sqlite3.connect(self.shared)
        page, size = (db.execute(sql).fetchone()[0] for sql in (
            "SELECT rootpage FROM sqlite_master WHERE name = 'remarks'", 'PRAGMA page_size'))
        db.close()
        with open(self.shared, 'r+b') as f:
            f.seek((page - 1) * size)
            f.write(b'\xff' * size)
        out = self.close()
        self.assertIn('坏的是几个项目共用的 ' + self.shared, out)
        self.assertIn(one, out)
        self.assertEqual(os.listdir(self.folder), [one])
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertIn('坏的是几个项目共用的', panel.data()['wrong'])

    def test_after_a_copy_was_put_back_the_ai_hears_the_next_reply(self):
        def reply(*words):
            with mock.patch.dict(os.environ, self.env, clear=True):
                for text in words:
                    board.decide(1, text, None)
        reply('一')
        self.a.run('inbox')
        self.close()
        reply('二', '三')
        self.assertIn('三', self.a.run('inbox'))
        shutil.copy(os.path.join(self.folder, self.saved()[0]), self.shared)
        reply('四')
        self.assertIn('用户：四', self.a.run('inbox'))
        self.assertNotIn('用户', self.a.run('inbox'))

    def test_damaged_before_there_was_a_copy(self):
        self.spoil()
        out = self.close()
        self.assertIn('留言板从头来。占着设备的要重新登记', out)
        self.assertNotIn('最新的是', out)
        self.assertEqual(self.saved(), [])

    def test_who_may_not_write_there_says_nothing(self):
        """As in a sandbox: the next one who may does it."""
        os.chmod(self.local, 0o500)
        os.chmod(self.shared, 0o400)
        try:
            out = self.close()
        finally:
            os.chmod(self.local, 0o700)
            os.chmod(self.shared, 0o600)
        self.assertNotIn('共用数据库', out)
        self.assertEqual(self.saved(), [])
        self.close()
        self.assertEqual(len(self.saved()), 1)

    def test_somebody_writes_for_long(self):
        db = sqlite3.connect(self.shared, isolation_level=None)
        self.addCleanup(db.close)
        self.assertNotIn('共用数据库', self.close(lambda: db.execute('BEGIN IMMEDIATE')))
        self.assertEqual(self.saved(), [])

    def test_a_link_to_elsewhere_is_left_alone(self):
        there = self.folder + '-2'
        os.mkdir(there)
        os.symlink(there, self.folder)
        self.assertIn('共用数据库没备份成：%s 是通到别处的链接' % self.folder, self.close())
        self.assertEqual(os.listdir(there), [])


if __name__ == '__main__':
    unittest.main()
