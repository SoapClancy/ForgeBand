"""The reviewer's own script, word for word: a link that waits where a backup is written must not lead
to another database."""
import os
import subprocess
import sys
import unittest

from util import REPO, Case

SCRIPT = '''
import os, sqlite3, tempfile
from pathlib import Path
from forgeband import base
with tempfile.TemporaryDirectory(dir='.') as t:
    p=Path(t).resolve()
    b=p/base.BOX/'backup'
    b.mkdir(parents=True)
    other=p/'other.db'
    with sqlite3.connect(other) as c:
        c.execute('create table valuable(x)')
    (b/('part-%d'%os.getpid())).symlink_to(other)
    with sqlite3.connect(':memory:') as db:
        db.execute('create table team(x)')
        print(base.backup(db,str(p)))
    with sqlite3.connect(other) as c:
        print(c.execute('select name from sqlite_master').fetchall())
        c.execute('select * from valuable')
'''


class Link(Case):
    def test_a_link_where_the_backup_is_written(self):
        r = subprocess.run([sys.executable, '-c', SCRIPT], cwd=self.tmp, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONPATH=REPO))
        self.assertEqual((r.returncode, r.stdout.decode()), (0, "None\n[('valuable',)]\n"))


if __name__ == '__main__':
    unittest.main()
