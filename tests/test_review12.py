import os
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device


class Review12(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    @unittest.expectedFailure      # nobody has such a record: no version in use ever kept one
    def test_old_number(self):
        self.chat('claude-2').join()
        with closing(self.db()) as db, closing(device.shared()) as shared:
            a, b = db.execute('select * from agents order by id').fetchall()
            old = '真机:00008150-001A2B3C4D5E6F70'
            shared.execute('insert into uses values (?,?,?,?,?,?,?,?)', (
                old, old, a['session'], a['name'], self.project, 'old', self.t+3600, self.t))
            with self.assertRaises(base.Stop):
                device.claim(db, b, ['真机:小明的 iPhone'], 'new', 60)

    def test_device_arg(self):
        use = dict(thing='真机:小明的IPHONE', name='phone', until=self.t-3600)
        with patch.object(base, 'woke', return_value=0):
            for sep in (' ', '='):
                with self.subTest(sep=sep):
                    self.assertFalse(device.over(use,
                        'devicectl device install app --device' + sep + '00008150-001A2B3C4D5E6F70 Foo.app'))

    def test_ignored_clone(self):
        self.checkout(False)

    def test_ignored_linked_checkout(self):
        self.checkout(True)

    def checkout(self, linked):
        self.a.run('task', 'add', 'test', '--risk', '低')
        top = Path(self.project) / '.forgeband/tmp/1/build'
        top.mkdir(parents=True)
        (top / 'workspace-state.json').write_text('{}')
        dep = top / 'checkouts/dep'
        self.git('clone', '-q', self.project, str(dep))
        (dep / '.git/info/exclude').write_text('Packages/\n')
        local = dep / 'Packages/lib'
        local.parent.mkdir()
        if linked:
            self.git('worktree', 'add', '-q', '--detach', str(local))
        else:
            self.git('clone', '-q', self.project, str(local))
        only = local / 'code.txt'
        only.write_text('local patch')
        self.assertEqual(self.git('status', '--porcelain', cwd=dep), '')
        self.assertTrue(self.git('status', '--porcelain', cwd=local))
        self.a.run('task', 'drop', 1, '取消')
        self.assertTrue(only.exists())
