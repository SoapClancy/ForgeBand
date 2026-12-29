"""Several projects at once on one computer: they share the chats, the accounts and one dashboard."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

from test_mail import Mail
from test_panel import Panel
from util import REPO, Case, ends, stop, until
from forgeband import panel


class Several(Case):
    def repo(self, *path):
        folder = self.folder(os.path.join(*path))
        self.git('init', '-q', '-b', 'main', cwd=folder)
        self.git('commit', '-q', '--allow-empty', '-m', 'x', cwd=folder)
        return folder

    def sql(self, root, text, *args):
        from forgeband import base
        db = base.raw(os.path.join(root, '.forgeband', 'band.db'))
        with contextlib.closing(db):
            return [tuple(r) for r in db.execute(text, args)]

    def listed(self):
        from forgeband import base
        with contextlib.closing(base.raw(os.path.join(self.tmp, 'local', 'machine.db'))) as db:
            return [r[0] for r in db.execute('SELECT root FROM projects ORDER BY added')]


class Places(Several):
    def inner(self, name='inner'):
        path = os.path.join(self.project, name)
        os.makedirs(path)
        self.git('init', '-q', cwd=path)
        return path

    def test_a_repository_inside_another_project_does_not_slip_into_its_team(self):
        self.chat('claude-1').join()
        inner, b = self.inner(), self.chat('claude-2')
        out = b.run('join', cwd=inner, code=2)
        self.assertIn('band join --here', out)
        self.assertIn('band -C %s join' % self.project, out)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)
        b.run('join', '--here', cwd=inner)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)
        self.assertIn('项目 inner', b.run('state', cwd=inner))
        b.run('join', cwd=inner)      # reading the rules again is no question any more

    def test_a_team_of_several_repositories(self):
        a = self.chat('claude-1').join()
        inner, b = self.inner('server'), self.chat('claude-2')
        b.run('-C', self.project, 'join')
        for chat in (a, b):
            chat.run('join', cwd=inner)      # they belong here, wherever they stand
            self.assertIn('项目 project', chat.run('state', cwd=inner))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 2)

    def test_a_chat_that_may_only_write_its_own_project(self):
        """The usual sandbox: what is shared by the whole computer can be read there, not written."""
        self.chat('claude-1').join()
        local, other = os.path.join(self.tmp, 'local'), self.repo('other')
        for path, mode in ((os.path.join(local, 'machine.db'), 0o444), (local, 0o555)):
            os.chmod(path, mode)
            self.addCleanup(os.chmod, path, 0o755)
        x = self.chat('acme-1')
        self.assertIn('面板还不知道这个项目', x.run('join', cwd=other))
        for n, args in enumerate((['inbox'], ['state'], ['task', 'add', '画图'], ['task', 'next'])):
            self.later(60)      # the app leaves a new reading at every turn
            with open(os.path.join(self.files, 'quota'), 'w') as f:
                json.dump({'at': self.t, 'windows': [
                    {'minutes': 300, 'used': 30 + n, 'resets': self.t + 9000}]}, f)
            x.run(*args, cwd=other)

    def test_called_from_another_project_the_work_is_still_here(self):
        a, other = self.chat('claude-1').join(), self.repo('other')
        a.run('join', cwd=other)
        a.run('-C', self.project, 'task', 'add', '画图', cwd=other)
        a.run('-C', self.project, 'task', 'claim', 1, cwd=other)
        a.run('-C', self.project, 'deliver', 1, '--commit', 'HEAD', cwd=other)
        self.assertEqual(self.one('SELECT version FROM candidates')[0], self.first)

    def test_a_copied_folder_is_not_a_second_team(self):
        a = self.chat('claude-1').join()
        copy, moved = self.project + ' copy', self.folder('new') + '/place'
        shutil.copytree(self.project, copy)
        self.assertIn('是从 %s 复制来的' % self.project, a.run('state', cwd=copy, code=2))
        shutil.rmtree(copy)
        os.rename(self.project, moved)      # that is still the same project
        a.run('state', cwd=moved)
        self.assertIn(moved, self.listed())
        os.rename(moved, self.project)
        a.run('state')

    def test_one_folder_however_it_is_written(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2')
        link = os.path.join(self.tmp, 'link')
        os.symlink(self.project, link)
        b.run('-C', link, 'join')
        if os.path.exists(self.project.upper()):      # most disks here do not tell them apart
            a.run('-C', os.path.join(self.tmp, 'PROJECT'), 'join')
        self.assertEqual(self.listed(), [self.project])

    def test_a_worktree_made_from_a_submodule(self):
        lib, tree = self.repo('lib'), os.path.join(self.tmp, 'tree')
        self.git('-c', 'protocol.file.allow=always', 'submodule', '--quiet', 'add', lib, 'sub')
        self.git('worktree', 'add', '-q', tree, cwd=os.path.join(self.project, 'sub'))
        self.chat('claude-1').run('join', cwd=tree)
        self.assertEqual(self.listed(), [self.project])

    def test_it_says_which_project_to_listen_to(self):
        a, other = self.chat('claude-1').join(), self.repo('other')
        a.run('join', cwd=other)
        self.assertIn('-C %s watch' % self.project, a.run('-C', self.project, 'state', cwd=other))

    def test_a_sandboxed_team_that_moved_says_that_nobody_knows_it(self):
        self.chat('claude-1').join()
        new = self.project + '-2'
        os.rename(self.project, new)
        local = os.path.join(self.tmp, 'local')
        for path, mode in ((os.path.join(local, 'machine.db'), 0o444), (local, 0o555)):
            os.chmod(path, mode)
            self.addCleanup(os.chmod, path, 0o755)
        self.assertIn('面板还不知道这个项目', self.chat('acme-1').run('join', cwd=new))


class Account(Mail, Several):
    """x lives in the first project, y in another one. Both use the same account."""

    def setUp(self):
        super().setUp()
        self.other = self.repo('other')
        self.y, self.b = self.chat('acme-2'), self.chat('claude-2')
        for chat in (self.y, self.b):
            chat.run('join', cwd=self.other)
            chat.run('inbox', cwd=self.other)
        self.before = len(self.woken())

    def new(self):
        return [w.split(' ')[0] for w in self.woken()[self.before:]]

    def ticks(self):
        self.a.run('state')
        self.b.run('state', cwd=self.other)

    def busy(self, chat, root):
        chat.run('task', 'add', '画图', cwd=root)
        chat.run('task', 'next', cwd=root)

    def test_one_chat_in_two_projects(self):
        """Its app says that it works. Where it has nothing in hand the page says where it has."""
        self.x.run('join', cwd=self.other)
        self.busy(self.x, self.other)
        with mock.patch.dict(os.environ, self.env):
            away = {(p['path'], a['name']): a['away'] for p in panel.data()['projects']
                    for a in p['agents']}
        other = next(n for (root, n), _ in away.items() if root == self.other and n not in (
            self.y.name, self.b.name))
        self.assertEqual(away.pop((self.project, self.x.name)), ['other'])
        self.assertEqual(away.pop((self.other, other)), [])
        self.assertEqual([x for x in away.values() if x], [])      # nobody else is meant

    def test_one_that_works_proves_it_for_every_project(self):
        self.quota((300, 95, self.t + 3600))
        for chat, root in ((self.a, self.project), (self.b, self.other)):
            chat.run('send', '--to', 'all', '来', cwd=root)
        self.later(3901)
        self.ticks()
        self.assertEqual(self.new(), ['acme-1'])
        self.later(60)
        self.ticks()
        self.assertEqual(self.new(), ['acme-1'])
        self.x.run('inbox')
        self.ticks()
        self.assertEqual(self.new(), ['acme-1', 'acme-2'])

    def test_one_that_cannot_be_woken_does_not_hold_up_the_rest(self):
        self.tell('refuse-acme-1')
        self.quota((300, 95, self.t + 3600))
        for chat, root in ((self.a, self.project), (self.b, self.other)):
            chat.run('send', '--to', 'all', '来', cwd=root)
        self.later(3901)
        self.ticks()
        self.assertEqual(self.new(), ['acme-2'])

    def test_cut_off_and_nobody_looked_until_the_account_was_back(self):
        """Another project left a fresh reading in the meantime: only its own record still tells."""
        self.busy(self.y, self.other)
        self.quota((300, 100, self.t + 3600))
        self.tell('cut-acme-2')
        self.later(9 * 3600)
        self.quota((300, 3, self.t + 18000))
        self.ticks()
        self.assertEqual(self.new(), ['acme-2'])
        self.assertIn('额度到过停下线', self.y.run('inbox', cwd=self.other))

    def test_an_old_story_wakes_nobody(self):
        self.busy(self.y, self.other)
        self.tell('cut-acme-2')
        self.later(30 * 86400)
        self.ticks()
        self.assertEqual(self.new(), [])

    def test_a_listener_also_wakes_for_a_project_without_one(self):
        y = self.chat('acme-2', ACME_SANDBOX='1')
        self.busy(y, self.other)
        y.run('usage', '5h:95:%d' % (self.t + 3600), '--stop', '画到一半', cwd=self.other)
        self.assertIn('收工了', y.run('end', cwd=self.other))      # its own letter waits
        self.a.watch()
        for step in [100] * 12 + [3000]:      # not in one jump: that would look like sleep
            self.later(step)
            until(lambda: self.sql(self.other, 'SELECT max(beat) FROM listeners')[0][0] == self.t)
        until(lambda: self.new() == ['acme-2'])

    def test_a_wake_up_that_hangs_elsewhere_makes_no_listener_deaf(self):
        y, b = [self.chat(n, ACME_SANDBOX='1') for n in ('acme-2', 'claude-2')]
        y.run('inbox', cwd=self.other)
        b.run('send', '--to', 'all', '来', cwd=self.other)
        self.tell('hang-acme-2')      # for 8 seconds
        listener = self.a.watch()
        time.sleep(0.5)
        self.x.env['ACME_SANDBOX'] = '1'
        self.x.run('send', '--to', self.a.name, '急事')
        self.assertIn('信', ends(listener, 5))
        self.assertEqual(self.new(), [])

    def test_helping_now_and_then_is_no_sleep(self):
        """The helper was away while the project listened for itself: nobody was asleep."""
        self.a.watch()
        beat = lambda: self.sql(self.other, 'SELECT agent, beat FROM listeners')
        until(lambda: beat() == [(0, self.t)])
        p = subprocess.Popen(self.b.argv('watch', '--tick', '0.05'), env=self.b.environ(),
                             cwd=self.other, stdout=subprocess.DEVNULL)
        self.addCleanup(stop, p)
        until(lambda: len(beat()) == 2)
        for _ in range(4):
            self.later(50)
            until(lambda: (2, self.t) in beat())
            time.sleep(0.3)
        stop(p)
        self.later(61)
        until(lambda: (0, self.t) in beat())
        self.assertEqual(self.sql(self.other, "SELECT * FROM meta WHERE key = 'awake'"), [])


class Restarted(Panel):
    def test_one_line_for_each_project_and_not_for_each_chat(self):
        """After the computer was restarted no chat listens any more."""
        b = self.chat('claude-2').join()
        for chat, to in ((self.a, b), (b, self.a)):
            chat.run('send', '--to', to.name, '来')
        self.later(700)
        self.open()
        self.assertEqual(self.project_data()['needs'], [
            '点一下 %s、%s：有信没读，但它们收不到' % (self.a.name, b.name)])


class Many(Panel, Several):
    """The page itself is looked at by hand; here is what it is given and what it does with a click."""

    def setUp(self):
        super().setUp()
        self.open()
        self.key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]

    def another(self, *path):
        folder = self.folder(os.path.join(*path))
        self.git('init', '-q', cwd=folder)
        self.a.run('join', cwd=folder)
        return folder

    def test_same_folder_names_are_told_apart(self):
        for path in (('one', 'app'), ('two', 'app'), ('x', 'two', 'app')):
            self.another(*path)
        projects = json.loads(self.ask()[2])['projects']
        self.assertEqual([p['name'] for p in projects],
                         ['project', 'one/app', self.tmp.split(os.sep)[-1] + '/two/app', 'x/two/app'])

    def test_one_that_became_a_link_is_not_there_twice(self):
        b, new = self.another('b'), os.path.join(self.tmp, 'new')
        json.loads(self.ask()[2])
        os.rename(b, new)
        os.symlink(new, b)
        self.a.run('state', cwd=new)
        self.assertEqual([p['path'] for p in json.loads(self.ask()[2])['projects']],
                         [self.project, new])
        self.assertEqual(len(self.do('send')['done']), 2)

    def test_a_click_for_one_project_stays_there(self):
        other = self.another('other')
        self.ask('/do', 'POST', json.dumps({'do': 'stop', 'to': {'project': other}}).encode(),
                 X_Band=self.key)
        self.assertIn('叫停', self.a.run('task', 'next', cwd=other, code=2))
        self.assertIn('没有能接的任务', self.a.run('task', 'next'))
        paused = {p['name']: p['paused'] for p in json.loads(self.ask()[2])['projects']}
        self.assertEqual(paused, {'project': False, 'other': True})

    def do(self, do, **to):
        """In one project; without one, in each of them after the other, as the user has to."""
        some = [to] if to else [{'project': p['path']} for p in json.loads(
            self.ask()[2])['projects']]
        got = [json.loads(self.ask('/do', 'POST', json.dumps(
            {'do': do, 'to': t, 'body': 'x'}).encode(), X_Band=self.key)[2]) for t in some]
        return got[0] if to else {k: [x for g in got for x in g[k]] for k in ('done', 'bad')}

    def test_no_click_is_for_all_projects(self):
        """They have nothing to do with each other, says the user. Only simulators are shared."""
        both = [{'project': r} for r in (self.project, self.another('b'))]
        for do in ('stop', 'continue', 'send'):
            for to in ({}, [], both, {'agents': [1]}, {'known': [1]}):
                self.assertIn('error', json.loads(self.ask('/do', 'POST', json.dumps(
                    {'do': do, 'to': to, 'body': 'x'}).encode(), X_Band=self.key)[2]), (do, to))
        d = json.loads(self.ask()[2])
        self.assertEqual([a['paused'] for p in d['projects'] for a in p['agents']], [False] * 2)
        self.assertEqual(self.a.run('inbox').count('来自用户'), 0)

    def hold(self, code, path):
        p = subprocess.Popen([sys.executable, '-c', code + "; print('ok', flush=True); "
                              "__import__('time').sleep(60)", path], stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        self.addCleanup(stop, p)
        p.stdout.readline()

    def test_a_locked_project_does_not_hold_up_the_others(self):
        roots = [self.another(name) for name in ('b', 'c')]
        self.hold('import fcntl, os, sys; f = os.open(sys.argv[1], os.O_RDONLY);'
                  ' fcntl.flock(f, fcntl.LOCK_EX)', os.path.join(roots[0], '.forgeband'))
        began = time.monotonic()
        found = {p['name']: p.get('broken') for p in json.loads(self.ask()[2])['projects']}
        self.assertIn('占着', found['b'])
        self.assertEqual([found['project'], found['c']], [None, None])
        out = self.do('stop')
        self.assertLess(time.monotonic() - began, 20)      # three waits of 3; as a rule it is 30
        self.assertEqual([out['done'], len(out['bad'])], [['project', 'c'], 1])

    def test_a_project_somebody_is_writing_to(self):
        roots = [self.another(name) for name in ('b', 'c')]
        self.hold('import sqlite3, sys; d = sqlite3.connect(sys.argv[1], isolation_level=None);'
                  " d.execute('BEGIN IMMEDIATE')", os.path.join(roots[0], '.forgeband', 'band.db'))
        out = self.do('stop')
        self.assertEqual(out['done'], ['project', 'c'])
        self.assertEqual(out['bad'], ['b（正被别的程序占着，过一会儿再点一次）'])

    def test_a_letter_goes_again_only_where_it_did_not_arrive(self):
        """The page keeps the text, and of those who were chosen the ones who did not get it."""
        roots = [self.another(name) for name in ('b', 'c')]
        self.hold('import sqlite3, sys; d = sqlite3.connect(sys.argv[1], isolation_level=None);'
                  " d.execute('BEGIN IMMEDIATE')", os.path.join(roots[0], '.forgeband', 'band.db'))
        to = [{'project': r, 'agents': [1, 99]} for r in roots]      # 99 left meanwhile
        out = [self.do('send', **t) for t in to]
        self.assertEqual([o['done'] for o in out], [[], ['c']])
        self.assertIn('占着', out[0]['bad'][0])

    def test_who_was_stopped_alone_stays_so(self):
        """As the page does it: chosen one by one, and then everybody stops and goes on."""
        old = self.another('old')
        self.do('stop', project=old, agents=[1])
        paused = lambda: {p['name']: (p['paused'], p['together'])
                          for p in json.loads(self.ask()[2])['projects']}
        self.assertEqual(paused(), {'project': (False, False), 'old': (True, False)})
        self.do('stop')
        self.assertEqual(paused(), {'project': (True, True), 'old': (True, True)})
        self.do('continue')
        self.assertEqual(paused(), {'project': (False, False), 'old': (True, False)})
        self.do('continue', project=old, agents=[1])
        self.assertEqual(paused()['old'], (False, False))

    def test_everybody_goes_on_after_some_did(self):
        """Stopped alone, stopped with all, on again, and somebody who came later."""
        self.chat('claude-2').join()
        c = self.chat('claude-3').join()
        project = lambda: json.loads(self.ask()[2])['projects'][0]
        still = lambda: [a['paused'] for a in project()['agents']]
        self.do('stop', project=self.project, agents=[1])
        self.do('stop')
        self.do('continue', project=self.project, agents=[2])
        self.assertEqual(still(), [True, False, True])
        self.assertIn('叫停', c.run('task', 'next', code=2))
        self.chat('claude-4').join()
        self.assertEqual(still(), [True, False, True, True])
        self.do('continue')
        self.assertEqual(still(), [True, False, False, False])
        self.assertFalse(project()['together'])
        self.do('stop')
        for n in (1, 2, 3, 4):
            self.do('continue', project=self.project, agents=[n])
        self.assertFalse(project()['together'])      # nobody is left to go on
        self.chat('claude-5').join()
        self.assertEqual(still(), [False] * 5)

    def test_the_list_of_projects_is_damaged_or_lost(self):
        self.another('b')
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        json.loads(self.ask()[2])
        with open(shared, 'r+b') as f:
            f.write(b'rubbish' * 200)
        d = json.loads(self.ask()[2])
        self.assertEqual([p['name'] for p in d['projects']], ['project', 'b'])
        self.assertIn('把它挪走就行', d['wrong'])
        self.a.run('state')      # nobody at work needs that file
        out = self.do('stop')
        self.assertEqual(out['done'], ['project', 'b'])
        for end in ('', '-wal', '-shm', '-journal'):
            with contextlib.suppress(OSError):
                os.remove(shared + end)
        self.a.run('state')      # any command puts its project back on the list
        self.assertIn(self.project, self.listed())
        self.assertIsNone(json.loads(self.ask()[2])['wrong'])

    def test_one_damaged_page_of_what_is_shared(self):
        """The file still opens, but not everything in it can be read."""
        from forgeband import base
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        with contextlib.closing(base.raw(shared)) as db:
            size = db.execute('PRAGMA page_size').fetchone()[0]
            pages = [r[0] for r in db.execute(
                "SELECT rootpage FROM sqlite_master WHERE name IN ('readings', 'probes')")]
        with open(shared, 'r+b') as f:
            for page in pages:
                f.seek((page - 1) * size)
                f.write(b'\xff' * 100)
        self.a.run('usage', '5h:20:%d' % (self.t + 9000))
        self.assertIn('20%', self.a.run('who'))
        self.assertEqual(self.do('stop')['done'], ['project'])

    def test_a_wake_up_that_hangs_holds_up_nobody_else(self):
        x, y = [self.chat('acme-%d' % n, ACME_SANDBOX='1') for n in (1, 2)]
        other = self.another('b')
        for chat, root in ((x, self.project), (y, other)):
            chat.run('join', cwd=root)
            chat.run('inbox', cwd=root)
            chat.run('end', cwd=root)
        self.tell('hang-acme-1')      # for 8 seconds
        self.do('send')
        until(lambda: any(w.startswith('acme-2') for w in self.woken()), 6)
        self.assertFalse(any(w.startswith('acme-1') for w in self.woken()))

    def test_many_that_hang_take_no_longer_than_one(self):
        b = self.chat('claude-2', ACME_SANDBOX='1')
        for n in range(1, 6):
            x, root = self.chat('acme-%d' % n, ACME_SANDBOX='1'), self.another('p%d' % n)
            for chat in (x, b):
                chat.run('join', cwd=root)
                chat.run('inbox', cwd=root)
                chat.run('end', cwd=root)
            if n < 5:
                self.tell('stuck-acme-%d' % n)      # until this test is over
        self.do('send')
        until(lambda: any(w.startswith('acme-5') for w in self.woken()), 40)
        self.assertEqual(len(self.woken()), 1)

    def test_two_copies_of_one_team_wake_nobody(self):
        """The copy was used while the disk with the original was away. Then it came back."""
        x, b = self.chat('acme-1', ACME_SANDBOX='1'), self.another('b')
        x.run('join', cwd=b)
        x.run('inbox', cwd=b)
        away, copy = b + '-away', os.path.join(self.tmp, 'copy')
        shutil.copytree(b, copy)
        os.rename(b, away)
        x.run('state', cwd=copy)
        os.rename(away, b)
        self.a.run('send', '--to', 'all', '来', cwd=b)
        self.assertIn('同一个团队', json.loads(self.ask()[2])['wrong'])
        before = len(self.woken())
        self.do('send')
        time.sleep(1)
        self.assertEqual(len(self.woken()), before)
        self.assertEqual(sorted(self.do('stop')['done']), ['b', 'copy', 'project'])

    def test_a_project_nobody_touched_for_weeks_takes_one_line(self):
        b, other = self.chat('claude-2'), self.another('b')
        b.run('join', cwd=other)
        for chat in (self.a, b):
            chat.run('task', 'add', '画图', cwd=other)
            chat.run('task', 'next', cwd=other)
        self.later(21 * 86400)
        self.a.run('state')
        needs = {p['name']: p['needs'] for p in json.loads(self.ask()[2])['projects']}
        self.assertEqual(needs['project'], [])
        self.assertEqual(len(needs['b']), 1)
        self.assertIn('21 天', needs['b'][0])
        self.do('stop', project=other)
        self.assertEqual(json.loads(self.ask()[2])['projects'][1]['needs'], [])

    def test_two_copies_of_the_tool(self):
        """After an update the older one may still run: it must not call its own rules new."""
        old = os.path.join(self.tmp, 'old')
        shutil.copytree(self.tool, old)
        path = os.path.join(old, 'forgeband', 'base.py')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        with open(path, 'w', encoding='utf-8') as f:
            f.write(re.sub(r"VERSION = '[\d.]+'", "VERSION = '0.0.9'", text))
        run = lambda *args: subprocess.run(
            [sys.executable, os.path.join(old, 'band')] + list(args), env=self.a.environ(),
            cwd=self.project, stdout=subprocess.PIPE).stdout.decode()
        self.assertNotIn('有新版', run('state'))
        self.assertIn('另一份工具开的：' + self.tool, run('panel'))
        run('join')
        self.assertIn('有新版', self.a.run('state'))


if __name__ == '__main__':
    unittest.main()
