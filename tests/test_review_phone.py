"""A phone that a program is using must not look free, and one with a longer name is another."""
import unittest

import util      # first: it says where the package is
from forgeband import device

NUMBER = '00008110-001A2B3C4D5E6F70'
ON = 'xcodebuild -scheme A -destination platform=iOS,name=%s '


class Phone(unittest.TestCase):
    def test_in_use_by_its_name(self):
        for name in ('iPhone', 'My iPhone'):
            use = {'thing': device.key('真机:' + name), 'name': '真机:' + name}
            for what in ('clean test', 'test-without-building', 'build-for-testing', 'archive',
                         'build CODE_SIGNING_ALLOWED=NO'):
                with self.subTest(name=name, what=what):
                    self.assertTrue(device.runs(use, ON % name + what))
            for what in ('process launch --device %s com.a.b arg1',
                         'install app --device %s /x/My App.app'):
                with self.subTest(name=name, what=what):
                    self.assertTrue(device.runs(use, 'devicectl device ' + what % name))

    def test_in_use_by_its_number(self):
        use = {'thing': '真机:IPHONE', 'name': '真机:iPhone'}
        for what in ('idb install --udid %s a.ipa', 'idevicesyslog --udid=%s',
                     'ios-deploy --id %s --bundle a.app', 'flutter run --device-id %s'):
            with self.subTest(what=what):
                self.assertTrue(device.runs(use, what % NUMBER))
                self.assertFalse(device.runs(use, what % NUMBER, [{'name': '真机:另一台'}]))

    def test_a_longer_name_is_another_phone(self):
        use = {'thing': '真机:IPHONE', 'name': '真机:iPhone'}
        for what in ('clean test', 'test-without-building', 'build CODE_SIGNING_ALLOWED=NO'):
            self.assertFalse(device.runs(use, ON % 'iPhone 17 Pro' + what))
        self.assertFalse(device.runs(
            use, 'devicectl device process launch --device iPhone 17 Pro com.a.b arg1'))


if __name__ == '__main__':
    unittest.main()
