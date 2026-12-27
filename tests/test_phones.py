"""Who gets a phone or a simulator, with command lines as ps really prints them."""
import os
import sys
import unittest

import test_device
from test_device import NAMES, PHONE

UDID = '00008150-001A2B3C4D5E6F70'      # what xcodebuild calls a phone
CORE = '7E3B1C5A-2D4F-4B6A-9C8E-0F1A2B3C4D5E'      # the Identifier in `devicectl list devices`


class Ps(test_device.Shared):
    """The programs are stand-ins with such a command line. No device is touched, and what else
    runs on this computer does not count."""

    def setUp(self):
        super().setUp()
        self.needs_ps()
        with open(os.path.join(self.tool, 'forgeband', 'device.py'), 'a') as f:
            f.write("\n\ndef working():\n    every = everything()\n    return every and 'launchd\\n' +"
                    " '\\n'.join(p for p in every.split('\\n') if %r in p)\n" % self.tmp)
        self.b = self.chat('acme-1')      # of another vendor: the quota of a is not its own
        self.b.run('join', cwd=self.other)

    def program(self, *words):
        return self.wait_for(sys.executable, '-c', 'import time; time.sleep(100)', *(
            words + (os.path.join(self.tmp, 'build', 'My.app'),)))

    def expired(self, thing):
        self.claim(self.a, thing)
        self.later(3600 + 700)

    def test_expired_but_its_app_still_runs_there_by_the_identifier_of_devicectl(self):
        self.expired('真机:小明的 iPhone')
        self.program('xcrun', 'devicectl', 'device', 'process', 'launch', '--console',
                     '--device', CORE)
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def test_nobody_claimed_it_but_an_app_runs_there_by_the_identifier_of_devicectl(self):
        self.program('xcrun', 'devicectl', 'device', 'process', 'launch', '--console',
                     '--device', CORE)
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def test_expired_but_ios_deploy_still_debugs_there(self):
        self.expired('真机:小明的 iPhone')
        self.program('ios-deploy', '-d', '-i', UDID, '-b')
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def test_the_same_by_its_long_number(self):      # this one is seen
        self.expired('真机:小明的 iPhone')
        self.program('xcodebuild', 'test', '-destination', 'platform=iOS,id=' + UDID)
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def stopped_with_a_test_running(self):
        self.claim(self.a, '真机:小明的 iPhone')
        self.program('xcodebuild', 'test', '-destination', 'platform=iOS,id=' + UDID)
        self.a.run('usage', '5h:95:%d' % (self.t + 3600), '--stop', '界面测试在后台跑着')

    def test_stopped_for_its_quota_but_its_test_goes_on(self):      # this one is seen
        self.stopped_with_a_test_running()
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def test_the_same_after_somebody_forgot_another_phone_last_week(self):
        c = self.chat('acme-2').join()
        c.run('device', 'claim', '真机:旧手机', '--for', 'x')
        self.later(7 * 86400)
        self.stopped_with_a_test_running()
        self.assertIn('还有程序在用', self.claim(self.b, '真机:小明的 iPhone', code=2))

    def test_a_build_does_not_keep_a_phone_that_is_just_called_iphone(self):
        self.expired('真机:iPhone')
        self.program('clang', '-isysroot', '/X/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.3.sdk',
                     '-DIPHONEOS_DEPLOYMENT_TARGET=26.0', '-o')
        self.assertIn('领到了', self.claim(self.b, '真机:iPhone'))

    def test_the_listener_of_band_itself_does_not_keep_a_watch(self):
        self.expired('真机:Watch')
        self.a.run('inbox')
        self.a.watch()      # as every chat that waits for letters
        self.assertIn('领到了', self.claim(self.b, '真机:Watch'))

    def test_a_window_of_the_simulator_app_does_not_keep_a_simulator_that_is_off(self):
        """`open -a Simulator --args -CurrentDeviceUDID …`: these words stay until the app quits."""
        self.b = self.chat('claude-2')
        self.expired(PHONE)
        self.program('/Applications/Xcode.app/Contents/Developer/Applications/Simulator.app/Contents'
                     '/MacOS/Simulator', '-CurrentDeviceUDID', PHONE)
        self.assertIn('领到了', self.claim(self.b, NAMES[PHONE]))


for name in [n for n in dir(test_device.Shared) if n.startswith('test_')]:
    setattr(Ps, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
