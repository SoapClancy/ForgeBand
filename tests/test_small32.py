import unittest
from contextlib import closing
from unittest.mock import patch

from util import Case
from forgeband import device, mail, people, view


class Phones(unittest.TestCase):
    phone = dict(thing='真机:IPHONE', name='真机:iPhone')

    def test_complete_name(self):
        for args in ('-destination platform=iOS,name=iPhone 17 Pro',
                     'devicectl device info details --device iPhone 17 Pro',
                     'actool --target-device iphone --app-icon AppIcon'):
            self.assertFalse(device.runs(self.phone, args, [{'name': '真机:iPhone 17 Pro'}]), args)
        self.assertTrue(device.runs(dict(self.phone, thing='真机:IPHONE17PRO'),
                                    'devicectl device info details --device iPhone 17 Pro'))

    def test_numbers(self):
        uuid = '12345678-abcd-abcd-abcd-123456789abc'
        for args in ('devicectl device info details --device ' + uuid,
                     'devicectl device info details -d "' + uuid + '"',
                     'ios-deploy -i ' + 'ab' * 20, 'platform=iOS,id=' + 'ab' * 20):
            self.assertTrue(device.runs(self.phone, args), args)
            self.assertFalse(device.runs(self.phone, args, [{'name': '真机:另一台'}]), args)
        self.assertFalse(device.runs(self.phone, 'git show ' + 'ab' * 20))


class Stops(Case):
    def test_follow_the_project(self):
        for n in (1, 2, 3):
            last = self.chat('claude-%d' % n).join()
        with closing(self.db()) as db:
            a, named, b = [x['id'] for x in people.team(db)]
            mail.pause(db, [a])
            mail.pause(db)
            mail.pause(db, [named])      # the user names it, though all are stopped: it stays so
            last.run('pause')      # as its rules say when the user stopped everybody
            mail.resume(db, alone=False)
            self.assertEqual({x['id'] for x in people.team(db) if mail.paused(db, x)}, {a, named})

    def test_one_line(self):
        self.chat('claude-1').join()
        team = [dict(stuck=False, unread=1, paused=False, held=False, lies=False,
                     agent=dict(name=n, wake_count=3, wake_error=n + '失败')) for n in ('甲', '乙')]
        with closing(self.db()) as db, patch.object(people, 'moved', return_value=view.now()):
            lines = view.needs_user(db, team)
        self.assertEqual(len(lines), 1)
        for n in ('甲', '乙'):
            self.assertIn(n + '失败', lines[0])


class Selection(unittest.TestCase):
    def test_partial_stop(self):
        from test_page import Script
        Script().js("""
            pick("/p", 1); pick("/p", 2);
            answer = () => ({ done: ["claude-a"], bad: ["claude-b"] });
            click("stop"); way("some"); click("sure");
            id("body").value = "接着做"; send(id("body"));
            same(posts[1].to, [{ project: "/p", agents: [1, 2] }]);""")
