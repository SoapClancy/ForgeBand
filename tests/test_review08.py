import os
import subprocess
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device


class Review08(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = Path(self.project) / '.forgeband'
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_dangling_backup(self):
        folder = self.box / 'backup'
        missing = Path(self.tmp) / 'missing'
        folder.symlink_to(missing, target_is_directory=True)
        with closing(self.db()) as db:
            self.assertTrue(base.backup(db, self.project))
        self.assertFalse(missing.exists())

    def test_cross_project_release(self):
        other = self.folder('other')
        self.git('init', '-q', cwd=other)
        self.a.run('join', cwd=other)
        with closing(self.db()) as db, closing(base.open_box(other)) as second:
            a, b = [d.execute('select * from agents limit 1').fetchone() for d in (db, second)]
            self.assertEqual(a['session'], b['session'])
            device.do(db, a, 'claim', ['应用:Foo'], 'first', 60)
            with patch.object(device, 'shared', side_effect=PermissionError):
                device.do(db, a, 'release', [], True)
            self.later(2)
            result = device.do(second, b, 'claim', ['应用:Bar'], 'second', 60)
            self.assertTrue(result.startswith('领到了'), result)
            device.serve(db)
            self.assertEqual([u['name'] for u in device.held(second, b)], ['应用:Bar'])

    def test_notes_conflict(self):
        self.notes(False)

    def test_notes_finished(self):
        self.notes(True)

    def notes(self, finish):
        self.a.run('task', 'add', '临时', '--risk', '低')
        tree = self.box / 'tmp' / '1' / 'work'
        self.git('worktree', 'add', '-q', '-b', 'topic', str(tree))
        for ref in ('left', 'right'):
            self.git('notes', '--ref=' + ref, 'add', '-m', ref, cwd=tree)
        cmd = ['git', '-C', str(tree), 'notes', '--ref=left', 'merge']
        p = subprocess.run(cmd + ['right'], env=self.env, capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        entry = Path(self.git('rev-parse', '--absolute-git-dir', cwd=tree))
        note = entry / 'NOTES_MERGE_WORKTREE' / self.first
        self.assertTrue(note.exists(), p.stderr)
        note.write_text('only here')
        if finish:
            self.git('notes', '--ref=left', 'merge', '--commit', cwd=tree)
        self.assertEqual(self.git('status', '--porcelain', cwd=tree), '')
        self.a.run('task', 'drop', 1, '取消')
        if finish:
            self.assertFalse(tree.exists())
        else:
            self.assertTrue(note.exists())

    def test_drain(self):
        import fcntl
        with closing(self.db()) as db:
            a = db.execute('select * from agents limit 1').fetchone()
            device.do(db, a, 'claim', ['应用:Foo'], 'first', 60)
            with patch.object(device, 'shared', side_effect=PermissionError):
                device.do(db, a, 'release', [], True)
            self.later(2)
            with (self.box / 'device.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                device.do(db, a, 'claim', ['应用:Bar'], 'second', 60)
                self.assertEqual(db.execute(
                    "select count(*) from meta where key like 'device-%'").fetchone()[0], 2)
            self.assertIsNone(device.serve(db))
            self.assertEqual([u['name'] for u in device.held(db, a)], ['应用:Bar'])
