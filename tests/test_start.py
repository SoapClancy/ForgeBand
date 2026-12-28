"""The dashboard without a chat or a window behind it: started by the app, closed from the page."""
import json
import os
import plistlib
import re
import signal
import sys
import unittest
from unittest import mock

from util import Case, REPO, until
import test_page
import test_panel
from forgeband import base, panel
from forgeband.adapters import _notice


class Alone(test_panel.Panel):
    def setUp(self):
        super().setUp()
        self.local = self.env['BAND_LOCAL']
        self.addCleanup(self.end)

    def said(self):
        with open(os.path.join(self.local, 'panel.lock'), encoding='utf-8') as f:
            return f.read().split('\n')

    def gone(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True

    def end(self):
        try:
            pid = int(self.said()[2])
            os.kill(pid, signal.SIGKILL)
        except (OSError, IndexError):
            return
        until(lambda: self.gone(pid))

    def start(self):
        """The address, which is all that it says, and which process that is."""
        out = self.a.run('panel', '--start')
        self.assertRegex(out, r'^http://forgeband\.localhost:\d+/[^\n]*\n$')
        self.port = int(re.search(r':(\d+)/', out).group(1))
        self.assertEqual(self.ask('/')[0], 200)
        return out.strip(), int(self.said()[2])

    def test_one_that_runs_stays(self):
        first = self.start()
        self.assertEqual(self.start(), first)
        self.assertIn(first[0], self.a.run('panel'))      # the usual way sees it as well

    def test_one_of_another_copy_makes_way(self):
        _, old = self.start()
        with open(os.path.join(self.local, 'panel.lock'), 'r+', encoding='utf-8') as f:
            url = f.readline()
            f.seek(0)
            f.truncate()
            f.write('%s/older/copy\n%d' % (url, old))
        _, new = self.start()
        self.assertNotEqual(new, old)
        self.assertTrue(self.gone(old))

    def test_one_that_does_not_say_which_it_is_stays(self):
        """From before this was there: it cannot be told to go."""
        self.open()
        with open(os.path.join(self.local, 'panel.lock'), 'r+', encoding='utf-8') as f:
            url = f.readline()
            pid = int(f.read().split('\n')[1])
            f.seek(0)
            f.truncate()
            f.write(url + '/older/copy')
        self.assertEqual(self.a.run('panel', '--start'), url)
        self.assertFalse(self.gone(pid))

    def test_what_a_dead_one_left_behind_is_no_address(self):
        self.folder('local')
        with open(os.path.join(self.local, 'panel.lock'), 'w', encoding='utf-8') as f:
            f.write('http://forgeband.localhost:1/\n%s\n%d' % (REPO, os.getpid()))
        self.assertNotIn(':1/', self.start()[0])      # and this process here is still alive

    def test_a_click_on_a_notification_leads_to_its_project_once(self):
        url, _ = self.start()
        with open(os.path.join(self.local, 'notice.url'), 'w', encoding='utf-8') as f:
            f.write('http://forgeband.localhost:1/#/some/project')
        self.assertEqual(self.start()[0], url + '#/some/project')
        self.assertEqual(self.start()[0], url)

    def test_closed_from_the_page_and_opened_again(self):
        _, pid = self.start()
        body = json.dumps({'do': 'quit', 'to': {}, 'body': ''}).encode()
        self.assertEqual(self.ask('/do', 'POST', body, X_Band='x')[0], 403)
        self.assertEqual(self.ask()[0], 200)
        key = re.search(r'"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)
        self.assertEqual(self.ask('/do', 'POST', body, X_Band=key)[0], 200)
        until(lambda: self.gone(pid))
        self.assertNotEqual(self.start()[1], pid)

    def test_why_it_does_not_start(self):
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(base, 'door', lambda: '/nowhere'), \
                self.assertRaises(SystemExit) as e:
            panel.start()
        self.assertIn('/nowhere/band', str(e.exception))


class Look(Case):
    def test_the_page_has_the_picture(self):
        """In the page itself: nothing else may be loaded, and no letter may end the address."""
        page = panel.written(base.read(os.path.join(base.HERE, 'panel.html')))
        self.assertIn('<link rel="icon" href="data:image/svg+xml,{{ICON}}">', page)
        self.assertTrue(base.read(os.path.join(base.HERE, 'icon.svg')).startswith('<svg '))

    @unittest.skipUnless(sys.platform == 'darwin', 'only a Mac has such apps')
    def test_the_app_has_the_picture_and_starts_this_tool(self):
        with mock.patch.dict(os.environ, BAND_LOCAL=self.folder('local')), \
                mock.patch.object(base, 'door', lambda: '/a "b" \\ c'):
            path = _notice.app()
        inside = os.path.join(path, 'Contents')
        with open(os.path.join(inside, 'Resources', 'applet.icns'), 'rb') as f, \
                open(os.path.join(base.HERE, 'icon.icns'), 'rb') as own:
            self.assertEqual(f.read(), own.read())
        self.assertNotIn('Assets.car', os.listdir(os.path.join(inside, 'Resources')))
        with open(os.path.join(inside, 'Info.plist'), 'rb') as f:
            about = plistlib.load(f)
        self.assertNotIn('CFBundleIconName', about)
        self.assertIn('''do shell script "'/a \\"b\\" \\\\ c/band' panel --start"''', about['Made'])

    def test_it_is_not_made_by_a_test(self):
        with mock.patch.dict(os.environ, BAND_NOTICE='/x'), \
                mock.patch.object(_notice, 'app', side_effect=AssertionError('made')):
            _notice.ready()


@unittest.skipUnless(os.access(test_page.JSC, os.X_OK), 'no JavaScript engine here')
class Closing(unittest.TestCase):
    js = test_page.Script.js

    def test_it_asks_first(self):
        self.js("""
            refresh(data([p()])); click("quit");
            same([id("asking").open, id("question").textContent, id("sure").textContent, document.activeElement === id("never"), posts], [true, "关掉面板？", "关掉", true, []]);
            click("never"); same([id("asking").open, posts], [false, []]);
            click("quit"); click("sure");
            same([id("asking").open, posts.map(x => [x.do, x.to])], [false, [["quit", {}]]]);
            click("stop"); same(id("sure").textContent, "确认停下");""")


if __name__ == '__main__':
    unittest.main()
