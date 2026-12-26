import os
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device, mail


class Review06(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = Path(self.project) / '.forgeband'
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_tmp_parent_link(self):
        other = Path(self.folder('unrelated'))
        tmp = self.box / 'tmp'
        if tmp.exists():
            tmp.rmdir()
        tmp.symlink_to(other, target_is_directory=True)
        (other / '1').mkdir()
        only = other / '1' / 'only.txt'
        only.write_text('keep')
        self.a.run('task', 'add', '临时', '--risk', '低')
        self.a.run('task', 'drop', 1, '取消')
        self.assertTrue(only.exists())

    def test_backup_unrelated(self):
        folder = self.box / 'backup'
        folder.mkdir(exist_ok=True)
        other = folder / 'part-notes.txt'
        other.write_text('keep')
        os.utime(other, (1, 1))
        with closing(self.db()) as db:
            self.assertIsNone(base.backup(db, self.project))
        self.assertTrue(other.exists())

    def test_backup_snapshot(self):
        with closing(self.db()) as db, closing(self.db()) as writer:
            writer.execute('BEGIN IMMEDIATE')
            base.put(writer, 'pending06', 'no')
            self.assertIsNone(base.backup(db, self.project))
            writer.commit()
        path, = (self.box / 'backup').glob('band-*.db')
        with closing(sqlite3.connect(str(path))) as copy:
            self.assertEqual(copy.execute('pragma integrity_check').fetchone()[0], 'ok')
            self.assertFalse(base.get(copy, 'pending06'))

    def test_paused_claim(self):
        with closing(self.db()) as db:
            a = db.execute('select * from agents limit 1').fetchone()
            with patch.object(device, 'shared', side_effect=PermissionError):
                device.do(db, a, 'claim', ['应用:Example06'], 'test', 60, False)
            with base.tx(db):
                mail.pause(db)
            device.serve(db)
            self.assertFalse(device.held(db, a))

    def test_invalid_action(self):
        with closing(self.db()) as db:
            with base.tx(db):
                base.put(db, 'device-1.000-1', '["unknown", []]')
                base.put(db, 'device-2.000-1', '["claim", [["应用:Example06"], "test", 60]]')
            device.serve(db)
            self.assertEqual(len(device.listed()), 1)

    def test_expired_active_app(self):
        self.chat('claude-2').join()
        with closing(self.db()) as db:
            a, b = db.execute('select * from agents order by id').fetchall()
            device.claim(db, a, ['应用:Foo'], 'test', 1)
            self.later(661)
            with patch.object(device, 'working', return_value='/Applications/Foo.app/Contents/MacOS/Foo'):
                with self.assertRaises(base.Stop):
                    device.claim(db, b, ['应用:/Applications/Foo.app'], 'test', 1)
