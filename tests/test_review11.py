import os
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, device, mail


class Review11(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def test_two_old_owners(self):
        self.chat('claude-2').join()
        with closing(self.db()) as db, closing(base.machine()) as shared:
            a, b = db.execute('select * from agents order by id').fetchall()
            shared.execute('CREATE TABLE uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT,'
                           ' agent TEXT, root TEXT, why TEXT, until REAL)')
            for row, key, seconds in [(a, '真机:MYPHONE', 600), (b, '真机:MY PHONE', 3600)]:
                shared.execute('INSERT INTO uses VALUES (?,?,?,?,?,?,?)', (
                    key, key, row['session'], row['name'], self.project, 'old', self.t+seconds))
            try:
                device.claim(db, b, ['真机:My Phone'], 'renew', 60)
            except base.Stop:
                pass
            self.assertEqual(shared.execute('select count(distinct who) from uses').fetchone()[0], 2)

    def test_wake_tokens(self):
        b = self.chat('acme-1', ACME_SANDBOX='1').join()
        self.a.env['ACME_SANDBOX'] = '1'
        b.run('inbox')
        with closing(self.db()) as db:
            def start(text):
                self.a.run('send', '--to', b.name, text)
                agent = db.execute('select * from agents where name=?', (b.name,)).fetchone()
                t = mail._claim(db, agent, 1)
                self.assertTrue(t)
                return agent['id'], t
            i, first = start('first')
            b.run('inbox')
            self.later(1)
            _, second = start('second')
            mail._woken(db, i, None, first)
            self.assertEqual(self.one('select wake_claim from agents where id=?', i)[0], second)
            mail._woken(db, i, None, second)
            self.assertIsNone(self.one('select wake_claim from agents where id=?', i)[0])

    def test_submodule_local_branch(self):
        self.sub('branch')

    def test_submodule_stash(self):
        self.sub('stash')

    def test_submodule_dirty(self):
        self.sub('dirty')

    def sub(self, mode):
        self.a.run('task', 'add', 'test', '--risk', '低')
        src = self.folder('src')
        self.git('clone', '-q', self.project, src)
        self.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q',
                 src, 'lib', cwd=self.project)
        self.git('commit', '-qm', 'add lib')
        top = Path(self.project) / '.forgeband/tmp/1/build'
        top.mkdir(parents=True)
        (top / 'workspace-state.json').write_text('{}')
        mirror = top / 'repositories/dep-1a2b'
        dep = top / 'checkouts/dep'
        self.git('clone', '-q', '--mirror', self.project, str(mirror))
        self.git('clone', '-q', '--shared', str(mirror), str(dep))
        self.git('-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', cwd=dep)
        lib = dep / 'lib'
        (lib / 'code.txt').write_text('only here')
        if mode == 'branch':
            self.git('checkout', '-qb', 'local-fix', cwd=lib)
            self.git('commit', '-qam', 'fix', cwd=lib)
            self.git('checkout', '-q', '--detach', self.first, cwd=lib)
        elif mode == 'stash':
            self.git('stash', 'push', '-q', cwd=lib)
        entry = Path(self.git('rev-parse', '--absolute-git-dir', cwd=lib))
        ref = 'refs/heads/local-fix' if mode == 'branch' else 'refs/stash'
        if mode != 'dirty':
            self.assertEqual(self.git('show', ref + ':code.txt', cwd=lib), 'only here')
        self.a.run('task', 'drop', 1, '取消')
        self.assertTrue(entry.exists(), 'submodule git directory deleted')
        self.assertTrue(lib.exists())
