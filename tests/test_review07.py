import fcntl
import os
import subprocess
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device


class Review07(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = Path(self.project) / '.forgeband'
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_without_lock(self):
        self.release_case(False)

    def test_busy_release(self):
        self.release_case(True)

    def release_case(self, busy):
        with closing(self.db()) as db:
            a = db.execute('SELECT * FROM agents LIMIT 1').fetchone()
            args = (['应用:Foo'], 'first', 60, False)
            device.do(db, a, 'claim', *args)
            with patch.object(device, 'shared', side_effect=PermissionError):
                device.do(db, a, 'release', [], True)
            self.later(2)
            with (self.box / 'device.lock').open('a') as lock:
                if busy:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                result = device.do(db, a, 'claim', ['应用:Foo'], 'again', 60, False)
            device.serve(db)
            if '领到了' in result and '没收到信' not in result:
                self.assertTrue(device.held(db, a), result)

    def test_separate_backup(self):
        self.backup_case(False)

    def test_shared_backup(self):
        self.backup_case(True)

    def backup_case(self, linked):
        other = self.folder('other')
        self.git('init', '-q', cwd=other)
        self.chat('claude-2').run('join', cwd=other)
        backup = self.box / 'backup'
        with closing(self.db()) as db:
            self.assertIsNone(base.backup(db, self.project))
        first, = backup.glob('band-*.db')
        target = Path(other) / '.forgeband'
        if linked:
            (target / 'backup').symlink_to(backup, target_is_directory=True)
        with closing(base.raw(str(target / 'band.db'))) as db:
            for i in range(10):
                with patch.object(base.time, 'time', return_value=self.t + i):
                    base.backup(db, other)
        self.assertTrue(first.exists())

    def test_merge_rebase(self):
        self.rebase_case('--merge', 'rebase-merge')

    def test_apply_rebase(self):
        self.rebase_case('--apply', 'rebase-apply')

    def rebase_case(self, backend, state):
        self.a.run('task', 'add', '临时', '--risk', '低')
        tree = self.box / 'tmp' / '1' / 'work'
        self.git('worktree', 'add', '-q', '-b', 'topic', str(tree))
        for folder, text in [(tree, 'topic'), (Path(self.project), 'main')]:
            (folder / 'code.txt').write_text(text + '\n')
            self.git('commit', '-qam', text, cwd=folder)
        (tree / 'code.txt').write_text('only in autostash\n')
        p = subprocess.run(['git', '-C', str(tree), 'rebase', backend, '--autostash',
                            'main'], env=self.env, capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        entry = Path(self.git('rev-parse', '--absolute-git-dir', cwd=tree))
        saved = entry / state / 'autostash'
        self.assertTrue(saved.exists(), p.stderr)
        self.git('restore', '--source=HEAD', '--staged', '--worktree', 'code.txt', cwd=tree)
        self.assertEqual(self.git('status', '--porcelain', cwd=tree), '')
        self.a.run('task', 'drop', 1, '取消')
        self.assertTrue(saved.exists())
