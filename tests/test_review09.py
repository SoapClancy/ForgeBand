import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device


class Review09(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.box = Path(self.project) / '.forgeband'
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_build_repository(self):
        self.repository(True)

    def test_plain_repository(self):
        self.repository(False)

    def repository(self, marker):
        self.a.run('task', 'add', 'test', '--risk', '低')
        folder = self.box / 'tmp' / '1' / 'build'
        repo = folder / 'manual'
        repo.mkdir(parents=True)
        self.git('init', '-q', cwd=repo)
        only = repo / 'only.txt'
        only.write_text('keep')
        if marker:
            (folder / 'CMakeCache.txt').write_text('# This is the CMakeCache file.')
        self.a.run('task', 'drop', 1, '取消')
        self.assertTrue(only.exists())

    def test_renew_between_read_and_delete(self):
        other = self.folder('other')
        self.git('init', '-q', cwd=other)
        self.a.run('join', cwd=other)
        sim = 'A0000001-0000-4000-8000-000000000000'
        data = {sim: dict(udid=sim, name='Test - Claude', state='Shutdown')}
        with closing(self.db()) as db, closing(base.open_box(other)) as second:
            a, b = [d.execute('select * from agents limit 1').fetchone() for d in (db, second)]
            with patch.object(device, 'simulators', return_value=(data, [])):
                device.claim(db, a, [sim], 'first', 60)
            self.later(1)

            def during_list():
                self.later(1)
                with patch.object(device, 'simulators', return_value=(data, [])):
                    device.claim(second, b, [sim], 'renew', 60)
                return data, []

            with patch.object(device, 'simulators', side_effect=during_list):
                device.release(db, a, [], at=self.t)
            self.assertEqual([u['why'] for u in device.held(second, b)], ['renew'])

    def test_old_table(self):
        with closing(base.machine()) as shared:
            shared.execute('CREATE TABLE uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT,'
                           ' agent TEXT, root TEXT, why TEXT, until REAL)')
        with closing(self.db()) as db:
            a = db.execute('select * from agents limit 1').fetchone()
            device.do(db, a, 'claim', ['应用:Foo'], 'test', 60)
            device.serve(db)
            self.assertTrue(device.held(db, a))

    def test_link_age(self):
        folder = self.box / 'backup'
        folder.mkdir(exist_ok=True)
        target = self.box / 'old'
        target.write_text('keep')
        os.utime(target, (1, 1))
        link = folder / 'part-999999'
        link.symlink_to(target)
        with closing(self.db()) as db:
            self.assertIsNone(base.backup(db, self.project))
        self.assertTrue(target.exists())
        self.assertTrue(link.is_symlink())

    def test_helper_done(self):
        b = self.chat('acme-1').join()
        self.a.run('task', 'add', 'test', '--risk', '低')
        self.a.run('task', 'claim', 1)
        top = self.box / 'tmp' / '1'
        top.mkdir(parents=True, exist_ok=True)
        (top / 'x').write_text('x')
        self.a.run('send', '--to', b.name, '--task', 1, 'help')
        b.run('inbox')
        b.run('done', self.one("select id from messages where body='help'")[0])
        self.a.run('deliver', 1)
        self.a.run('task', 'close', 1, 'ok')
        self.assertFalse(top.exists())
