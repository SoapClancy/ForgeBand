"""A real device or an app nobody can ask about: what the next one hears who wants it."""
import os
import subprocess
import sys
import unittest

import test_device


class Real(test_device.Shared):
    """The programs are only stand-ins with such a command line. No device is touched."""

    def setUp(self):
        super().setUp()
        self.needs_ps()
        self.b = self.chat('acme-1')      # of another vendor: the quota of a is not its own
        self.b.run('join', cwd=self.other)
        self.thing = '真机:小明的 iPhone %d' % os.getpid()

    def works_with_it(self):
        self.wait_for(sys.executable, '-c', 'import time; time.sleep(60)', 'xcodebuild', 'test',
                      '-destination', 'platform=iOS,name=' + self.thing.split(':')[1])

    def asks(self, thing):
        r = subprocess.run(self.b.argv('device', 'claim', thing, '--for', '装我的版本'), cwd=self.other,
                           env=self.b.environ(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return r.stdout.decode()

    def test_the_old_user_stopped_for_its_quota_but_its_test_goes_on(self):
        self.claim(self.a, self.thing)
        self.works_with_it()
        self.a.run('usage', '5h:95:%d' % (self.t + 3600), '--stop', '界面测试在后台跑着')
        self.assertRegex(self.asks(self.thing), '没领到|程序')      # not as if nothing was there

    def test_the_old_user_left_but_its_test_goes_on(self):
        self.claim(self.a, self.thing)
        self.works_with_it()
        self.a.run('leave', '界面测试在后台跑着')
        self.assertRegex(self.asks(self.thing), '没领到|程序')

    def test_nothing_runs_on_it(self):
        self.claim(self.a, self.thing)
        self.a.run('leave', '走了')
        self.assertRegex(self.asks(self.thing), '^领到了[^程]*$')

    def test_another_name_for_the_same_phone(self):
        """Nobody can tell that it is the same one, but whoever asks can be told what is in use."""
        self.claim(self.a, self.thing)
        self.assertIn(self.thing.split(':')[1], self.asks('真机:iPhone 17 Pro Max %d' % os.getpid()))


for name in [n for n in dir(test_device.Shared) if n.startswith('test_')]:
    setattr(Real, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
