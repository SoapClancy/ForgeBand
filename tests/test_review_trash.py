import os
import sqlite3
import unittest
from util import Case
from forgeband import clean


class Trash(Case):
    def put(self, path, text='x'):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def test_a_namesake_that_waits_there_is_not_overwritten(self):
        trash = os.path.join(self.tmp, 'trash', '1')
        for text in ('first', 'second'):
            clean.aside(self.put(os.path.join(self.tmp, 'work', 'notes.md'), text), trash)
        kept = [open(os.path.join(trash, n)).read() for n in os.listdir(trash)]
        self.assertIn('first', kept)

    def test_only_what_it_put_there_is_deleted(self):
        out = os.path.join(self.tmp, 'mine')
        self.put(os.path.join(out, 'photos', 'a')); os.utime(os.path.join(out, 'photos'), (1, 1))
        os.symlink(out, os.path.join(self.tmp, 'trash'))
        clean.empty(os.path.join(self.tmp, 'trash'))
        self.assertTrue(os.path.exists(os.path.join(out, 'photos', 'a')))

    def test_a_folder_of_the_user_in_there(self):
        self.put(os.path.join(self.tmp, 'trash', 'keep', 'a')); os.utime(os.path.join(self.tmp, 'trash', 'keep'), (1, 1))
        clean.empty(os.path.join(self.tmp, 'trash'))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'trash', 'keep')))

    def closed(self):
        a = self.chat('claude-1').join('--role', '开发')
        a.run('task', 'add', 'x', '--risk', '低'); a.run('task', 'claim', 1)
        return a

    def test_what_was_too_big_to_keep_is_named(self):
        a = self.closed()
        big = self.put(os.path.join(self.project, '.forgeband/tmp/1/recording.mov'))
        os.truncate(big, clean.HEAVY + 1)
        out = a.run('task', 'drop', 1, 'x')
        self.assertFalse(os.path.exists(big))
        self.assertIn('recording.mov', out)

    def test_closed_twice(self):
        a = self.closed()
        path = os.path.join(self.project, '.forgeband/tmp/1/notes.md')
        self.put(path, 'first'); a.run('task', 'drop', 1, 'x')
        self.put(path, 'second')
        a.start('task', 'drop', 1, 'x').communicate()
        kept = os.path.join(self.project, '.forgeband/trash/1')
        self.assertIn('first', [open(os.path.join(kept, n)).read() for n in os.listdir(kept)])


class Board(Case):
    def test_it_came_back(self):
        """Done long ago, and now the same trouble again: somebody has to hear of it."""
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        a.run('board', 'say', '收信太慢')
        db = sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))
        db.execute("UPDATE remarks SET state = 'done'")
        db.commit(); db.close()
        b.run('board', 'say', '收信太慢', '--other')


if __name__ == '__main__':
    unittest.main()
