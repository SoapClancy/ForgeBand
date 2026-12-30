"""A project whose code is on a server: only the team is on this computer. The server is a script."""
import os

from util import Case


class Far(Case):
    def setUp(self):
        super().setUp()
        self.env['BAND_SSH'], self.log = os.path.join(self.tmp, 'ssh'), os.path.join(self.tmp, 'log')
        with open(self.env['BAND_SSH'], 'w') as f:
            f.write('#!/bin/sh\necho "$5" >> "%s"\n[ "$5" = down ] && echo "no route" >&2 && exit 255\n'
                    'exec sh -c "$6"\n' % self.log)
        os.chmod(self.env['BAND_SSH'], 0o755)
        self.there = self.folder("on it's server/shop")      # the shell over there reads the path too
        self.git('init', '-q', cwd=self.there)
        self.version = self.record('one')
        self.home = self.folder('empty')

    def record(self, text):
        self.git('commit', '-q', '--allow-empty', '-m', text, cwd=self.there)
        return self.git('rev-parse', 'HEAD', cwd=self.there).strip()

    def far(self, chat, *args, **more):
        return chat.run('-C', 'box:' + self.there, *args, cwd=self.home, **more)

    def test_from_joining_to_closing(self):
        a, b = self.chat('claude-1'), self.chat('claude-2')
        out = self.far(a, 'join')
        self.assertIn('代码在 box:%s，' % self.there, out)
        self.assertIn('box:%s/.forgeband/tmp' % self.there, out)
        self.assertNotIn('不是 Git 项目', out)
        self.assertNotIn(self.env['BAND_LOCAL'], out)      # no long path of ours in what it runs
        self.far(b, 'join')      # and a folder inside it is the same team
        inside = self.folder("on it's server/shop/src")
        self.assertIn('谁在（2）', a.run('-C', 'box:' + inside, 'state', cwd=self.home))
        self.far(a, 'task', 'add', '改登录页')
        self.assertIn('工作目录：box:%s\n' % self.there, self.far(a, 'task', 'claim', 1))
        self.assertIn('没有提交', self.far(a, 'deliver', 1, '--commit', '0' * 40, code=2))
        version = self.record('two')
        self.assertIn('任务 1 已交付：' + version, self.far(a, 'deliver', 1, '--commit', 'HEAD'))
        self.assertIn('可以收尾', self.far(b, 'review', 1, '--commit', version, '--ok'))
        self.assertIn('工具清不到', self.far(a, 'task', 'close', 1, '好了'))
        self.assertEqual(sorted(os.listdir(self.there)), ['.git', 'src'])      # nothing of ours
        self.assertEqual(os.listdir(self.home), [])

    def test_a_worktree_there(self):
        a = self.chat('claude-1')
        self.far(a, 'join')
        tree = self.there + '-tree'
        self.git('worktree', 'add', '-q', tree, cwd=self.there)
        self.assertIn('谁在（1）', a.run('-C', 'box:' + tree, 'state', cwd=self.home))
        self.far(a, 'task', 'add', '活')
        for said in (tree, 'box:' + tree):
            self.assertIn('工作目录：box:%s\n' % tree, self.far(a, 'task', 'claim', 1, '--dir', said))
        self.assertIn('别的服务器', self.far(a, 'task', 'claim', 1, '--dir', 'other:' + tree, code=2))
        with open(os.path.join(tree, 'new'), 'w'):
            pass
        self.assertIn('没提交', self.far(a, 'deliver', 1, '--commit', self.version))

    def test_what_cannot_be(self):
        a = self.chat('claude-1')
        no = lambda *args: a.run('-C', *args, cwd=self.home, code=2)
        self.assertIn('还没有团队', no('box:' + self.there, 'state'))
        self.assertIn('ssh down true', no('down:' + self.there, 'join'))
        self.assertIn('不是 Git 项目', no('box:' + self.tmp + '/none', 'join'))
        self.assertIn('主机:/完整路径', no('box:shop', 'join'))
        self.assertIn('主机:/完整路径', no('-oProxyCommand=x:/shop', 'join'))
        self.far(a, 'join')
        self.assertIn('是同一台服务器', no('me@box:' + self.there, 'join'))
        self.assertIn('谁在（1）', a.run('-C', 'me@box:' + self.there, 'join', '--here', cwd=self.home))

    def test_a_chat_that_was_opened_elsewhere_hears_where(self):
        """Not in the folder that stands for the server: it is hidden, and has a long name."""
        self.far(self.chat('claude-1'), 'join')
        local = self.env['BAND_LOCAL']
        for folder, _, files in os.walk(os.path.join(local, 'far')):
            for path in [folder] + [os.path.join(folder, f) for f in files]:
                os.chmod(path, 0o555 if path == folder else 0o444)
                self.addCleanup(os.chmod, path, 0o755)
        out = self.far(self.chat('claude-2'), 'join', code=2)
        self.assertIn('请用户在 %s 新开一个聊天' % os.path.dirname(local), out)

    def test_known_folders_need_no_server(self):
        a = self.chat('claude-1')
        self.far(a, 'join')
        os.remove(self.log)
        self.far(a, 'state')
        self.far(a, 'inbox')
        self.assertFalse(os.path.exists(self.log))
