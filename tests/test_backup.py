"""A copy of the team database after every closed task, and what is said when the database is lost."""
import fcntl
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

from util import Case, until


class Backup(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = os.path.join(self.project, '.forgeband')
        self.folder = os.path.join(self.box, 'backup')
        from forgeband import base
        self.base = base

    def close(self, code=0):
        i = self.a.run('task', 'add', '活', '--risk', '低').split('任务 ')[1].split(' ')[0]
        self.a.run('task', 'claim', i)
        self.a.run('deliver', i)
        return self.a.run('task', 'close', i, '好了', code=code)

    def saved(self):
        return sorted(n for n in os.listdir(self.folder) if re.fullmatch(r'band-[-\d]+\.db', n))

    def look(self, name, sql):
        db = sqlite3.connect(os.path.join(self.folder, name))
        try:
            return db.execute(sql).fetchone()[0]
        finally:
            db.close()

    def test_every_closed_task_leaves_a_whole_copy(self):
        self.close()
        name, = self.saved()
        self.assertEqual(os.listdir(self.folder), [name])      # and nothing else
        self.assertEqual(self.look(name, "SELECT state FROM tasks WHERE id = 1"), 'closed')
        self.assertEqual(self.look(name, 'PRAGMA integrity_check'), 'ok')
        self.a.run('task', 'add', '不要的')
        self.a.run('task', 'drop', 2, '不做')
        self.assertEqual(len(self.saved()), 2)

    def test_a_lost_database_can_be_put_back(self):
        self.close()
        self.a.run('task', 'add', '备份以后的')
        wal = os.path.join(self.box, 'band.db-wal')
        with open(os.path.join(self.box, 'band.db'), 'r+b') as f:
            f.write(b'x' * 8192)
        out = self.a.run('state', code=2)
        name, = self.saved()
        for words in (name, self.folder, 'band.db-wal', '由用户决定', '不要新建空的'):
            self.assertIn(words, out)
        for end in ('', '-wal', '-shm'):      # what it says
            if os.path.exists(os.path.join(self.box, 'band.db' + end)):
                os.rename(os.path.join(self.box, 'band.db' + end),
                          os.path.join(self.tmp, 'bad' + end))
        shutil.copy(os.path.join(self.folder, name), os.path.join(self.box, 'band.db'))
        self.assertFalse(os.path.exists(wal))
        self.assertNotIn('备份以后的', self.a.run('task', 'list'))
        self.assertIn('活', self.a.run('task', 'show', 1))
        self.close()
        self.assertEqual(self.one('PRAGMA journal_mode')[0], 'wal')

    def test_only_the_last_ten_and_only_our_own(self):
        os.makedirs(self.folder)
        strange = ['我的备份.db', 'band-old.db', 'band-20261226-161130-001.db.txt', 'notes']
        for name in strange:
            open(os.path.join(self.folder, name), 'w').close()
        for n in range(12):      # names say the opposite of their age: the clock was put back
            path = os.path.join(self.folder, 'band-20991231-2359%02d-000.db' % (59 - n))
            open(path, 'w').close()
            os.utime(path, (time.time() - 9000 + n,) * 2)
        self.close()
        ours = self.saved()
        self.assertEqual(len(ours), 10)
        self.assertEqual(ours[:-1], [      # they got their numbers in the order they were made
            'band-%06d-20991231-2359%02d-000.db' % (n + 1, 59 - n) for n in range(3, 12)])
        self.assertTrue(ours[-1].startswith('band-000013-'), ours)
        for name in strange:
            self.assertTrue(os.path.exists(os.path.join(self.folder, name)), name)

    def test_the_number_says_which_is_newer_and_no_clock(self):
        os.makedirs(self.folder)
        t = time.time()
        for n in range(10):      # of an older version of the tool, and from the future
            path = os.path.join(self.folder, 'band-20991231-2359%02d-000.db' % n)
            open(path, 'w').close()
            os.utime(path, (t + 9e6 + n,) * 2)
        db = self.db()
        for n in range(11, 23):      # every time the clock was put back by a day
            with mock.patch.object(self.base.time, 'time', return_value=t - n * 86400):
                self.assertIsNone(self.base.backup(db, self.project))
            new, = [x for x in self.saved() if x.startswith('band-%06d-' % n)]      # it stays
            os.utime(os.path.join(self.folder, new), (t - n * 86400,) * 2)
            self.assertEqual(len(self.saved()), 10)
        db.close()
        self.assertEqual([int(x[5:11]) for x in self.saved()], list(range(13, 23)))
        out = str(self.base.broken(self.project, 'x'))
        self.assertEqual(re.findall(r'band-0+(\d+)-', out), [str(n) for n in range(22, 12, -1)])

    def test_chats_with_an_older_version_make_copies_in_between(self):
        """Theirs have no number, and are the newest all the same."""
        for _ in range(10):
            self.close()
        later = ['band-20200101-0000%02d-000.db' % n for n in range(8)]
        for n, name in enumerate(later):
            shutil.copy(os.path.join(self.folder, self.saved()[0]), os.path.join(self.folder, name))
            os.utime(os.path.join(self.folder, name), (time.time() - 60 + n,) * 2)
        out = str(self.base.broken(self.project, 'x'))
        self.assertIn('从新到旧：%s、%s' % (later[7], later[6]), out)
        self.close()
        self.assertEqual([n[5:11] for n in self.saved()], ['%06d' % n for n in range(10, 20)])
        self.assertEqual([n[12:] for n in self.saved()[1:9]], [n[5:] for n in later])

    def test_one_that_the_user_locked_does_not_stop_the_cleaning(self):
        self.close()
        locked = os.path.join(self.folder, self.saved()[0])
        os.chflags(locked, stat.UF_IMMUTABLE)
        self.addCleanup(os.chflags, locked, 0)
        for _ in range(12):
            self.assertNotIn('没备份成', self.close())
        self.assertEqual(len(self.saved()), 11)

    def test_a_damaged_database_does_not_push_out_good_copies(self):
        self.close()
        good = self.saved()
        db = self.db()
        for _ in range(60):
            self.base.note(db, 1, '占地方' * 200)
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size = db.execute('PRAGMA page_size').fetchone()[0]
        root = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'probes' OR type ="
                          " 'index' ORDER BY rootpage DESC").fetchone()[0]
        db.close()
        with open(os.path.join(self.box, 'band.db'), 'r+b') as f:
            f.seek((root - 1) * size)
            f.write(b'\xff' * size)
        db = self.db()
        try:
            for _ in range(12):
                self.assertTrue(self.base.backup(db, self.project))
        finally:
            db.close()
        self.assertEqual(self.saved(), good)
        self.assertEqual(os.listdir(self.folder), good)

    def test_a_copy_that_fails_is_said_and_the_task_is_closed(self):
        with open(self.folder, 'w') as f:
            f.write('a file in the way')
        self.assertIn('没备份成', self.close())
        self.assertEqual(self.one('SELECT state FROM tasks')[0], 'closed')

    def test_whole_while_others_write(self):
        """Two rows always change together; a copy must never show one without the other."""
        db = self.db()
        db.execute('CREATE TABLE pair (id INTEGER, n INTEGER, fill TEXT)')
        db.execute("INSERT INTO pair VALUES (1, 0, ''), (2, 0, '')")
        script = ('import sqlite3, sys\n'
                  'db = sqlite3.connect(sys.argv[1], timeout=30, isolation_level=None)\n'
                  'while True:\n'
                  '    db.execute("BEGIN IMMEDIATE")\n'
                  '    for i in (1, 2):\n'
                  '        db.execute("UPDATE pair SET n = n + 1, fill = hex(randomblob(9000))'
                  ' WHERE id = ?", (i,))\n'
                  '    db.execute("COMMIT")\n')
        busy = [subprocess.Popen([sys.executable, '-c', script, os.path.join(self.box, 'band.db')])
                for _ in range(3)]
        try:
            until(lambda: db.execute('SELECT n FROM pair').fetchone()[0] > 5)
            for _ in range(25):
                self.assertIsNone(self.base.backup(db, self.project))
                last = max(self.saved(), key=lambda n: os.path.getmtime(
                    os.path.join(self.folder, n)))
                self.assertEqual(self.look(last, 'SELECT count(DISTINCT n) FROM pair'), 1)
                self.assertEqual(self.look(last, 'PRAGMA integrity_check'), 'ok')
        finally:
            for p in busy:
                p.kill()
                p.wait()
            db.close()

    def test_killed_in_the_middle(self):
        """Whatever has a real name is whole, whenever the program was killed."""
        db = self.db()
        db.execute('CREATE TABLE big (fill BLOB)')
        for _ in range(8):
            db.execute('INSERT INTO big VALUES (randomblob(4000000))')
        db.close()
        script = ('import sys; sys.path.insert(0, sys.argv[1])\nfrom forgeband import base\n'
                  'db = base.open_box(sys.argv[2])\nprint("go", flush=True)\n'
                  'while True: base.backup(db, sys.argv[2])\n')
        left = 0
        for n in range(14):
            p = subprocess.Popen([sys.executable, '-c', script, self.tool, self.project],
                                 stdout=subprocess.PIPE)
            p.stdout.readline()
            time.sleep(0.02 + n * 0.017)
            p.send_signal(signal.SIGKILL)
            p.wait()
            p.stdout.close()
            left += any(x.startswith('part-') for x in os.listdir(self.folder))
        self.assertTrue(left)      # it really was in the middle at least once
        for name in self.saved():
            self.assertEqual(self.look(name, 'PRAGMA quick_check'), 'ok')
            self.assertEqual(self.look(name, 'SELECT count(*) FROM big'), 8)
        parts = [x for x in os.listdir(self.folder) if x.startswith('part-')]
        self.close()
        self.assertTrue(set(parts) <= set(os.listdir(self.folder)))      # may still be at work
        for x in parts:
            os.utime(os.path.join(self.folder, x), (time.time() - 4000,) * 2)
        self.close()
        self.assertEqual([x for x in os.listdir(self.folder) if x.startswith('part-')], [])

    def test_another_one_at_work_is_left_alone(self):
        os.makedirs(self.folder)
        other = os.path.join(self.folder, 'part-%d5' % os.getpid())
        open(other, 'w').close()
        db = self.db()
        self.assertIsNone(self.base.backup(db, self.project))
        db.close()
        self.assertTrue(os.path.exists(other))

    def test_only_what_the_tool_made_goes(self):
        os.makedirs(self.folder)
        mine = ['part-notes.txt', 'part-', 'part-1.db', 'part-%d-notes' % os.getpid(), 'x-part-1']
        for name in mine + ['part-1', 'part-1-journal', 'part-2-wal']:
            open(os.path.join(self.folder, name), 'w').close()
            os.utime(os.path.join(self.folder, name), (1, 1))
        db = self.db()
        self.assertIsNone(self.base.backup(db, self.project))
        db.close()
        self.assertEqual(sorted(set(os.listdir(self.folder)) - set(self.saved())), sorted(mine))

    def test_a_folder_that_may_belong_to_others_too_is_left_alone(self):
        elsewhere = os.path.join(self.tmp, 'elsewhere')
        os.mkdir(elsewhere)
        os.symlink(elsewhere, self.folder)
        self.assertIn('没备份成：%s 是通到别处的链接' % self.folder, self.close())
        self.assertEqual(os.listdir(elsewhere), [])

    def test_the_other_database_is_the_damaged_one(self):
        """The one all projects share: nobody may put back a copy of the team's for that."""
        self.close()
        self.a.run('device', 'claim', '应用:Foo', '--for', '试')
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        with open(shared, 'r+b') as f:
            f.write(b'rubbish' * 200)
        out = self.a.run('device', 'claim', '应用:Bar', '--for', '试', code=2)
        self.assertIn('坏的是几个项目共用的 ' + shared, out)
        self.assertNotIn('恢复哪一份', out)

    def test_sixteen_at_once(self):
        script = ('import sys; sys.path.insert(0, sys.argv[1])\nfrom forgeband import base\n'
                  'db = base.open_box(sys.argv[2])\n'
                  'for _ in range(5):\n    x = base.backup(db, sys.argv[2])\n'
                  '    if x: sys.exit(x)\n')
        some = [subprocess.Popen([sys.executable, '-c', script, self.tool, self.project],
                                 stderr=subprocess.PIPE) for _ in range(16)]
        self.assertEqual([p.communicate(timeout=60)[1].decode() for p in some], [''] * 16)
        self.assertLessEqual(len(self.saved()), 10)
        self.assertEqual(sorted(os.listdir(self.folder)), self.saved())
        for name in self.saved():
            self.assertEqual(self.look(name, 'PRAGMA integrity_check'), 'ok')

    def test_only_what_was_changed_goes_to_the_disk(self):
        """A flush empties the cache of the whole drive: not for a look, and not for nothing."""
        db, asked = self.db(), []
        with mock.patch.object(self.base, 'ask', lambda *args: asked.append(args)):
            with self.base.tx(db):
                db.execute("UPDATE agents SET seen = 1 WHERE name = 'nobody'")
            with self.assertRaises(ZeroDivisionError), self.base.tx(db):
                self.base.note(db, None, 'x')
                1 / 0
            self.assertEqual(asked, [])
            with self.base.tx(db):
                self.base.note(db, None, 'x')
        db.close()
        self.assertEqual(asked, [(os.path.realpath(self.box), fcntl.F_FULLFSYNC)])

    def test_a_disk_that_cannot_do_it_keeps_the_write(self):
        db = self.db()
        with mock.patch.object(self.base.fcntl, 'fcntl', side_effect=OSError):
            with self.base.tx(db):
                self.base.note(db, None, 'kept')
        self.assertEqual(self.one("SELECT count(*) FROM events WHERE body = 'kept'")[0], 1)
        db.close()


if __name__ == '__main__':
    unittest.main()
