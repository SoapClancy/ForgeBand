"""Simulators and the like: one use at a time, seen by every project on this computer."""
import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest

from test_panel import Panel
from util import Case, ends, until

# Numbers and names of its own for each test: they run at the same time and see each other's programs.
PHONE, WATCH, THEIRS, PHONE_2, WATCH_2 = (
    '%s%07X-0000-4000-8000-000000000000' % (n, os.getpid()) for n in 'ABCDE')
NAMES = {u: '%s %d - %s' % (n, os.getpid(), who) for u, n, who in (
    (PHONE, 'iPhone 17 Pro Max', 'Claude'), (WATCH, 'Apple Watch Ultra 4', 'Claude'),
    (THEIRS, 'iPhone 17 Pro', 'ChatGPT'), (PHONE_2, 'iPhone 17 Pro', 'Acme'),
    (WATCH_2, 'Apple Watch SE', 'Acme'))}


class Shared(Case):
    """a and b are chats of the same vendor in two projects."""

    def setUp(self):
        super().setUp()
        self.env['BAND_XCRUN'] = os.path.join(self.tmp, 'xcrun')
        with open(self.env['BAND_XCRUN'], 'w') as f:
            f.write('#!/bin/sh\ncat "%s"\n' % os.path.join(self.tmp, 'sims'))
        os.chmod(self.env['BAND_XCRUN'], 0o755)
        with open(os.path.join(self.tool, 'forgeband', 'sims.py'), 'a') as f:      # and those of sims()
            f.write('\n\neveryone = programs\n\n\ndef programs():\n    some = everyone()\n    with open(%r'
                    ') as f:\n        up = json.load(f)\n    return some and dict(some, **{u: Program(1, 1, '
                    '"launchd_sim /x/CoreSimulator/Devices/%%s/data/x" %% u) for u in up})\n' % (
                        os.path.join(self.tmp, 'up')))
        self.sims()
        with open(os.path.join(self.tool, 'forgeband', 'device.py'), 'a') as f:      # not our phone
            f.write("\n\neverything = working\n\n\ndef working():\n    return '\\n'.join("
                    "p for p in everything().split('\\n') if '00008' not in p and 'devicectl' not in p"
                    ")\n")
        self.other = self.folder('other')
        self.git('init', '-q', cwd=self.other)
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2')
        self.b.run('join', cwd=self.other)

    def needs_ps(self):
        try:
            subprocess.run(['ps', '-axo', 'pid='], check=True, stdout=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest('这里不许看有哪些程序在跑')

    def outside(self, chat):
        """Somebody who may write what is shared starts to listen."""
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o644)
        chat.run('inbox')
        return chat.watch()

    def sandboxed(self):
        """From now on nobody may write what is shared. The list of simulators stays empty there."""
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o444)
        os.rename(os.path.join(self.tmp, 'sims'), os.path.join(self.tmp, 'sims-2'))

    def waiting(self):
        return self.one("SELECT count(*) FROM meta WHERE key LIKE 'device-%'")[0]

    def sims(self, *booted):
        with open(os.path.join(self.tmp, 'sims'), 'w') as f:
            json.dump({'devices': {'iOS': [
                {'udid': u, 'name': n, 'state': 'Booted' if u in booted else 'Shutdown'}
                for u, n in NAMES.items()]}, 'pairs': {}}, f)
        with open(os.path.join(self.tmp, 'up'), 'w') as f:
            json.dump(booted, f)

    def claim(self, chat, *things, code=0, more=()):
        return chat.run('device', 'claim', *things, '--for', '跑界面测试', *more, code=code,
                        cwd=self.other if chat is self.b else self.project)

    def test_a_pair_is_taken_together_or_not_at_all(self):
        self.assertIn(PHONE, self.claim(self.a, NAMES[PHONE]))
        out = self.claim(self.b, NAMES[WATCH], PHONE, code=2)
        self.assertIn('%s 在用（project，还有 20 分钟）' % self.a.name, out)
        self.assertNotIn('Watch', self.a.run('device', 'list').split('关着的')[0])
        self.a.run('device', 'release')
        self.claim(self.b, NAMES[WATCH], PHONE)
        out = self.a.run('device', 'list')
        self.assertIn('iPhone', out)
        self.assertIn('Watch', out)

    def test_only_one_of_many_gets_it(self):
        chats = [self.chat('claude-%d' % n) for n in range(10, 22)]
        for n, chat in enumerate(chats):
            chat.run('join', cwd=self.other if n % 2 else self.project)
        started = [subprocess.Popen(
            chat.argv('device', 'claim', PHONE, WATCH, '--for', 'x'), env=chat.environ(),
            cwd=self.other if n % 2 else self.project, stdout=subprocess.PIPE)
            for n, chat in enumerate(chats)]
        said = [ends(p, 30) for p in started]
        self.assertEqual(sum('领到了' in s for s in said), 1, said)
        self.assertEqual(sum('没领到' in s for s in said), 11, said)

    def test_what_is_refused(self):
        self.assertIn('没有叫', self.claim(self.a, 'iPhone 17 Pro Max -Claude', code=2))
        self.assertIn('别家的', self.claim(self.a, NAMES[THEIRS], code=2))
        self.assertIn('最多', self.claim(self.a, PHONE, code=2, more=('--minutes', 9000)))
        self.sims(PHONE)
        self.assertIn('没人登记', self.claim(self.a, PHONE, code=2))
        self.claim(self.a, PHONE, more=('--user-ok',))
        os.remove(os.path.join(self.tmp, 'sims'))
        self.assertIn('问不到', self.claim(self.b, WATCH, code=2))

    def test_time_up_is_not_yet_free(self):
        self.needs_ps()
        self.claim(self.a, PHONE, more=('--minutes', 60))
        self.sims(PHONE)      # and it is still running
        self.later(3600 + 300)
        self.assertIn('过期', self.claim(self.b, PHONE, code=2))
        self.assertIn('再领一次或放掉', self.a.run('state'))
        self.a.run('end')
        self.later(400)
        test = self.wait_for(sys.executable, '-c', 'import time; time.sleep(60)', PHONE)
        until(lambda: '60) ' + PHONE in subprocess.run(
            ['ps', '-axwwo', 'args='], stdout=subprocess.PIPE).stdout.decode('utf-8', 'replace'))
        self.assertIn('过期', self.claim(self.b, PHONE, code=2))
        test.kill()
        test.wait()
        self.claim(self.b, PHONE)
        self.assertNotIn('占着', self.a.run('state'))
        self.assertIn('（other）用了：别再用它', self.a.run('inbox'))

    def test_what_keeps_a_device_and_what_does_not(self):
        self.needs_ps()
        self.claim(self.a, PHONE, more=('--minutes', 60))
        self.sims(PHONE)
        self.later(3600 + 700)
        code = 'import time; time.sleep(60)'
        test = self.wait_for(sys.executable, '-c', code, 'platform=x,name=' + NAMES[PHONE])
        self.assertIn('过期', self.claim(self.b, PHONE, code=2))
        test.kill()
        test.wait()
        for start in ('disclaimer -- xcrun ', ''):      # an app that shows it runs these all day
            self.wait_for(sys.executable, '-c', code,
                          start + 'simctl spawn %s notifyutil -w x' % PHONE)
        self.claim(self.b, PHONE)

    def test_an_app_or_a_real_device_somebody_still_works_with(self):
        self.needs_ps()
        app, phone = 'Foo%d' % os.getpid(), '小明的 iPhone %d' % os.getpid()
        code = 'import time; time.sleep(60)'
        self.claim(self.a, '应用:' + app, '真机:' + phone, '编译')
        self.wait_for(sys.executable, '-c', code, '-C', '/x/%s/watch' % app)      # a folder: no work
        some = [self.wait_for(sys.executable, '-c', code, x) for x in (
            '/x/%s.app/Contents/MacOS/%s' % (app.lower(), app), 'platform=iOS,name=' + phone)]
        self.later(3600 + 300)
        self.assertIn('过期', self.claim(self.b, '应用:' + app, code=2, more=('--user-ok',)))
        self.later(400)
        for name in ('应用:/x/%s.app' % app, '真机:' + phone):
            self.assertIn('用户说可以再加 --user-ok', self.claim(self.b, name, code=2))
        self.claim(self.b, '真机:' + phone, more=('--user-ok',))      # the user looked at it
        for p in some:
            p.kill()
            p.wait()
        self.claim(self.b, '应用:' + app)
        self.assertIn('小明', self.a.run('inbox'))      # was told

    def test_who_was_stopped_since_it_asked_gets_nothing(self):
        x, y = self.chat('acme-1'), self.chat('acme-2')
        for chat in (x, y):
            chat.run('join')
        self.claim(self.a, '应用:Foo')
        self.sandboxed()
        self.claim(x, '真机:一')
        self.claim(y, '真机:二')
        x.run('pause')
        y.run('usage', '5h:95:%d' % (self.t + 3600))
        self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertNotIn('真机', self.a.run('device', 'list'))
        for chat in (x, y):
            self.assertIn('没领', chat.run('inbox'))

    def test_a_request_nobody_understands_does_not_hold_up_the_others(self):
        x = self.chat('acme-1')
        x.run('join')
        self.claim(self.a, '应用:Foo')
        self.sandboxed()
        n = self.one('SELECT max(id) FROM agents')[0]
        with contextlib.closing(self.db()) as db:
            for k, (who, value) in enumerate((
                    (n, '["later", []]'), (n, 'x'), (n, '[1]'), (n, '["claim", [5, "", 9]]'),
                    (n, '["claim", [["\\udcff"], "", 9]]'), (n, '["inherit", [1]]'),
                    (99, '["release", [[]]]'), ('x', '["release", [[]]]'))):
                db.execute('INSERT INTO meta VALUES (?, ?)', ('device-%d.0-%s' % (k, who), value))
            db.commit()
        self.claim(x, '真机:一')
        self.outside(self.a)
        until(lambda: not self.waiting())
        out = self.a.run('device', 'list')
        self.assertIn('真机:一', out)
        self.assertIn('应用:Foo｜claude', out)      # not inherited by somebody else
        self.assertIn('看不懂', x.run('inbox'))

    def test_a_new_chat_goes_on_with_what_the_old_one_used(self):
        self.a.run('join', cwd=self.other)
        self.claim(self.a, PHONE, WATCH)
        self.a.run('-C', self.other, 'device', 'claim', '应用:Foo', '--for', 'x')
        self.later(700)
        c = self.chat('claude-3')
        self.assertIn('也归你了', c.run('join', '--takeover', self.a.name))
        self.assertIn('占着 iPhone', c.run('state'))
        self.claim(c, PHONE, WATCH)
        c.run('leave', '走了')      # in this project only
        self.assertIn('应用:Foo', c.run('device', 'list'))
        self.assertNotIn('iPhone', c.run('device', 'list').split('关着的')[0])

    def test_one_thing_however_it_is_typed(self):
        self.claim(self.a, '应用：Foo')
        self.assertIn('在用', self.claim(self.b, '应用:/Applications/foo.app', code=2))
        self.assertIn('你占着的是：应用：Foo', self.a.run('device', 'release', 'Foo', code=2))
        self.assertIn('放掉了', self.a.run('device', 'release', '应用:Foo.app'))
        self.claim(self.a, PHONE.lower())
        self.assertIn('放掉了', self.a.run('device', 'release', PHONE.lower()))

    def test_what_was_started_is_stopped_before_it_is_given_back(self):
        self.claim(self.a, PHONE)
        self.sims(PHONE)
        self.assertIn('simctl shutdown ' + PHONE, self.a.run('device', 'release', code=2))
        self.sims()
        self.assertIn('放掉了', self.a.run('device', 'release'))
        self.assertIn('没人占着', self.a.run('device', 'list'))

    def test_builds_and_what_nobody_can_look_up(self):
        chats = [self.a, self.b] + [self.chat('claude-%d' % n) for n in (3, 4)]
        for chat in chats[2:]:
            chat.run('join')
        for chat in chats[:3]:
            self.claim(chat, '编译')
        self.claim(self.a, '编译')      # its own, again
        self.assertIn('已经有 3 个', self.claim(chats[3], '编译', code=2))
        self.claim(self.a, '应用：Foo')
        self.assertIn('在用', self.claim(self.b, '应用:Foo', code=2))

    def test_who_goes_keeps_nothing(self):
        self.claim(self.a, PHONE)
        self.assertIn('放掉了：iPhone', self.a.run('leave', '走了'))
        self.claim(self.b, PHONE)
        self.assertIn('放掉了：iPhone', self.b.run(
            'usage', '5h:95:%d' % (self.t + 3600), '--stop', '一半', cwd=self.other))
        self.assertIn('没人占着', self.b.run('device', 'list', cwd=self.other))

    def test_in_a_sandbox_somebody_outside_does_it(self):
        x = self.chat('acme-1')
        x.run('join')
        x.run('inbox')
        self.claim(self.a, '应用:Foo')      # so that there is a table
        self.sandboxed()
        out = self.claim(x, NAMES[PHONE_2], NAMES[WATCH_2])      # nothing there tells about simulators
        self.assertIn('请用户打开面板', out)
        self.assertIn('别动它', out)
        self.assertNotIn('iPhone', x.run('device', 'list'))
        self.sims()
        listener = self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertIn('你要的设备：领到了', x.run('inbox'))
        self.sandboxed()
        self.assertIn('占着 ' + NAMES[WATCH_2], x.run('state'))
        self.assertIn('已经托外面的代办', x.run('device', 'release', PHONE_2))
        self.assertIn('代办', x.run('leave', '走了'))      # with the watch still in its hands
        listener.kill()
        self.sims()
        self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertNotIn('Acme', self.a.run('device', 'list').split('关着的')[0])

    def test_who_left_gets_nothing_any_more(self):
        x = self.chat('acme-1')
        x.run('join')
        self.claim(self.a, '应用:Foo')
        self.sandboxed()
        self.claim(x, '真机:小明的手机')
        x.run('leave', '等不到')
        self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertNotIn('小明', self.a.run('device', 'list'))

    def test_what_it_asked_for_earlier_comes_first(self):
        """Asked in a sandbox while nobody was there to do it; later the same chat may do it itself."""
        x = self.chat('acme-1')
        x.run('join')
        self.claim(x, '真机:一')
        everything = os.path.join(self.tmp, 'local', 'machine.db')
        os.chmod(everything, 0o444)
        self.claim(x, '真机:二')
        self.later(1)
        x.run('device', 'release', '真机:一')
        self.assertEqual(self.waiting(), 2)
        os.chmod(everything, 0o644)
        self.claim(x, '真机:一')
        self.assertEqual(self.waiting(), 0)
        out = self.a.run('device', 'list')
        self.assertIn('真机:一', out)
        self.assertIn('真机:二', out)
        self.assertIn('领到了', x.run('inbox'))

    def test_a_device_goes_to_whoever_is_there_now(self):
        """The takeover was asked for in a sandbox, and the next one came before anybody did it."""
        for n, last in enumerate(('taken over', 'left', 'nothing to take over')):
            with self.subTest(last):
                old, new, newest = (self.chat('acme-%d%d' % (n, i)) for i in range(3))
                thing = '真机:%d' % n
                old.join()
                self.claim(old, thing)
                os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o444)
                if last == 'nothing to take over':
                    old.run('leave', '走了')
                self.later(700)
                new.join('--takeover', old.name)
                if last == 'taken over':
                    self.later(700)
                    newest.join('--takeover', new.name)
                elif last == 'left':
                    new.run('leave', '走了')
                listener = self.outside(self.a)
                until(lambda: not self.waiting())
                listener.kill()
                if last == 'taken over':
                    self.assertIn('占着 ' + thing, newest.run('state'))
                    self.assertIn('放掉了', newest.run('device', 'release'))
                else:
                    self.assertNotIn(thing, self.a.run('device', 'list'))
                if last == 'nothing to take over':
                    self.assertIn('已经放掉了', new.run('inbox'))

    def test_a_build_leaves_an_old_place_alone_while_another_is_free(self):
        self.claim(self.a, '编译')
        self.later(3600 + 660)
        self.assertIn('编译2', self.claim(self.b, '编译'))
        self.assertNotIn('要用重新领', self.a.run('inbox'))

    def test_who_only_listens_to_itself_is_told_the_way_out(self):
        self.a.run('inbox')
        self.claim(self.a, '应用:Foo')
        self.sandboxed()
        self.a.watch()
        self.assertIn('几分钟没回信就请用户打开面板', self.claim(self.a, '真机:一'))

    def test_a_former_user_nobody_knows_any_more(self):
        self.needs_ps()
        thing = '真机:Phone-%d' % os.getpid()      # no other program may be working with it
        self.claim(self.b, thing)
        shutil.rmtree(os.path.join(self.other, '.forgeband'))
        self.chat('claude-9').run('join', cwd=self.other)
        self.later(3600 + 700)
        self.assertIn('领到了', self.claim(self.a, thing))

    def test_what_it_claims_elsewhere_meanwhile_is_not_given_back(self):
        """The same chat in two projects. What it asked for here is carried out late."""
        x = self.chat('acme-1')
        x.run('join', cwd=self.other)
        x.run('join')
        self.claim(self.a, '应用:Bar')
        everything = os.path.join(self.tmp, 'local', 'machine.db')
        os.chmod(everything, 0o444)
        self.claim(x, '真机:一')
        self.later(1)
        self.assertIn('现在办不了', x.run('device', 'release'))
        self.later(1)
        os.chmod(everything, 0o644)
        self.assertIn('领到了', x.run('device', 'claim', '真机:一', '--for', 'x', cwd=self.other))
        self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertIn('真机:一｜acme', self.a.run('device', 'list'))

    def test_a_table_of_an_older_version_goes_on(self):
        self.a.run('state')
        with contextlib.closing(sqlite3.connect(
                os.path.join(self.tmp, 'local', 'machine.db'))) as db, db:
            db.execute('CREATE TABLE uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT,'
                       ' agent TEXT, root TEXT, why TEXT, until REAL)')
            db.execute('INSERT INTO uses VALUES (?, ?, ?, ?, ?, ?, ?)', (
                '真机:一', '真机:一', self.one('SELECT session FROM agents')[0], self.a.name,
                self.project, 'x', self.t + 3600))
        self.assertIn('真机:一', self.a.run('device', 'list'))
        self.assertIn('在用', self.claim(self.b, '真机:一', code=2))
        self.assertIn('放掉了：真机:一', self.a.run('device', 'release'))
        self.assertIn('领到了', self.claim(self.b, '真机:一'))

    def test_given_back_but_not_done_yet(self):
        x = self.chat('acme-1').join()
        x.run('device', 'claim', '真机:一', '--for', 'x')
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o444)
        self.assertIn('band panel', x.run('device', 'release'))
        self.later(1200)
        self.assertIn('占着 真机:一，正托人放掉', x.run('state'))

    def test_time_asleep_takes_nothing_away(self):
        with open(os.path.join(self.tool, 'forgeband', 'base.py'), 'a') as f:
            f.write('\n\ndef woke():\n    return %r\n' % (self.t + 7800))      # it has no fake
        self.needs_ps()
        thing = '真机:S%d' % os.getpid()
        self.claim(self.a, thing)
        self.later(7801)
        self.assertNotIn('--user-ok', self.claim(self.b, thing, code=2))
        self.assertIn('再领一次', self.a.run('state'))
        self.later(600)
        self.assertIn('领到了', self.claim(self.b, thing))

    def test_a_real_device_however_it_is_typed(self):
        self.needs_ps()
        n = os.getpid()
        self.claim(self.a, '真机:“小明”的\u00a0iPhone %d' % n)
        self.assertIn('在用', self.claim(self.b, '真机:"小明"的 iPhone%d' % n, code=2))
        out = self.claim(self.b, '真机:"小明"的 iPhone%d' % n, code=2, more=['--user-ok'])
        self.assertIn('用户同意也还不行', out)
        self.wait_for(sys.executable, '-c', 'import time; time.sleep(60)',
                      'platform=iOS,name=“小明”的 iPhone %d' % n)
        self.later(4300)
        self.assertIn('像是还有程序在用', self.claim(self.b, '真机:"小明"的 iPhone %d' % n, code=2))

    def test_what_the_old_chat_gets_while_it_is_replaced(self):
        x = self.chat('acme-1').join()
        self.claim(self.a, '应用:Bar')
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        os.chmod(shared, 0o444)
        self.claim(x, '真机:一')
        self.later(700)
        os.chmod(shared, 0o644)
        with open(os.path.join(self.tool, 'forgeband', 'people.py'), 'a') as f:
            f.write('\n\nslow = take_over\n\n\ndef take_over(db, *args):\n'
                    '    from . import device\n    device.serve(db)\n    return slow(db, *args)\n')
        y = self.chat('acme-2')
        self.assertIn('也归你了', y.run('join', '--takeover', x.name))
        self.assertIn('放掉了：真机:一', y.run('device', 'release'))

    def test_a_real_device_goes_by_its_name_only(self):
        self.claim(self.a, '真机:小明的 iPhone (2)')
        self.assertIn('在用', self.claim(self.b, '真机：小明的iPhone（２）', code=2))
        for number in ('00008150-001A2B3C4D5E6F70', PHONE, 'a1' * 20):
            self.assertIn('真机:名字', self.claim(self.b, '真机:' + number, code=2))
        self.claim(self.b, '真机:R5CT10ABCDE')      # short ones are names

    def test_a_real_device_in_use_by_its_number(self):
        from forgeband import device
        use = {'thing': '真机:小明的IPHONE', 'name': 'x', 'until': 0}
        for args, free in (('xcodebuild test -destination platform=iOS,id=00008150-001A', False),
                           ('xcrun devicectl device install app --device 00008150-001A a.app', False),
                           ('fb-idb install -u 00008150-001A a.app', False),
                           ('ios-deploy -d 00008150-001A', False),
                           ('some app --launch-time-ticks=1700008150', True)):
            self.assertIs(device.over(use, args), free, args)
            self.assertIs(device.over(dict(use, thing='应用:FOO'), args), True)

    def test_a_phone_that_is_just_called_iphone(self):
        """Nobody claimed it. Other projects build and test in simulators: that is not its work."""
        from forgeband import device
        use, other = {'thing': '真机:IPHONE', 'name': '真机:iPhone'}, [{'name': '真机:watch'}]
        for args, used, beside in (
                ('xcodebuild test -destination platform=iOS Simulator,name=iPhone 17 Pro', 0, 0),
                ('clang -isysroot /X/iPhoneOS27.3.sdk -DIPHONEOS_DEPLOYMENT_TARGET=26', 0, 0),
                ('xcodebuild test -destination platform=iOS,name=iPhone', 1, 1),
                ('xcodebuild test -destination platform=iOS,id=00008150-001A', 1, 0)):      # the watch?
            self.assertEqual(device.runs(use, 'x\n' + args, []), used, args)
            self.assertEqual(device.runs(use, args + '\nx', other), beside, args)

    def test_only_what_is_given_back_is_called_so(self):
        x = self.chat('acme-1').join()
        self.claim(x, '真机:手表')
        self.claim(x, '真机:手机')
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        os.chmod(shared, 0o444)
        x.run('device', 'release', '真机:手表')
        out = x.run('state')
        self.assertIn('占着 真机:手表，正托人放掉', out)
        self.assertIn('占着 真机:手机，还有', out)
        os.chmod(shared, 0o644)

    def test_two_that_an_older_version_let_have_one_thing(self):
        shared = sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))
        self.addCleanup(shared.close)
        self.claim(self.a, '真机:MY PHONE')
        shared.execute("UPDATE uses SET thing = 'x'")
        shared.commit()
        self.claim(self.b, '真机:MYPHONE', more=['--minutes', 90])
        shared.execute("UPDATE uses SET thing = '真机:MY PHONE' WHERE thing = 'x'")
        shared.commit()
        for chat in (self.a, self.b):      # neither may go on until the other gives it back
            self.assertIn('在用', self.claim(chat, '真机:My Phone', code=2))
        self.assertEqual(shared.execute('SELECT count(*) FROM uses').fetchone()[0], 2)
        self.b.run('device', 'release', cwd=self.other)
        self.claim(self.a, '真机:My Phone')
        self.assertIn('放掉了', self.a.run('device', 'release', '真机:my phone'))
        self.assertEqual(shared.execute('SELECT count(*) FROM uses').fetchone()[0], 0)

    def test_only_the_status_line_tells_what_is_held(self):
        x = self.chat('acme-1').join()
        self.claim(self.a, '应用:Bar')
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o444)
        self.claim(x, '真机:一', '真机:二', '真机:三')
        self.outside(self.a)
        until(lambda: not self.waiting())
        out = x.run('state')
        for thing in '一二三':
            self.assertIn('占着 真机:' + thing, out)
        x.run('device', 'release')      # before it read that it got them
        out = x.run('inbox')
        self.assertIn('状态行里还写着占着它才算', out)
        self.assertNotIn('占着 真机', out)

    def test_who_stops_or_goes_while_somebody_asks_for_it_gets_nothing(self):
        self.claim(self.a, '真机:一')
        self.later(700)
        x, y, z = self.chat('acme-1').join(), self.chat('acme-2').join(), self.chat('acme-3')
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o444)
        x.run('join', '--takeover', self.a.name)
        self.later(1)
        self.claim(y, NAMES[PHONE_2])
        x.run('usage', '5h:95:%d' % (self.t + 3600), '--stop', '一半')
        with open(self.env['BAND_XCRUN'], 'w') as f:
            f.write('#!/bin/sh\ntouch "%s/asked"\nsleep 2\ncat "%s/sims"\n' % (self.tmp, self.tmp))
        self.later(700)
        b = self.chat('claude-3').join()
        self.outside(b)
        until(lambda: os.path.exists(os.path.join(self.tmp, 'asked')))
        z.run('join', '--takeover', y.name)
        until(lambda: not self.waiting())
        self.assertIn('没人占着', b.run('device', 'list'))

    def test_an_answer_is_never_lost(self):
        """The listener that does it ends in the middle: the next one does it again."""
        x = self.chat('acme-1')
        x.run('join')
        x.run('inbox')
        self.claim(self.a, '应用:Foo')
        self.sandboxed()
        self.claim(x, NAMES[PHONE_2])
        self.sims()
        with open(self.env['BAND_XCRUN']) as f:
            fast = f.read()
        with open(self.env['BAND_XCRUN'], 'w') as f:
            f.write('#!/bin/sh\ntouch "%s/asked"\nexec sleep 20\n' % self.tmp)
        os.chmod(os.path.join(self.tmp, 'local', 'machine.db'), 0o644)
        self.a.run('inbox')
        first = self.a.start('watch', '--tick', '0.05')
        until(lambda: os.path.exists(os.path.join(self.tmp, 'asked')))
        first.kill()
        with open(self.env['BAND_XCRUN'], 'w') as f:
            f.write(fast)
        self.outside(self.a)
        until(lambda: not self.waiting())
        self.assertIn('你要的设备：领到了', x.run('inbox'))

    def test_a_damaged_list_is_not_a_sandbox(self):
        self.claim(self.a, '应用:Foo')
        with open(os.path.join(self.tmp, 'local', 'machine.db'), 'r+b') as f:
            f.write(b'rubbish' * 200)
        self.assertNotIn('沙盒', self.claim(self.a, '应用:Bar', code=2))
        self.assertEqual(self.waiting(), 0)


class Page(Panel):
    def test_the_user_sees_who_uses_what(self):
        self.a.run('device', 'claim', '应用:Foo', '--for', '装新版')
        self.open()
        use = json.loads(self.ask()[2])['uses'][0]
        self.assertEqual([use['name'], use['agent'], use['why'], use['path']],
                         ['应用:Foo', self.a.name, '装新版', self.project])


if __name__ == '__main__':
    unittest.main()
