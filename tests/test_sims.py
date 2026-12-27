"""What is seen on the simulators, who may take one over, and how much work they are.
All from lists made up here: no simulator is touched or even looked at."""
import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import test_device
from test_device import NAMES, PHONE_2, WATCH_2
from test_panel import Panel
from util import ends, until

from forgeband import base, sims
from forgeband.sims import Program

A, B, W = ('%s0000000-0000-4000-8000-000000000000' % x for x in 'ABC')
T = 1800000000


def device(u, name, on=True):
    return {u: {'udid': u, 'name': name, 'on': on, 'system': 'iOS 27.3'}}


def booted(u, pid, since, folder='/x/CoreSimulator'):
    return {pid: Program(1, since, 'launchd_sim %s/Devices/%s/data/var/run/l.plist' % (folder, u))}


def app(pid, parent, since, name='Foo'):
    return {pid: Program(parent, since, '/x/data/Containers/Bundle/Application/1-2/%s.app/%s' % (
        name, name))}


def test(pid, since, what='test', where='id=' + A, more=''):
    return {pid: Program(1, since, '/X/usr/bin/xcodebuild %s -scheme S -destination platform=iOS'
                                   ' Simulator,%s%s' % (what, where, more))}


class Seen(unittest.TestCase):
    def setUp(self):
        os.environ['BAND_CLOCK'] = os.path.join(tempfile.mkdtemp(), 'clock')
        self.addCleanup(shutil.rmtree, os.path.dirname(os.environ['BAND_CLOCK']))
        self.addCleanup(os.environ.pop, 'BAND_CLOCK')
        with open(os.environ['BAND_CLOCK'], 'w') as f:
            f.write(repr(float(T)))
        self.assertEqual(base.now(), T)
        self.some = {**device(A, 'iPhone 17 - Claude'), **device(B, 'iPhone 17 - Claude - 2'),
                     **device(W, 'Apple Watch Ultra 4 - Claude', False)}

    def judge(self, running, uses=(), found=True, origin=None, pairs=()):
        found = (self.some, list(pairs)) if found is True else found
        seen = {'found': found, 'running': running, 'moved': sims.moved(found, running),
                'from': origin or {}, 'load': ({}, None)}
        got = sims.judge(seen, list(uses))
        return got, {d['name']: d for d in got['devices']}

    def use(self, u, path='/p/one', next='theirs'):
        return dict(thing=u, name='N', agent='claude-x', path=path, why='量内存', next=next)

    def test_what_counts_as_a_test(self):
        for what, used in (('test', {A}), ('test-without-building', {A}), ('build', None),
                           ('build-for-testing', None), ('clean test', {A}),
                           ('-scheme test build', None), ('-showdestinations', None)):
            self.assertEqual(sims.tests(self.some, test(9, T, what)).get(9), used, what)
        both = test(9, T, more=' -destination platform=x,id=%s' % B.lower())
        self.assertEqual(sims.tests(self.some, both), {9: {A, B}})
        for last in ('test', 'clean test', 'test X=1 Y=2', 'test-without-building', '-quiet test'):
            for name, used in (('iPhone 17 - Claude', {A}), ('iPhone 17 - Claude - 2', {B})):
                last_ = {9: Program(1, T, 'xcodebuild -destination platform=x,name=%s %s' % (name, last))}
                self.assertEqual(sims.tests(self.some, last_), {9: used}, last)
        for name, used in (('iPhone 17 - Claude', {A}), ('iPhone 17 - Claude - 2', {B}),
                           ('iPhone 17', set()), ('Apple Watch Ultra 4 - Claude', set())):
            self.assertEqual(sims.tests(self.some, test(9, T, where='name=' + name)), {9: used})
        self.some.update(device(W, 'iPhone 17 - Claude'))      # two of one name: nobody knows which
        self.assertEqual(sims.tests(self.some, test(9, T, where='name=iPhone 17 - Claude,OS=27')),
                         {9: set()})
        shell = {9: Program(1, T, '/bin/zsh -c xcodebuild test -destination id=' + A)}
        self.assertEqual(sims.tests(self.some, shell), {})

    def test_when_something_last_moved(self):
        found, folder = (self.some, []), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        up = booted(A, 5, T - 9000, folder)
        self.assertEqual(sims.moved(found, up), {A: T - 9000})
        started = {**up, **app(6, 5, T - 700), 7: Program(5, T - 5, '/X/Applications/Clock.app/Clock')}
        self.assertEqual(sims.moved(found, started), {A: T - 700})      # not what the system starts
        apps = os.path.join(folder, 'Devices', A, 'data/Containers/Bundle/Application')
        os.makedirs(apps)
        os.utime(apps, (T - 300, T - 300))
        self.assertEqual(sims.moved(found, started), {A: T - 300})
        os.utime(apps, (T + 999, T + 999))      # a clock that was wrong
        self.assertEqual(sims.moved(found, started), {A: T})
        os.utime(apps, (T - 9999, T - 9999))
        self.assertEqual(sims.moved(found, {**up, **test(8, T - 50)}), {A: T})
        self.assertEqual(sims.moved(None, up), {A: T - 9000})      # the list is not answered
        self.assertEqual(sims.moved((self.some, [{A, W}]), booted(W, 5, T - 60)),
                         {A: T - 60, W: T - 60})
        self.assertEqual(sims.moved(found, {}), {})

    def test_what_is_said_of_it(self):
        up, name = booted(A, 5, T - 9000), 'iPhone 17 - Claude'
        self.some[B]['on'] = False
        for running, uses, mood, state in (
                ({**up, **test(9, T - 600)}, (), 'busy', '在用'),
                (up, [self.use(A)], 'busy', '在用'),
                ({**up, **app(6, 5, T - 60)}, (), 'idle', '可能在用，'),
                ({**up, **app(6, 5, T - 7100)}, (), 'idle', '可能在用，'),
                (up, (), 'wait', '2 小时没动静了'),
                (up, [self.use(A, next='free')], 'wait', '2 小时没动静了'),
                ({}, (), 'lost', '不知道有没有人在用'),
                ({}, [self.use(A)], 'lost', '不知道有没有人在用')):
            got, by = self.judge(running, uses)
            self.assertEqual(by[name]['mood'], mood, state)
            self.assertIn(state, by[name]['state'])
            self.assertEqual(got['needs'], ['1 台模拟器两小时没动静，是不是忘了关'] * (mood == 'wait'))
            self.assertEqual('没登记' in by[name]['words'], not uses)
            self.assertEqual([x for _, x in got['off']], ['Apple Watch Ultra 4 - Claude', 'iPhone 17 - Claude - 2'])

    def test_who_uses_it(self):
        up = {**booted(A, 5, T - 9000), **test(9, T - 600)}
        said = lambda *a, **k: self.judge(up, *a, **k)[1]['iPhone 17 - Claude']
        self.assertEqual(said()['words'], ['有人在跑测试，10 分钟了', '没登记'])
        self.assertEqual(said(origin={9: ('/p/two', 'claude')})['words'],
                         ['two 在跑测试，10 分钟了，claude 开的', '没登记'])
        self.assertEqual(said(origin={9: (None, 'chatgpt')})['words'],      # the name says nothing
                         ['有人在跑测试，10 分钟了，chatgpt 开的', '没登记'])
        self.assertEqual(said([self.use(A)])['words'],
                         ['claude-x（one）登记着：量内存', '有人在跑测试，10 分钟了'])
        for how, text in sims.NEXT.items():
            self.assertIn(text, said([self.use(A, next=how)])['words'][0])

    def test_two_projects_on_one(self):
        up = {**booted(A, 5, T - 9000), **test(9, T - 600), **test(10, T - 60)}
        for uses, origin, crash in (
                ((), {9: ('/p/one', None), 10: ('/p/two', None)}, ['one', 'two']),
                ((), {9: ('/p/one', None), 10: ('/p/one', None)}, []),
                ((), {9: ('/p/one', None), 10: (None, None)}, []),      # who, nobody can tell
                ([self.use(A)], {9: ('/p/two', None)}, ['one', 'two']),
                ([self.use(A, next='free')], {9: ('/p/two', None)}, []),
                ([self.use(A)], {9: ('/p/one/app', None)}, []),      # its team sits above it
                ([self.use(A, '/p/one/app')], {9: ('/p/one', None)}, []),
                ([self.use(A)], {9: ('/p/one-more', None)}, ['one', 'one-more'])):
            got, by = self.judge(up, uses, origin=origin)
            self.assertEqual(by['iPhone 17 - Claude']['crash'], crash, origin)
            self.assertEqual(len(got['needs']), bool(crash))

    def test_a_pair_is_one(self):
        self.some[W]['on'] = True
        up = {**booted(A, 5, T - 9000), **booted(W, 6, T - 9000), **test(9, T - 600, where='id=' + W)}
        got, by = self.judge(up, pairs=[{A, W}])
        self.assertEqual(sorted(by), [
            'iPhone 17 - Claude - 2', 'iPhone 17 ＋ Apple Watch Ultra 4 - Claude'])
        self.assertEqual(by['iPhone 17 ＋ Apple Watch Ultra 4 - Claude']['state'], '在用')
        self.some[A]['on'] = False      # the watch alone
        got, by = self.judge(up, pairs=[{A, W}])
        self.assertEqual(by['Apple Watch Ultra 4 - Claude']['state'], '在用')

    def test_nobody_answers(self):
        got, by = self.judge(booted(A, 5, T - 9000), [self.use(A)], found=None)
        self.assertEqual((by['N']['state'], by['N']['words']),
                         ('不知道有没有人在用', ['claude-x（one）登记着：量内存']))
        self.assertEqual((got['needs'], got['off'], len(got['devices'])), ([], [], 1))

    def test_a_list_that_makes_no_sense(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        os.environ['BAND_XCRUN'] = path = os.path.join(folder, 'xcrun')
        self.addCleanup(os.environ.pop, 'BAND_XCRUN')
        one = {'udid': A, 'name': 'x', 'state': 'Booted'}
        for said, good in (('', 0), ('{', 0), ('[]', 0), ('{"devices": {"x": [{}]}}', 0),
                           ('{"devices": {"x": [3]}}', 0), ('{"devices": 3}', 0),
                           (json.dumps({'devices': {'a.b.iOS-27-3': [one]}}), 0),      # half of it
                           (json.dumps({'devices': {'a.b.iOS-27-3': [one]}, 'pairs': {}}), 1),
                           (json.dumps({'devices': {'a.b.iOS-27-3': [dict(
                               one, deviceTypeIdentifier='t')]}, 'pairs': {}, 'devicetypes': [
                                   {'identifier': 't', 'name': 'iPhone 17'}]}), 2)):
            with open(path, 'w') as f:
                f.write("#!/bin/sh\nprintf '%%s' '%s'\n" % said)
            os.chmod(path, 0o755)
            self.assertEqual(sims.listed(), good and ({A: {
                'udid': A, 'name': 'x', 'on': True, 'system': 'iOS 27.3',
                'kind': 'iPhone 17' if good == 2 else ''}}, []) or None, said)

    def test_whose_project_it_is(self):
        folder = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        main, tree = os.path.join(folder, 'main'), os.path.join(folder, 'tree')
        os.makedirs(os.path.join(main, '.git'))
        os.makedirs(os.path.join(tree, 'App/App.xcodeproj'))
        with open(os.path.join(tree, '.git'), 'w') as f:
            f.write('gitdir: %s/.git/worktrees/tree\n' % main)
        self.assertEqual(sims.project(os.path.join(tree, 'App/App.xcodeproj')), main)
        self.assertEqual(sims.project(main), main)
        self.assertIsNone(sims.project(folder))
        self.assertIsNone(sims.project(''))
        p = subprocess.Popen([sys.executable, '-c', 'input()'], cwd=tree, stdin=subprocess.PIPE)
        self.addCleanup(p.communicate)
        if not sims.programs():
            self.skipTest('这里不许看有哪些程序在跑')
        running = {p.pid: Program(0, T, 'xcodebuild test -project App/App.xcodeproj -scheme x')}
        self.assertEqual(sims.origin(p.pid, running, ['nobody at all']), (main, None))
        running = {p.pid: Program(0, T, 'xcodebuild test -project /elsewhere/App.xcodeproj')}
        self.assertEqual(sims.origin(p.pid, running, ['python']), (None, 'python'))

    def test_how_much_work_it_is(self):
        if sys.platform != 'darwin' or not sims.programs():
            self.skipTest('这里不许看有哪些程序在跑')
        p = subprocess.Popen([sys.executable, '-c', 'x = bytearray(80 << 20)\nwhile True: pass'])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        running = {**booted(A, os.getpid(), T), p.pid: Program(os.getpid(), T, 'x')}
        sims.before.clear()
        until(lambda: sims.used(p.pid)[1] > 80 << 20)
        each, whole = sims.load(running)
        self.assertGreater(each[A][1], 80 << 20)
        self.assertGreater(each[A][0] * os.cpu_count(), 10)      # percent of one processor
        self.assertLessEqual(each[A][0] * os.cpu_count(), 130)
        self.assertTrue(0 < whole['cpu'] <= 100 and 0 < whole['memory'] < 100, whole)
        self.assertGreater(whole['bytes'], 1 << 30)


class Kept(test_device.Shared):
    """x and y are chats in two projects. What moves on the simulators is what a test writes down."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.tool, 'forgeband', 'sims.py'), 'a') as f:
            f.write('\n\ndef programs():\n    with open(%r) as f:\n        return {int(k): Program(*v) '
                    'for k, v in json.load(f).items()}\n' % os.path.join(self.tmp, 'programs'))
        with open(os.path.join(self.tool, 'forgeband', 'device.py'), 'a') as f:
            f.write("\n\ndef working():\n    return '\\n'.join(p.args for p in sims.programs().values()"
                    " if not any(x in p.args for x in IDLE))\n")
        self.x, self.y = self.chat('acme-1').join(), self.chat('acme-2')
        self.y.name = re.search('你是 ([^，]+)，', self.y.run('join', cwd=self.other))[1]
        self.up = self.t
        self.runs()
        self.sims(PHONE_2, WATCH_2)
        self.x.run('device', 'claim', PHONE_2, WATCH_2, '--for', '跑界面测试', '--user-ok')

    def sims(self, *on):
        super().sims(*on)
        path = os.path.join(self.tmp, 'sims')
        with open(path) as f:
            d = json.load(f)
        d['pairs'] = {'x': {'phone': {'udid': PHONE_2}, 'watch': {'udid': WATCH_2}}}
        with open(path, 'w') as f:
            json.dump(d, f)

    def runs(self, *more):
        some = {1: Program(0, 0, 'launchd'), **booted(PHONE_2, 5, self.up), **booted(
            WATCH_2, 6, self.up)}
        for m in more:
            some.update(m)
        with open(os.path.join(self.tmp, 'programs'), 'w') as f:
            json.dump(some, f)

    def beat(self):
        subprocess.run([sys.executable, '-c', 'from forgeband import device; device.beat()'],
                       cwd=self.tool, env=self.env, check=True)

    def taken(self):
        return json.loads(subprocess.run([
            sys.executable, '-c', 'from forgeband import device; import json;'
            'print(json.dumps(device.look()["taken"]))'], cwd=self.tool, env=self.env, check=True,
            stdout=subprocess.PIPE).stdout)

    def until(self, thing=PHONE_2):
        with contextlib.closing(sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))) as db:
            return (db.execute('SELECT until FROM uses WHERE thing = ?', (thing,)).fetchone() or [0])[0]

    def asks(self, code=0, *more):
        return self.y.run('device', 'claim', PHONE_2, '--for', '装新版', *more, code=code,
                          cwd=self.other)

    def test_a_test_that_runs_keeps_it(self):
        """Its AI is long done with its turn."""
        self.x.run('end')
        self.runs(test(9, self.t, where='id=' + PHONE_2))
        for _ in range(8):
            self.later(600)
            self.beat()
        self.assertEqual(self.until(), self.t + 1200)
        self.assertEqual(self.until(WATCH_2), self.t + 1200)      # the other end of the pair too
        self.assertIn('在用', self.asks(2))
        self.runs()      # it is over
        self.later(1790)
        self.beat()
        self.assertIn('在用', self.asks(2))
        self.later(20)
        self.assertIn('领到了', self.asks())
        self.assertIn('占着 %s，还有 20 分钟' % NAMES[PHONE_2], self.y.run('state', cwd=self.other))

    def test_only_what_moves_there_keeps_it(self):
        """Its AI went on with something else: it is asked, once, and keeps it as long as it works."""
        self.later(1790)
        self.active(self.x)
        self.app(self.x, True)
        self.beat()
        self.assertIn('在用', self.asks(2))
        self.later(20)
        self.active(self.x)
        for _ in range(2):
            self.assertIn('还在干活：已经写信问它', self.asks(2))
        out = self.x.run('inbox')
        self.assertEqual(out.count('等着用 iPhone'), 1)
        self.later(5)
        self.x.run('end')
        self.app(self.x, False)
        self.assertIn('领到了', self.asks())

    def test_who_took_what(self):
        self.x.run('end')
        self.later(1900)
        self.assertIn('领到了', self.asks())
        self.assertIn('已经归 %s（other）用了' % self.y.name, self.x.run('inbox'))
        out = self.x.run('state')
        self.assertIn('占着 ' + NAMES[WATCH_2], out)      # nobody asked for that one
        self.assertNotIn('占着 ' + NAMES[PHONE_2], out)
        said, = self.taken()
        self.assertRegex(said['text'], '%s（other）接手了 .*原来是 %s（project）登记的，到点 11 分钟没续' % (
            self.y.name, self.x.name))
        self.later(90000)
        self.assertEqual(self.taken(), [])

    def test_it_began_again_just_now(self):
        """No listener was there to see it. Whoever asks looks for itself."""
        self.x.run('end')
        self.later(1900)
        for more in (test(9, self.t, where='id=' + PHONE_2), app(9, 5, self.t - 60),
                     app(9, 6, self.t - 1700)):      # the last one on the watch
            self.runs(more)
            self.assertIn('还有', self.asks(2))
        self.runs(app(9, 5, self.t))
        self.later(1900)
        self.assertIn('领到了', self.asks())

    def opened(self, *which):
        """Off since long ago. Now somebody opens it by hand: no AI, or one without this tool."""
        self.runs(*(booted(u, n, self.t) for u, n in which))

    def test_somebody_else_opened_it_after_its_time(self):
        self.x.run('end')
        self.later(1900)
        self.opened((PHONE_2, 5), (WATCH_2, 6))
        self.beat()
        self.later(1900)      # nothing moved since: still nobody's to take
        out = self.asks(2)
        self.assertIn('没人登记', out)
        self.assertIn('换一台关着的', out)
        self.assertNotIn('占着', self.x.run('state'))
        self.assertIn('不再归你，别用也别关', self.x.run('inbox'))
        self.assertEqual(self.taken(), [])

    def test_nobody_saw_that_it_was_opened(self):
        """No listener ran. Whoever asks for it finds out."""
        self.x.run('end')
        self.later(1900)
        self.opened((PHONE_2, 5), (WATCH_2, 6))
        self.later(1900)
        self.assertIn('没人登记', self.asks(2))

    def test_opened_late_by_its_own_ai(self):
        self.later(1900)
        self.active(self.x)
        self.app(self.x, True)
        self.opened((PHONE_2, 5), (WATCH_2, 6))
        self.beat()
        self.assertEqual(self.until(), self.t + 1200)
        self.assertIn('领到了', self.x.run('device', 'claim', PHONE_2, '--for', '接着测'))

    def test_opened_by_the_user_before_its_next_turn(self):
        self.x.run('end')
        self.later(1900)
        self.opened((PHONE_2, 5), (WATCH_2, 6))
        self.later(60)
        self.app(self.x, True)
        self.assertIn('没人登记', self.x.run('device', 'claim', PHONE_2, '--for', '接着测', code=2))

    def test_only_the_watch_was_opened_late(self):
        self.x.run('end')
        self.later(1900)
        self.opened((WATCH_2, 6))
        self.beat()
        self.assertGreater(self.until(), self.t)      # the phone is up since its own time
        self.assertEqual(self.until(WATCH_2), 0)

    def test_programs_nobody_may_look_at(self):
        self.x.run('end')
        self.later(1900)
        with open(os.path.join(self.tmp, 'programs'), 'w') as f:
            f.write('{}')
        self.assertIn('没领到', self.asks(2))

    def test_what_it_said_itself_is_not_cut_short(self):
        self.x.run('device', 'claim', PHONE_2, '--for', 'x', '--minutes', 120)
        self.runs(test(9, self.t, where='id=' + PHONE_2))
        self.beat()
        self.assertEqual(self.until(), self.t + 7200)
        self.later(7000)
        self.runs()
        self.assertIn('在用', self.asks(2))

    def test_it_is_gone_or_left(self):
        self.later(1900)
        shutil.rmtree(self.project)
        self.assertIn('领到了', self.asks())

    def test_a_project_that_cannot_be_read(self):
        self.x.run('end')
        self.later(1900)
        with open(os.path.join(self.project, '.forgeband', 'band.db'), 'wb') as f:
            f.write(b'rubbish' * 900)
        self.assertIn('没领到', self.asks(2))

    def test_it_came_back_first(self):
        self.x.run('end')
        self.later(1900)
        self.x.run('device', 'claim', PHONE_2, WATCH_2, '--for', '接着测')
        self.assertIn('在用', self.asks(2))

    def test_two_ask_at_once(self):
        self.x.run('end')
        self.later(1900)
        z = self.chat('acme-3')
        z.run('join', cwd=self.other)
        some = [subprocess.Popen(c.argv('device', 'claim', PHONE_2, '--for', 'x'), cwd=self.other,
                                 env=c.environ(), stdout=subprocess.PIPE) for c in (self.y, z)]
        self.assertEqual(sorted('领到了' in ends(p, 30) for p in some), [False, True])

    def test_time_asleep_does_not_count(self):
        self.x.run('end')
        with open(os.path.join(self.tool, 'forgeband', 'base.py'), 'a') as f:
            f.write('\n\ndef woke():\n    return %r\n' % (self.t + 9000))
        self.later(9000 + 1790)
        self.assertIn('在用', self.asks(2))
        self.later(20)
        self.assertIn('领到了', self.asks())

    def test_a_listener_does_it_for_all_projects(self):
        self.x.run('device', 'release', '--leave-on')
        self.asks(0, '--user-ok')
        self.later(900)
        self.runs(test(9, self.t, where='id=' + PHONE_2))
        self.a.run('inbox')
        self.a.watch()
        until(lambda: self.until() == self.t + 1200)

    def test_whoever_ends_its_turn_is_reminded(self):
        out = self.x.run('end')
        self.assertIn('还占着', out)
        self.assertIn('先关掉', out)
        self.assertNotIn('还占着', self.y.run('end', cwd=self.other))

    def test_agents_and_people_read_the_same(self):
        self.runs(test(9, self.t, where='id=' + PHONE_2))
        out = self.y.run('device', 'list', cwd=self.other)
        self.assertIn('｜在用｜%s（project）登记着：跑界面测试｜有人在跑测试' % self.x.name, out)


class Alone(test_device.Shared):
    """A chat that shares the simulators and nothing else."""

    def setUp(self):
        super().setUp()
        self.sims(PHONE_2)      # somebody has it open; the watch is off
        self.b = self.chat('acme-3')
        self.out = self.b.run('join', '--role', '只用模拟器')
        self.b.name = re.search('你是 ([^，]+)，', self.out)[1]

    def test_it_hears_only_of_simulators(self):
        for word in ('关着的谁都能领', NAMES[PHONE_2] + '｜', '关着的模拟器，', NAMES[WATCH_2]):
            self.assertIn(word, self.out)
        for word in ('做任务', 'watch', '你还没有角色', '没有任务', 'band deliver'):
            self.assertNotIn(word, self.out + self.b.run('state').split('\n')[-2])
        self.assertLess(len(self.out.replace(self.tmp, '')), 1010)      # wherever the tool is
        self.assertNotIn('做任务', self.b.run('rules'))
        self.assertIn('做任务', self.b.run('role', '开发'))      # now it takes part in everything

    def test_it_claims_like_everybody(self):
        self.assertIn('没人登记', self.b.run('device', 'claim', PHONE_2, '--for', '看一眼', code=2))
        self.assertIn('领到了', self.b.run('device', 'claim', WATCH_2, '--for', '看一眼'))
        self.assertIn('%s 在用' % self.b.name, self.chat('acme-4').join().run(
            'device', 'claim', WATCH_2, '--for', '也要', code=2))
        self.assertIn('还占着 ' + NAMES[WATCH_2], self.b.run('end'))
        self.assertIn('放掉了', self.b.run('device', 'release'))

    def test_the_others_leave_it_alone(self):
        c = self.chat('acme-4').join('--role', '审查')
        said = self.a.run('send', '--to', 'all', '大家好')
        self.assertIn(c.name, said)
        self.assertNotIn(self.b.name, said)
        self.a.run('task', 'add', '改一处', '--risk', '高')
        self.a.run('task', 'claim', 1)
        said = self.a.run('deliver', 1, '--commit', self.first)
        self.assertIn(c.name, said)
        self.assertNotIn(self.b.name, said)
        self.a.run('send', '--to', self.b.name, '--info', '等着用手表')
        self.later(9000)
        self.assertNotIn('点一下 ' + self.b.name, self.a.run('state'))
        self.assertIn('等着用手表', self.b.run('inbox'))


class Page(Panel):
    def test_one_look_for_all_windows(self):
        """And while nobody answers it, everything else on the page goes on."""
        self.env['BAND_XCRUN'] = path = os.path.join(self.tmp, 'xcrun')
        with open(path, 'w') as f:
            f.write('#!/bin/sh\necho x >> "%s/looks"\nexec sleep 3\n' % self.tmp)
        os.chmod(path, 0o755)
        self.open()
        got = []
        some = [threading.Thread(target=lambda: got.append(json.loads(self.ask('/sims')[2])))
                for _ in range(4)]
        for t in some:
            t.start()
        until(lambda: os.path.exists(os.path.join(self.tmp, 'looks')))
        begun = time.monotonic()
        self.assertEqual(self.ask()[0], 200)
        self.assertLess(time.monotonic() - begun, 2.5)
        for t in some:
            t.join()
        with open(os.path.join(self.tmp, 'looks')) as f:
            self.assertEqual(f.read(), 'x\n')
        self.assertEqual([(d['ok'], d['good'], d['devices']) for d in got], [(False, 0, [])] * 4)


for name in [n for n in dir(test_device.Shared) if n.startswith('test_')]:
    setattr(Kept, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
