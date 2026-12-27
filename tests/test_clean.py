"""Closing a task deletes its temporary folder, and never anything that exists only there."""
import contextlib
import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from util import START, Case


class Closing(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.git('config', 'status.showUntrackedFiles', 'no')      # some have it set like this
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.top = self.folder('project/.forgeband/tmp/1')

    def put(self, *path, text='x'):
        path = os.path.join(self.top, *path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def tree(self, name, *how):
        path = os.path.join(self.top, name)
        self.git('worktree', 'add', '-q', *(how or ('-b', name)), path)
        return path

    def close(self, *more, cwd=None, code=0):
        self.a.run('deliver', 1)
        return self.a.run(*more, 'task', 'close', 1, '画好了', cwd=cwd, code=code)

    def trash(self, *path):
        return os.path.join(self.project, '.forgeband', 'trash', *path)

    def left(self):
        return sorted(os.listdir(self.top)) if os.path.isdir(self.top) else None

    def test_everything_that_is_kept_elsewhere_goes(self):
        code = self.tree('code')
        with open(os.path.join(code, 'new'), 'w') as f:
            f.write('x')
        with open(os.path.join(code, '.gitignore'), 'w') as f:
            f.write('build\n')
        self.git('add', '-A', cwd=code)
        self.git('commit', '-q', '-m', 'on its branch', cwd=code)
        self.put('code', 'build', 'big.o')
        self.put('export', 'src', 'a.py')
        os.symlink(self.project, os.path.join(self.top, 'link'))
        os.symlink('/nowhere', os.path.join(self.top, 'broken'))
        os.mkdir(os.path.join(self.top, 'empty'))
        out = self.close('-C', self.project, cwd=code)
        self.assertIsNone(self.left(), out)
        self.assertIn('先 cd %s' % self.project, out)
        self.assertEqual(self.git('log', '-1', '--format=%s', 'code'), 'on its branch')
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)
        self.assertEqual(self.git('rev-parse', 'main'), self.first)      # not through the link

    def test_what_was_never_in_git_waits_for_a_week(self):
        """Somebody closes the task and only then thinks of the list."""
        self.tree('code')
        self.put('清单.md', text='还差三处')
        self.put('logs', 'run.txt')
        os.mkdir(os.path.join(self.top, 'empty'))
        with open(self.put('build'), 'wb') as f:
            f.truncate(201 * 1024 ** 2)      # too much to keep, and takes no room here
        out = self.close()
        self.assertIsNone(self.left())
        self.assertIn('7 天后删：logs、清单.md。', out)
        self.assertIn('- %s：太大，直接删了' % os.path.join(self.top, 'build'), out)
        self.assertEqual(sorted(os.listdir(self.trash('1'))), ['logs', '清单.md'])
        for n, there in ((2, True), (3, False)):
            self.later(4 * 86400)
            self.a.run('task', 'add', '下一件', '--risk', '低')
            self.a.run('task', 'claim', n)
            self.a.run('task', 'drop', n, '不用了')
            self.assertEqual(os.path.exists(self.trash('1', '清单.md')), there)
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_a_trash_that_leads_elsewhere_is_left_alone(self):
        there = self.folder('elsewhere')
        os.symlink(there, self.trash())
        self.put('清单.md')
        self.assertIn('有链接', self.close())
        self.assertEqual((self.left(), os.listdir(there)), (['清单.md'], []))

    def test_what_exists_only_there_stays(self):
        changed, new, lost = self.tree('changed'), self.tree('new'), self.tree('lost', '--detach')
        for path, name in ((changed, 'one'), (new, 'two')):
            with open(os.path.join(path, name), 'w') as f:
                f.write('x')
        self.git('add', '-A', cwd=changed)
        self.git('commit', '-q', '--allow-empty', '-m', 'on no branch', cwd=lost)
        clone = self.folder('project/.forgeband/tmp/1/deep/down')
        self.git('init', '-q', cwd=clone)
        self.git('init', '-q', '--bare', os.path.join(self.top, 'bare'))
        locked = self.tree('locked')
        self.git('worktree', 'lock', locked)
        self.put('old', 'log')
        out = self.close()
        self.assertEqual(self.left(), ['bare', 'changed', 'deep', 'locked', 'lost', 'new'])
        for name, why in (('changed', '有没提交的改动'), ('new', '有没提交的改动'),
                          ('lost', '有不在任何分支上的提交'), ('deep', 'deep/down 是一个单独的'),
                          ('bare', '是一个单独的'), ('locked', 'Git 不肯删')):
            self.assertRegex(out, '%s：.*%s' % (os.path.join(self.top, name), why))
        self.assertEqual(self.git('status', '--porcelain', cwd=changed), 'A  one')
        self.assertIn('任务 1 关闭了', out)

    def test_the_folder_itself_is_the_checkout(self):
        os.rmdir(self.top)
        self.git('worktree', 'add', '-q', '-b', 'x', self.top)
        self.put('new')
        self.assertIn('有没提交的改动', self.close())
        self.assertIn('new', self.left())
        self.a.run('task', 'add', '再来', '--risk', '低')
        self.a.run('task', 'claim', 2)
        self.assertIn('都不用的：1。', self.a.run('task', 'drop', 2, '不做'))

    def test_a_worktree_with_a_submodule(self):
        lib = self.folder('lib')
        self.git('init', '-q', cwd=lib)
        self.git('commit', '-q', '--allow-empty', '-m', 'x', cwd=lib)
        self.git('-c', 'protocol.file.allow=always', 'submodule', '--quiet', 'add', lib, 'sub')
        self.git('commit', '-q', '-m', 'sub')
        code = self.tree('code')
        self.git('-c', 'protocol.file.allow=always', 'submodule', '--quiet', 'update', '--init',
                 cwd=code)
        self.git('commit', '-q', '--allow-empty', '-m', 'only here', cwd=code + '/sub')
        self.close()
        self.assertEqual(self.left(), ['code'])
        self.assertEqual(self.git('log', '-1', '--format=%s', cwd=code + '/sub'), 'only here')

    def test_another_task_still_works_in_there(self):
        self.put('shared', 'x')
        self.a.run('task', 'add', '写字')
        self.a.run('task', 'claim', 2, '--dir', os.path.join(self.top, 'shared'))
        self.assertIn('别的任务在用', self.close())
        self.assertEqual(self.left(), ['shared'])

    def test_another_task_works_in_the_folder_itself(self):
        self.a.run('task', 'add', '写字')
        self.a.run('task', 'claim', 2, cwd=self.top)
        self.put('notes')
        self.assertIn('别的任务在用', self.close())
        self.assertEqual(self.left(), ['notes'])
        self.a.run('task', 'add', '又一个')
        self.assertNotIn('都不用的', self.a.run('task', 'drop', 3, '不做'))      # task 2 does

    def test_the_folder_itself_is_a_bare_repository(self):
        self.git('clone', '-q', '--bare', self.project, self.top)
        self.assertIn('1 是一个单独的 Git 仓库', self.close())
        self.assertIn('HEAD', self.left())

    def test_changes_that_git_is_quiet_about_stay(self):
        for name, how in (('s', '--skip-worktree'), ('u', '--assume-unchanged')):
            code = self.tree(name)
            self.git('update-index', how, 'code.txt', cwd=code)
            self.put(name, 'code.txt', text='only here')
        code = self.tree('r')
        self.put('r', 'new', text='a')
        self.git('add', '-A', cwd=code)
        self.git('commit', '-q', '-m', 'two', cwd=code)
        self.put('r', 'new', text='only in the autostash')
        subprocess.run(['git', '-C', code, 'rebase', '-q', '--autostash', '-x', 'false', 'main'],
                       env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(self.git('status', '--porcelain', cwd=code), '')
        self.close()
        self.assertEqual(self.left(), ['r', 's', 'u'])

    def test_whatever_git_is_in_the_middle_of_stays(self):
        """Each looks clean to `git status`, and `git worktree remove` deletes it without a word."""
        self.git('switch', '-q', '-c', 'side')
        for text in 'ab':
            self.git('commit', '-q', '-am', text, cwd=self.edit(self.project, text))
        self.git('format-patch', '-q', '-1', '-o', self.tmp)
        patch, = (os.path.join(self.tmp, n) for n in os.listdir(self.tmp) if n.endswith('.patch'))
        self.git('switch', '-q', 'main')
        self.git('commit', '-q', '-am', 'c', cwd=self.edit(self.project, 'c'))
        for name, how in (
                ('merge', ['merge', 'side']), ('pick', ['cherry-pick', 'side']),
                ('picks', ['cherry-pick', 'side~1', 'side']), ('revert', ['revert', 'HEAD~1']),
                ('am', ['am', patch]), ('rebase', ['rebase', '--apply', 'side']),
                ('bisect', ['bisect', 'start', 'HEAD'])):
            code = self.tree(name)
            if name == 'revert':
                self.git('commit', '-q', '-am', 'd', cwd=self.edit(code, 'd'))
            subprocess.run(['git', '-C', code] + how, env=self.env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            self.git('checkout', '-q', 'HEAD', '--', '.', cwd=code)
            self.assertEqual(self.git('status', '--porcelain', cwd=code), '')
        out = self.close()
        self.assertEqual(self.left(), sorted(
            ['merge', 'pick', 'picks', 'revert', 'am', 'rebase', 'bisect']), out)

    def edit(self, folder, text):
        with open(os.path.join(folder, 'code.txt'), 'w') as f:
            f.write(text)
        return folder

    def review(self):
        """Reviewer b has read the request for task 2 and writes its own tests."""
        b, c = self.chat('acme-1').join(), self.chat('chatgpt-1').join()
        self.a.run('task', 'add', '写字')
        self.a.run('task', 'claim', 2)
        self.a.run('deliver', 2, '--commit', self.first, '--to', b.name)
        b.run('inbox')
        self.top = self.folder('project/.forgeband/tmp/2')
        self.put('mine', 'attack.py')
        return b, c

    def test_a_finished_checkout_goes_however_it_is_set_up(self):
        """A sparse one, one with what a build fetched."""
        self.put('..', '..', '..', 'only', 'x.txt')
        self.put('..', '..', '..', '.gitignore', text='.forgeband\n.build\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'more')
        self.git('sparse-checkout', 'set', '--no-cone', '/code.txt', cwd=self.tree('sparse'))
        built = self.tree('built')
        for base in (os.path.join(built, '.build'), os.path.join(self.top, 'SourcePackages')):
            self.fetch(base)
        self.put('cmake', 'CMakeCache.txt')
        self.git('clone', '-q', 'file://' + self.project,
                 os.path.join(self.top, 'cmake', '_deps', 'dep-src'))
        out = self.close()
        self.assertIsNone(self.left(), out)

    def fetch(self, base):
        """As SwiftPM and Xcode do it: a mirror, and a clone of that at one version."""
        self.put(base, 'workspace-state.json')
        mirror, dep = (os.path.join(base, *n) for n in (('repositories', 'dep-1a2b'),
                                                       ('checkouts', 'dep')))
        self.git('clone', '-q', '--mirror', self.project, mirror)
        self.git('clone', '-q', '--shared', mirror, dep)
        self.git('checkout', '-q', '--detach', 'HEAD', cwd=dep)
        return dep

    def test_what_a_build_fetched_stays_once_somebody_worked_in_it(self):
        def change(dep):
            with open(os.path.join(dep, 'code.txt'), 'a') as f:
                f.write('to find a bug')

        def commit(dep, *branch):
            change(dep)
            self.git('checkout', '-q', *(branch or ('--detach',)), cwd=dep)
            self.git('commit', '-q', '-am', 'mine', cwd=dep)

        for name, how in (
                ('changed', change), ('committed', commit),
                ('branch', lambda dep: commit(dep, '-b', 'mine')),
                ('stash', lambda dep: (change(dep), self.git('stash', '-q', cwd=dep))),
                ('tagged', lambda dep: (commit(dep), self.git('tag', '9.9', cwd=dep))),
                ('pushed', lambda dep: (commit(dep, '-b', 'fix'), self.git(
                    'push', '-q', 'origin', 'fix', cwd=dep))),      # only to the mirror beside it
                ('packed', lambda dep: (commit(dep), self.git('tag', '9', cwd=dep), self.git(
                    'gc', '-q', cwd=dep))),
                ('left', lambda dep: (commit(dep), self.git(      # only the reflog knows it now
                    'checkout', '-q', 'origin/HEAD', cwd=dep), self.git('gc', '-q', cwd=dep))),
                ('hidden', lambda dep: (self.put(dep, 'code.txt'), self.git(
                    'update-index', '--skip-worktree', 'code.txt', cwd=dep))),
                ('halfway', lambda dep: self.put(dep, '.git', 'rebase-merge', 'message')),
                ('new', lambda dep: self.put(dep, 'new.txt')),
                ('stranger', lambda dep: self.git('init', '-q', self.put(
                    dep, '..', '..', 'manual', 'only.txt')[:-9])),
                ('strange', lambda dep: self.git('init', '-q', self.put(
                    dep, '..', 'mine', 'only.txt')[:-9]))):
            how(self.fetch(os.path.join(self.top, name)))
        with open(os.path.join(self.tmp, 'config'), 'w') as f:
            f.write('[status]\n\tshowUntrackedFiles = no\n')      # some have it set like this
        self.env['GIT_CONFIG_GLOBAL'] = os.path.join(self.tmp, 'config')
        out = self.close()
        self.assertEqual(self.left(), sorted([
            'changed', 'committed', 'branch', 'stash', 'tagged', 'pushed', 'packed', 'hidden',
            'halfway', 'left', 'new', 'stranger', 'strange']), out)

    def test_the_submodules_of_what_a_build_fetched(self):
        """Nobody works in most of them: then they go, like the rest."""
        def commit(sub, *branch):
            self.put(sub, 'code.txt')
            self.git('checkout', '-q', *(branch or ('--detach',)), cwd=sub)
            self.git('commit', '-q', '-am', 'mine', cwd=sub)
            self.git('checkout', '-q', '--detach', 'origin/HEAD', cwd=sub)

        self.env['GIT_CONFIG_GLOBAL'] = os.path.join(self.tmp, 'config')
        self.git('config', '--global', 'protocol.file.allow', 'always')
        for name in ('inner', 'outer'):      # one in the other, as deep as they come
            self.git('clone', '-q', self.project, os.path.join(self.tmp, name))
        for name, sub in (('outer', 'inner'), ('project', 'outer')):
            where = os.path.join(self.tmp, name)
            self.git('submodule', '--quiet', 'add', 'file://' + os.path.join(self.tmp, sub),
                     'libs/' + sub, cwd=where)
            self.git('commit', '-q', '-m', 'with ' + sub, cwd=where)
        for name, how in (
                ('untouched', lambda sub: None),
                ('branch', lambda sub: commit(sub, '-b', 'mine')),
                ('left', commit),
                ('stash', lambda sub: (self.put(sub, 'code.txt'), self.git('stash', '-q', cwd=sub))),
                ('hidden', lambda sub: (self.put(sub, 'code.txt'), self.git(
                    'update-index', '--assume-unchanged', 'code.txt', cwd=sub)))):
            dep = self.fetch(os.path.join(self.top, name))
            self.git('submodule', '--quiet', 'update', '--init', '--recursive', cwd=dep)
            how(os.path.join(dep, 'libs', 'outer', 'libs', 'inner'))
        out = self.close()
        self.assertEqual(self.left(), ['branch', 'hidden', 'left', 'stash'], out)

    def test_somebody_worked_in_a_folder_that_status_is_silent_about(self):
        self.git('-c', 'protocol.file.allow=always', 'submodule', '--quiet', 'add', self.project, 'lib')
        self.git('commit', '-q', '-m', 'with lib')
        code = os.path.join(self.top, 'code')
        self.git('worktree', 'add', '-q', '--detach', code)
        self.put(code, 'lib', 'code.txt')      # the submodule was not fetched there
        self.git('worktree', 'add', '-q', '--detach', os.path.join(self.top, 'empty'))
        dep = self.fetch(os.path.join(self.top, 'build'))
        self.put(dep, '.git', 'info', 'exclude', text='.build\nPackages\n')
        self.git('clone', '-q', self.project, os.path.join(dep, 'Packages', 'untouched'))
        inner = self.fetch(os.path.join(dep, '.build'))
        self.put(inner, 'code.txt')
        mirror = os.path.join(self.fetch(os.path.join(self.top, 'other')), '../../repositories/dep-1a2b')
        self.git('worktree', 'add', '-q', '-b', 'fix', os.path.join(self.top, 'a-fix'), cwd=mirror)
        self.git('commit', '-q', '--allow-empty', '-m', 'mine', cwd=os.path.join(self.top, 'a-fix'))
        out = self.close()
        self.assertEqual(self.left(), ['build', 'code', 'other'], out)

    def test_a_build_right_in_the_folder_of_the_task(self):
        dep = self.fetch(self.top)
        self.put(dep, 'code.txt')
        self.close()
        self.assertEqual(self.left(), ['checkouts', 'repositories', 'workspace-state.json'])
        self.git('log', '-1', cwd=dep)      # it borrows what it needs from the mirror beside it
        self.a.run('task', 'add', '又一件')
        self.fetch(self.top[:-1] + '2')
        self.a.run('task', 'drop', 2, '不做')
        self.assertFalse(os.path.exists(self.top[:-1] + '2'))

    def test_a_newer_version_and_the_cache_are_fetched_too(self):
        dep = self.fetch(os.path.join(self.top, 'build'))
        mirror = os.path.join(self.top, 'build', 'repositories', 'dep-1a2b')
        two = self.commit('two')
        self.git('fetch', '-q', cwd=mirror)
        self.git('checkout', '-q', '--detach', two, cwd=dep)      # its own refs do not know it
        self.put('cache', 'manifests', 'manifest.db')
        self.git('clone', '-q', '--mirror', self.project,
                 os.path.join(self.top, 'cache', 'repositories', 'dep-1a2b'))
        out = self.close()
        self.assertIsNone(self.left(), out)

    def test_a_disk_mounted_in_there_is_not_emptied(self):
        from forgeband import clean
        self.addCleanup(os.chdir, os.getcwd())
        disk = os.path.dirname(self.put('mnt', 'precious'))
        dep = self.fetch(os.path.join(self.top, 'build'))
        self.put(dep, '.git', 'info', 'exclude', text='mnt')
        inner = os.path.dirname(self.put(dep, 'mnt', 'precious'))
        with patch.object(clean.os.path, 'ismount', lambda d: d in (disk, inner)), \
                contextlib.closing(self.db()) as db:
            db.execute("UPDATE tasks SET state = 'closed'")
            out = clean.files(db, self.project, 1, self.top)
        self.assertIn('先推出', '\n'.join(out))
        self.assertEqual(self.left(), ['build', 'mnt'])

    def test_what_was_delivered_stays_also_when_the_checkout_moved_on(self):
        code = self.tree('code', '--detach')
        kept = self.tree('kept', '--detach')
        for path in (code, kept):
            with open(os.path.join(path, 'code.txt'), 'w') as f:
                f.write(path)
            self.git('commit', '-q', '-am', 'on no branch', cwd=path)
        sha = self.git('rev-parse', 'HEAD', cwd=code)
        self.git('update-ref', 'refs/worktree/mine', 'HEAD', cwd=kept)
        for path in (code, kept):
            self.git('checkout', '-q', '--detach', 'main', cwd=path)
        self.a.run('deliver', 1, '--commit', sha)
        self.assertIn('不在任何分支上', self.a.run('task', 'close', 1, '好了'))
        self.assertEqual(self.left(), ['code', 'kept'])

    def test_the_project_was_moved_while_another_task_worked_in_there(self):
        b = self.chat('claude-2').join()
        b.run('task', 'add', '写字', '--risk', '低')
        b.run('task', 'claim', 2, cwd=os.path.dirname(self.put('shared', 'work.txt')))
        os.rename(self.project, self.project + '-new')
        self.project += '-new'
        self.top = os.path.join(self.project, '.forgeband', 'tmp', '1')
        self.assertIn('别的任务在用', self.close())
        self.assertEqual(self.left(), ['shared'])

    def test_somebody_was_not_done_reviewing(self):
        _, c = self.review()
        c.run('review', 2, '--commit', self.first, '--ok')
        self.assertIn('还没审完', self.a.run('task', 'close', 2, '好了'))
        self.assertEqual(self.left(), ['mine'])

    def test_a_task_is_dropped_during_the_review(self):
        self.review()
        self.a.run('task', 'drop', 2, '不做')
        self.assertEqual(self.left(), ['mine'])

    def test_a_review_of_an_older_version_does_not_count(self):
        b, _ = self.review()
        two = self.commit('two')
        self.a.run('deliver', 2, '--commit', two, '--to', b.name)
        b.run('inbox')
        b.run('review', 2, '--commit', two, '--ok')
        self.a.run('task', 'close', 2, '好了')
        self.assertIsNone(self.left())

    def test_the_reviewer_of_an_older_version_still_works(self):
        """It went quiet in the middle, somebody else approved the next version."""
        b, c = self.review()
        self.later(3700)
        c.run('inbox')
        two = self.commit('two')
        self.a.run('deliver', 2, '--commit', two)
        c.run('review', 2, '--commit', two, '--ok')
        self.assertIn('有人还没审完', self.a.run('task', 'close', 2, '好了'))
        self.assertEqual(self.left(), ['mine'])

    def test_a_helper_still_works(self):
        b = self.chat('acme-1').join()
        self.put('icons', 'a.svg')
        self.a.run('send', '--to', b.name, '--task', 1, '帮忙画图标')
        b.run('inbox')
        self.close()
        self.assertEqual(self.left(), ['icons'])

    def test_letters_to_the_owner_do_not_count(self):
        b = self.chat('acme-1').join()
        self.put('icons', 'a.svg')
        b.run('send', '--to', self.a.name, '--task', 1, '问一句')
        self.a.run('inbox')
        self.close()
        self.assertIsNone(self.left())

    def test_the_folder_i_stand_in_is_gone(self):
        self.a.run('deliver', 1)
        code = self.tree('code')
        run = 'cd %s && rm -rf %s && %s' % (code, code, ' '.join(map(shlex.quote, self.a.argv(
            '-C', self.project, 'task', 'close', 1, '好了'))))
        self.assertEqual(subprocess.run(run, shell=True, env=self.a.environ(),
                                        stdout=subprocess.PIPE).returncode, 2)
        self.assertEqual(self.one('SELECT state FROM tasks')[0], 'delivered')      # nothing half done

    def test_git_is_told_to_look_somewhere_else(self):
        """As inside a hook: the state of another repository must not decide here."""
        self.tree('code')
        self.put('code', 'new')
        self.a.env.update(GIT_DIR=os.path.join(self.project, '.git'), GIT_WORK_TREE=self.project)
        self.close()
        self.assertEqual(self.left(), ['code'])

    def test_a_link_in_place_of_the_folder_is_not_followed(self):
        os.rmdir(self.top)
        other = self.folder('precious')
        with open(os.path.join(other, 'x'), 'w'):
            pass
        os.symlink(other, self.top)
        self.assertIn('通到别处', self.close())
        self.assertEqual(os.listdir(other), ['x'])

    def test_a_link_further_up_is_not_followed_either(self):
        box = os.path.join(self.project, '.forgeband')
        self.put('x')
        for name in ('tmp', '.'):      # first tmp, then the whole box lies somewhere else
            path = os.path.normpath(os.path.join(box, name))
            away = os.path.join(self.tmp, 'away-' + os.path.basename(path).strip('.'))
            os.rename(path, away)
            os.symlink(away, path)
            self.a.run('task', 'add', '又一个')
            n = self.one('SELECT max(id) FROM tasks')[0]
            os.makedirs(os.path.join(box, 'tmp', str(n)))
            self.assertIn('通到别处', self.a.run('task', 'drop', n, '不做'))
            self.assertTrue(os.path.isdir(os.path.join(box, 'tmp', str(n))))
        self.close()
        self.assertEqual(self.left(), ['x'])

    def locked(self, path, mode=0o555):
        os.chmod(path, mode)
        self.addCleanup(lambda: os.path.isdir(path) and os.chmod(path, 0o755))

    def test_a_worktree_git_may_not_forget_stays_whole(self):
        """Git deletes the files first and its own entry last: half of that blocks the branch."""
        code = self.tree('code')
        self.put('export', 'a.py')
        self.locked(os.path.join(self.project, '.git', 'worktrees'))
        self.assertIn('写不了 .git', self.close())
        self.assertEqual(self.left(), ['code'])
        self.assertEqual(self.git('status', '--porcelain', cwd=code), '')
        self.assertIn('code.txt', os.listdir(code))

    def test_what_git_leaves_behind_is_named_for_what_it_is(self):
        code = self.tree('code')
        with open(os.path.join(self.project, '.git', 'info', 'exclude'), 'a') as f:
            f.write('cache\n')
        self.put('code', 'cache', 'mod', 'f')
        os.chmod(os.path.join(code, 'cache', 'mod'), 0o555)
        out, rest = self.close(), self.trash('1', 'code', 'cache', 'mod')
        self.addCleanup(os.chmod, rest, 0o755)
        self.assertNotIn('Git 不肯删', out)
        self.assertEqual((self.left(), os.listdir(rest)), (None, ['f']))
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)

    def test_the_folder_itself_may_not_go(self):
        self.put('a.py')
        self.locked(os.path.dirname(self.top))
        self.assertNotIn('出错了', self.close())
        self.assertEqual(self.left(), [])

    def test_what_cannot_be_deleted_is_said(self):
        self.put('cache', 'x')
        os.chmod(os.path.join(self.top, 'cache'), 0o555)
        self.addCleanup(os.chmod, os.path.join(self.top, 'cache'), 0o755)
        self.put('log')
        self.assertIn('没删成', self.close())
        self.assertEqual(self.left(), ['cache'])

    def test_a_project_that_has_grown_too_big(self):
        tools = self.folder('tools')
        with open(os.path.join(tools, 'du'), 'w') as f:
            f.write('#!/bin/sh\nprintf "9000000\\t%s/build\\n12000000\\t%s\\n"\n' % (
                self.project, self.project))
        os.chmod(os.path.join(tools, 'du'), 0o755)
        self.a.env['PATH'] = tools + ':' + os.environ['PATH']
        self.assertIn('有 11 GB 了，告诉用户。最大的：build 8.6 GB', self.close())

    def test_a_long_chat_is_no_reason_to_ask_the_user_for_a_new_one(self):
        """The apps shorten a long chat by themselves. The user was asked again and again."""
        with open(os.path.join(self.folder('.claude/projects/p'), 'claude-1.jsonl'), 'w') as f:
            f.write(json.dumps({'type': 'assistant', 'message': {
                'model': 'm', 'usage': {'input_tokens': 900000}}}) + '\n')
        out = self.close()
        self.assertNotIn('问用户', out)
        self.assertNotIn('--takeover', out)


class Words(Case):
    def test_after_a_month_only_the_summary_stays(self):
        a, b = self.chat('claude-1').join(), self.chat('acme-1').join()
        for n in (1, 2, 3):
            a.run('task', 'add', '画图 %d' % n, '--risk', '低', '--body', '详细 %d' % n)
        a.run('item', 'add', '待办', '还没做', '--task', 2, '--body', '细节')
        a.run('item', 'add', '决定', '用蓝色', '--user', '--body', '因为好看')
        a.run('item', 'add', '待办', '旧的', '--body', '旧细节')
        a.run('item', 'close', 3, '做了')
        for n in (1, 2):
            a.run('task', 'claim', n)
            a.run('task', 'note', n, '做到一半 %d' % n)
            a.run('deliver', n, '--note', '说明 %d' % n)
            a.run('send', '--to', b.name, '看看 %d' % n, '--task', n)
        b.run('inbox')
        letters = [r[0] for r in self.db().execute(
            "SELECT id FROM messages WHERE body LIKE '看看%'")]
        b.run('done', *letters)
        for n in (1, 2):
            a.run('task', 'close', n, '小结 %d' % n)
        self.later(29 * 86400)
        a.run('task', 'claim', 3)
        a.run('deliver', 3)
        a.run('task', 'close', 3, '小结 3')
        self.assertIn('详细 1', a.run('task', 'show', 1))
        self.later(2 * 86400)
        a.run('task', 'add', '新的', '--risk', '低')
        a.run('task', 'drop', 4, '不做')
        out = a.run('task', 'show', 1)
        self.assertIn('小结 1', out)
        for gone in ('详细', '做到一半', '说明'):
            self.assertNotIn(gone, out)
        self.assertIn('详细 2', a.run('task', 'show', 2))      # something in it is not done yet
        self.assertIn('做到一半 2', a.run('task', 'show', 2))
        self.assertIn('详细 3', a.run('task', 'show', 3))      # not old yet
        self.assertIn('细节', a.run('item', 'show', 1))
        self.assertIn('因为好看', a.run('item', 'show', 2))
        self.assertNotIn('旧细节', a.run('item', 'show', 3))
        self.assertEqual([self.one('SELECT body FROM messages WHERE id = ?', n)[0]
                          for n in letters], [None, '看看 2'])

    def test_what_the_user_ruled_and_what_was_just_written_stays(self):
        a, b = self.chat('claude-1').join(), self.chat('acme-1').join()
        a.run('task', 'add', '登录', '--risk', '高')
        a.run('task', 'claim', 1)
        a.run('deliver', 1, '--commit', self.first)
        b.run('inbox')
        b.run('review', 1, '--commit', self.first, '--change', '--angle', '安全',
              '--issue', '挡住：密码存明文')
        a.run('item', 'dispute', 1, '这是测试账号')
        b.run('item', 'close', 1, '用户定了：测试账号可以', '--user')
        for n in (2, 3):
            a.run('task', 'add', '小事', '--risk', '低')
            a.run('task', 'claim', n)
            a.run('deliver', n)
            if n == 3:
                a.run('task', 'note', 2, '刚写的')
            a.run('task', 'close', n, '好了')
            if n == 2:
                self.later(31 * 86400)
                a.run('inbox')
        self.assertIn('用户定了：测试账号可以', a.run('item', 'show', 1))
        self.assertIn('刚写的', a.run('task', 'show', 2))

    def test_what_something_open_came_from_stays(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        a.run('item', 'add', '待办', '旧说法')
        b.run('item', 'dispute', 1, '不该做，因为会丢数据')
        a.run('item', 'replace', 1, '新说法')
        a.run('leave', '草稿在 docs/x，下一步问用户')
        self.later(31 * 86400)
        b.run('inbox')
        b.run('task', 'add', '小事', '--risk', '低')
        b.run('task', 'drop', 1, '不做')
        self.assertIn('会丢数据', b.run('item', 'show', 1))
        self.assertIn('草稿在 docs/x', self.chat('claude-3').run('join', '--takeover', a.name))


if __name__ == '__main__':
    unittest.main()
