"""Simulators and the like: one use at a time, seen by every project on this computer."""
import json
import os
import subprocess
import sys
import unittest

from test_panel import Panel
from util import Case, ends, until

PHONE, WATCH, THEIRS = ('%s0000000-0000-4000-8000-000000000000' % n for n in 'ABC')
NAMES = {PHONE: 'iPhone 17 Pro Max - Claude', WATCH: 'Apple Watch Ultra 4 - Claude',
         THEIRS: 'iPhone 17 Pro - ChatGPT'}


class Shared(Case):
    """a and b are chats of the same vendor in two projects."""

    def setUp(self):
        super().setUp()
        self.env['BAND_XCRUN'] = os.path.join(self.tmp, 'xcrun')
        with open(self.env['BAND_XCRUN'], 'w') as f:
            f.write('#!/bin/sh\ncat "%s"\n' % os.path.join(self.tmp, 'sims'))
        os.chmod(self.env['BAND_XCRUN'], 0o755)
        self.sims()
        self.other = self.folder('other')
        self.git('init', '-q', cwd=self.other)
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2')
        self.b.run('join', cwd=self.other)

    def sims(self, *booted):
        with open(os.path.join(self.tmp, 'sims'), 'w') as f:
            json.dump({'devices': {'iOS': [
                {'udid': u, 'name': n, 'state': 'Booted' if u in booted else 'Shutdown'}
                for u, n in NAMES.items()]}}, f)

    def claim(self, chat, *things, code=0, more=()):
        return chat.run('device', 'claim', *things, '--for', '跑界面测试', *more, code=code,
                        cwd=self.other if chat is self.b else self.project)

    def test_a_pair_is_taken_together_or_not_at_all(self):
        self.assertIn(PHONE, self.claim(self.a, NAMES[PHONE]))
        out = self.claim(self.b, NAMES[WATCH], PHONE, code=2)
        self.assertIn('%s 在用（project，还有 1 小时）' % self.a.name, out)
        self.assertNotIn('Watch', self.a.run('device', 'list'))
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
        try:
            subprocess.run(['ps', '-axo', 'pid='], check=True, stdout=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest('这里不许看有哪些程序在跑')
        self.claim(self.a, PHONE)
        self.sims(PHONE)      # and it is still running
        self.later(3600 + 300)
        self.assertIn('过期', self.claim(self.b, PHONE, code=2))
        self.assertIn('再领一次或放掉', self.a.run('state'))
        self.later(400)
        test = self.wait_for(sys.executable, '-c', 'import time; time.sleep(60)', PHONE)
        self.assertIn('过期', self.claim(self.b, PHONE, code=2))
        test.kill()
        test.wait()
        self.claim(self.b, PHONE)
        self.assertNotIn('占着', self.a.run('state'))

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
        shared = os.path.join(self.tmp, 'local', 'machine.db')
        os.chmod(shared, 0o444)
        out = self.claim(x, '真机:小明的手机')
        self.assertIn('请用户打开面板', out)
        self.assertNotIn('领到了：', out)
        self.assertIn('没人占着', x.run('device', 'list'))
        os.chmod(shared, 0o644)
        self.a.run('inbox')
        self.a.watch()
        until(lambda: self.one("SELECT count(*) FROM messages WHERE body LIKE '%领到了%'")[0])
        self.assertIn('你要的设备：领到了', x.run('inbox'))
        os.chmod(shared, 0o444)
        self.assertIn('真机:小明的手机', x.run('state'))
        self.assertIn('已经托外面的代办', x.run('device', 'release'))


class Page(Panel):
    def test_the_user_sees_who_uses_what(self):
        self.a.run('device', 'claim', '应用:Foo', '--for', '装新版')
        self.open()
        use = json.loads(self.ask()[2])['uses'][0]
        self.assertEqual([use['name'], use['agent'], use['why'], use['path']],
                         ['应用:Foo', self.a.name, '装新版', self.project])


if __name__ == '__main__':
    unittest.main()
