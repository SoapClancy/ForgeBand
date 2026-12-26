import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device, mail


class Review10(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_hidden_change(self):
        self.dep('hidden')

    def test_untouched(self):
        self.dep('clean')

    def test_pushed_and_packed(self):
        self.dep('push')

    def dep(self, mode):
        self.a.run('task', 'add', 'test', '--risk', '低')
        top = Path(self.project) / '.forgeband/tmp/1/build'
        top.mkdir(parents=True)
        (top / 'workspace-state.json').write_text('{}')
        mirror = top / 'repositories/dep-1a2b'
        dep = top / 'checkouts/dep'
        self.git('clone', '-q', '--mirror', self.project, str(mirror))
        self.git('clone', '-q', '--shared', str(mirror), str(dep))
        if mode == 'hidden':
            self.git('update-index', '--assume-unchanged', 'code.txt', cwd=dep)
            (dep / 'code.txt').write_text('only here')
        if mode == 'push':
            self.git('checkout', '-qb', 'fix', cwd=dep)
            (dep / 'code.txt').write_text('only here')
            self.git('commit', '-qam', 'mine', cwd=dep)
            self.git('push', '-q', 'origin', 'fix', cwd=dep)
            self.git('gc', '-q', cwd=dep)
        self.a.run('task', 'drop', 1, '取消')
        if mode == 'clean':
            self.assertFalse(dep.exists())
        else:
            self.assertTrue(dep.exists() or (mode == 'push' and mirror.exists()))

    def test_upgrade_alias(self):
        self.chat('claude-2').join()
        with closing(self.db()) as db, closing(base.machine()) as shared:
            a, b = db.execute('select * from agents order by id').fetchall()
            shared.execute('CREATE TABLE uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT,'
                           ' agent TEXT, root TEXT, why TEXT, until REAL)')
            shared.execute('INSERT INTO uses VALUES (?,?,?,?,?,?,?)', (
                '真机:MY PHONE', '真机:My Phone', a['session'], a['name'],
                self.project, 'first', self.t + 3600))
            with self.assertRaises(base.Stop):
                device.claim(db, b, ['真机:My Phone'], 'second', 60)

    def test_inbox_unblocks(self):
        b = self.chat('acme-1').join()
        self.a.run('task', 'add', 'test', '--risk', '低')
        self.a.run('task', 'claim', 1)
        b.run('send', '--to', self.a.name, '--task', 1, 'check')
        self.a.run('deliver', 1, code=2)
        self.a.run('inbox')
        self.a.run('deliver', 1)

    def test_late_completion(self):
        b = self.chat('acme-1', ACME_SANDBOX='1').join()
        self.a.env['ACME_SANDBOX'] = '1'
        b.run('inbox')
        with closing(self.db()) as db:
            def start(text):
                self.a.run('send', '--to', b.name, text)
                agent = db.execute('select * from agents where name=?', (b.name,)).fetchone()
                self.assertTrue(mail._claim(db, agent, 1))
                return agent['id']
            i = start('first')
            b.run('inbox')
            self.later(1)
            start('second')
            mail._woken(db, i, None)
            self.assertIsNotNone(self.one('select wake_claim from agents where id=?', i)[0])

    def test_quoted_app(self):
        self.chat('claude-2').join()
        with closing(self.db()) as db:
            a, b = db.execute('select * from agents order by id').fetchall()
            device.claim(db, a, ['应用:Foo'], 'first', 60)
            with self.assertRaises(base.Stop):
                device.claim(db, b, ['应用:“/Applications/Foo.app”'], 'second', 60)
