"""One wrong bit in an index: quick_check does not compare an index with its table and says ok, while
every command that needs the row fails. Neither may the other database be blamed for it, nor may
copies of it push out the good ones."""
import os
import re
import sqlite3
import unittest

from util import Case


class Index(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = os.path.join(self.project, '.forgeband')
        for title in ('一', '二'):
            self.a.run('task', 'add', title, '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1)
        self.a.run('task', 'close', 1, '好了')
        self.good = self.saved()
        db = self.db()
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size = db.execute('PRAGMA page_size').fetchone()[0]
        page = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'tasks_by_state'"
                          ).fetchone()[0]
        db.close()
        with open(os.path.join(self.box, 'band.db'), 'r+b') as f:
            data = f.read()
            f.seek(data.index(b'open', (page - 1) * size, page * size) + 3)
            f.write(b'o')      # 'open' is now 'opeo', in the index only
        db = self.db()
        self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0], 'ok')
        self.assertNotEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        db.close()

    def saved(self):
        return sorted(n for n in os.listdir(os.path.join(self.box, 'backup'))
                      if re.fullmatch(r'band-[-\d]+\.db', n))

    def test_the_right_one_is_blamed(self):
        out = self.a.run('task', 'claim', 2, code=2)
        self.assertIn('malformed', out)
        self.assertNotIn('团队数据库是好的', out)
        self.assertIn(self.good[0], out)
        shared = sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))
        self.assertEqual(shared.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        shared.close()

    def test_copies_of_it_do_not_push_out_the_good_one(self):
        from forgeband import base
        db = self.db()
        for _ in range(11):
            base.backup(db, self.project)
        db.close()
        self.assertIn(self.good[0], self.saved())


if __name__ == '__main__':
    unittest.main()
