import unittest
from unittest import mock
from util import Case
from forgeband import base, sims

A, B = 'AAAAAAAA-0000-0000-0000-000000000001', 'BBBBBBBB-0000-0000-0000-000000000002'


def lists(*names):
    return {u: {'udid': u, 'name': n, 'on': True, 'system': 'iOS 26'} for u, n in zip((A, B), names)}


class Tests(unittest.TestCase):
    def seen(self, args, *names):
        return sims.tests(lists(*names), {5: sims.Program(1, 0, args)})[5]

    def test_the_action_comes_last(self):
        for tail in ('test', 'clean test', 'test-without-building', 'test CODE_SIGNING_ALLOWED=NO'):
            with self.subTest(tail):
                self.assertEqual(self.seen('/x/xcodebuild -scheme App -destination platform=iOS Simulator,name='
                                           'iPhone 17 - Claude ' + tail, 'iPhone 17 - Claude'), {A})

    def test_control_the_action_comes_first(self):
        self.assertEqual(self.seen('/x/xcodebuild test -scheme App -destination platform=iOS Simulator,name='
                                   'iPhone 17 - Claude', 'iPhone 17 - Claude'), {A})

    def test_by_name_only_what_is_meant(self):
        self.assertEqual(self.seen('/x/xcodebuild -destination platform=iOS Simulator,name=iPhone 17 Pro test',
                                   'iPhone 17', 'iPhone 17 Pro'), {B})


class Taken(unittest.TestCase):
    def test_what_was_confirmed_does_not_come_back_after_midnight(self):
        """The page goes by when it was: the words of a time get a date after midnight."""
        import time
        from forgeband import device
        at = time.mktime((2026, 12, 27, 23, 50, 0, 0, 0, -1))
        row = dict(at=at, name='X', was='a', was_root='/w/one', agent='b', root='/w/two', late=60)
        said = []
        for t in (at + 60, at + 3600):
            with mock.patch.object(base, 'now', lambda: t), mock.patch.object(
                    device, 'seen', lambda sql, *a, of='uses': [row] * (of == 'taken')), mock.patch.object(
                    sims, 'look', return_value={'found': ({}, []), 'running': {}, 'moved': {}, 'from': {},
                                                'load': ({}, None)}):
                said.append(device.look()['taken'])
        self.assertEqual(said[0][0]['at'], at)
        self.assertEqual(said[0], said[1])



class Words(unittest.TestCase):
    """The same two tests of two projects on one simulator; only the order of the words differs."""
    def judged(self, args):
        t = base.now()
        run = {1: sims.Program(0, t - 9000, 'launchd_sim /U/Devices/%s/data/var/x' % A),
               5: sims.Program(0, t - 8000, args), 6: sims.Program(0, t - 8000, args)}
        found = (lists('iPhone 17 - Claude'), [])
        return sims.judge({'found': found, 'running': run, 'moved': sims.moved(found, run), 'load': ({}, None),
                           'from': {5: ('/w/one', None), 6: ('/w/two', None)}}, [], {'claude'})

    def check(self, args):
        d = self.judged(args)
        print(d['devices'][0]['state'], d['devices'][0]['words'], d['needs'])
        self.assertEqual(d['devices'][0]['mood'], 'busy')
        self.assertEqual(d['devices'][0]['crash'], ['one', 'two'])

    def test_control_first(self):
        self.check('/x/xcodebuild test -scheme App -destination platform=iOS Simulator,name=iPhone 17 - Claude')

    def test_last(self):
        self.check('/x/xcodebuild -scheme App -destination platform=iOS Simulator,name=iPhone 17 - Claude test')


class Old(unittest.TestCase):
    def test_an_old_look_is_not_shown_as_a_new_one(self):
        import sqlite3
        from forgeband import panel
        good = {'at': 1, 'ok': True, 'devices': [], 'needs': [], 'off': [], 'all': None, 'taken': []}
        with mock.patch.dict(panel.looked, clear=False), mock.patch.object(
                panel.device, 'look', side_effect=[good, sqlite3.OperationalError('locked')]):
            panel.looked.update(at=0)
            self.assertTrue(panel.phones()['ok'])
            panel.looked['since'] -= 60
            self.assertFalse(panel.phones()['ok'])


if __name__ == '__main__':
    unittest.main()
