"""What is said when the team database cannot be read: where the copies are if it is damaged, wherever
the damage is, and nothing about putting a copy back while it is whole and only the moment is bad."""
import os
import re
import subprocess
import sys
import unittest

from util import Case

OPEN = '''
import resource, signal, sys
sys.path.insert(0, sys.argv[1])
from forgeband import base
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
if sys.argv[3] == 'full':      # no file may grow, as on a full disk
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
try:
    base.open_box(sys.argv[2], wait=1)
except base.Stop as e:
    print(e)
'''


class Said(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = os.path.join(self.project, '.forgeband')
        self.a.run('task', 'add', '活', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1)
        self.a.run('task', 'close', 1, '好了')
        self.copy, = [n for n in os.listdir(os.path.join(self.box, 'backup'))
                      if re.fullmatch(r'band-[-\d]+\.db', n)]

    def damage(self, table):
        db = self.db()
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size = db.execute('PRAGMA page_size').fetchone()[0]
        page = db.execute('SELECT rootpage FROM sqlite_master WHERE name = ?', (table,)).fetchone()[0]
        db.close()
        with open(os.path.join(self.box, 'band.db'), 'r+b') as f:
            f.seek((page - 1) * size)
            f.write(b'\xff' * size)

    def says_where(self, table):
        self.damage(table)
        out = self.a.run('state', code=2)
        self.assertIn('malformed', out)
        self.assertIn(self.copy, out)
        self.assertIn('由用户决定', out)

    def test_damage_in_the_tasks(self):
        self.says_where('tasks')

    def test_damage_in_the_agents(self):
        self.says_where('agents')

    def test_damage_in_the_letters(self):
        self.says_where('letters')

    def test_damage_on_the_dashboard(self):
        self.damage('tasks')
        r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1])\n'
                            'from forgeband import panel\nprint(panel.data()["projects"][0]["broken"])',
                            self.tool], env=self.a.environ(), stdout=subprocess.PIPE)
        self.assertIn(self.copy, r.stdout.decode())

    def opened(self, how):
        r = subprocess.run([sys.executable, '-c', OPEN, self.tool, self.project, how],
                           env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = r.stdout.decode()
        self.assertTrue(out, 'it opened: this test proves nothing')
        return out

    def test_a_full_disk_is_no_damage(self):
        for end in ('-wal', '-shm'):
            if os.path.exists(os.path.join(self.box, 'band.db' + end)):
                os.remove(os.path.join(self.box, 'band.db' + end))
        self.assertNotIn('恢复哪一份', self.opened('full'))

    def test_somebody_writing_for_long_is_no_damage(self):
        """The first command after a project was moved has to write, and has to wait for its turn."""
        db = self.db()
        db.execute("UPDATE meta SET value = '/somewhere/else' WHERE key = 'root'")
        db.execute('BEGIN IMMEDIATE')
        try:
            self.assertNotIn('恢复哪一份', self.opened(''))
        finally:
            db.execute('ROLLBACK')
            db.close()


if __name__ == '__main__':
    unittest.main()
