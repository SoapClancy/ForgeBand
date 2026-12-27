from pathlib import Path
from unittest.mock import patch
from util import Case
from forgeband import base, device


class Review13(Case):
    def test_process_forms(self):
        use = dict(thing='真机:Foo', name='Foo', until=self.t-3600)
        with patch.object(base, 'woke', return_value=0), patch.object(device, 'now', return_value=self.t):
            for arg in ('id=', '--device ', '--device=', '--device="'):
                self.assertFalse(device.over(use, 'cmd ' + arg + '00008150-001A2B3C4D5E6F70'))
            self.assertTrue(device.over(use, 'cmd --ticks=1700008150'))

    def test_linked_dirty(self):
        self.local('dirty')

    def test_linked_locked(self):
        self.local('locked')

    def test_linked_hidden(self):
        self.local('hidden')

    def local(self, mode):
        a = self.chat('claude-1').join()
        a.run('task', 'add', 'test', '--risk', '低')
        top = Path(self.project) / '.forgeband/tmp/1/build'
        top.mkdir(parents=True)
        (top / 'workspace-state.json').write_text('{}')
        dep = top / 'checkouts/dep'
        self.git('clone', '-q', self.project, str(dep))
        (dep / '.git/info/exclude').write_text('Packages/\n')
        source = Path(self.tmp) / 'source'
        self.git('clone', '-q', self.project, str(source))
        local = dep / 'Packages/lib'
        local.parent.mkdir()
        self.git('worktree', 'add', '-q', '--detach', str(local), cwd=source)
        if mode == 'locked':
            self.git('worktree', 'lock', str(local), cwd=source)
        else:
            if mode == 'hidden':
                self.git('update-index', '--skip-worktree', 'code.txt', cwd=local)
            (local / 'code.txt').write_text('local patch')
        head = self.git('rev-parse', 'HEAD', cwd=local)
        a.run('task', 'drop', 1, '取消')
        if mode == 'locked':
            self.git('cat-file', '-e', head, cwd=source)
            self.assertIn('locked', self.git('worktree', 'list', '--porcelain', cwd=source))
        self.assertTrue((local / 'code.txt').exists())
