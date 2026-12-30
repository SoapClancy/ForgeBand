"""The dashboard without a chat or a window behind it: started by the app, closed from the page."""
import concurrent.futures
import hashlib
import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import time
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

    def who(self):
        """Which process has the port that the lock names."""
        port = re.search(r':(\d+)/', self.said()[0]).group(1)
        return int(subprocess.run(['/usr/sbin/lsof', '-t', '-sTCP:LISTEN', '-iTCP:' + port],
                                  stdout=subprocess.PIPE).stdout)

    def gone(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True

    def end(self):
        try:
            pid = self.who()
            os.kill(pid, signal.SIGKILL)
        except (OSError, AttributeError, ValueError):      # none was started, or it is closed
            return
        until(lambda: self.gone(pid))

    def start(self):
        """The address, which is all that it says, and which process that is."""
        out = self.a.run('panel', '--start')
        self.assertRegex(out, r'^http://forgeband\.localhost:\d+/[^\n]*\n$')
        self.port = int(re.search(r':(\d+)/', out).group(1))
        self.assertEqual(self.ask('/')[0], 200)
        return out.strip(), self.who()

    def test_one_that_runs_stays(self):
        first = self.start()
        self.assertEqual(self.start(), first)
        self.assertIn(first[0], self.a.run('panel'))      # the usual way sees it as well

    def other(self, *key, copy='/older/copy'):
        """As if the one that runs were of another copy of the tool."""
        url = self.said()[0]
        with open(os.path.join(self.local, 'panel.lock'), 'w', encoding='utf-8') as f:
            f.write('\n'.join([url, copy, *key]))

    def test_one_of_another_copy_makes_way(self):
        _, old = self.start()
        self.other(self.said()[2])
        _, new = self.start()
        self.assertNotEqual(new, old)
        self.assertTrue(self.gone(old))

    def test_after_an_update_in_the_same_folder_the_old_one_makes_way(self):
        """It kept running after `git pull`, and the new page showed what it did not know wrongly."""
        for copy in REPO, REPO + ' (000000000000)':      # the first is what it wrote until then
            _, old = self.start()
            self.other(self.said()[2], copy=copy)
            _, new = self.start()
            self.assertNotEqual(new, old)
            self.assertTrue(self.gone(old))

    def test_after_an_update_it_goes_by_itself(self):
        """Twice the user saw a page with a program from before `git pull` behind it."""
        path = os.path.join(self.tool, 'forgeband', 'panel.py')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(', 10      # what runs', ', .3      # what runs'))
        _, old = self.start()
        with open(path, 'a', encoding='utf-8') as f:
            f.write('this does not start\n')
        time.sleep(3)
        self.assertEqual(self.who(), old)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text + '\n\nupdated = True\n')
        until(lambda: self.gone(old))
        until(lambda: len(self.said()) == 3 and self.said()[0])
        self.port = int(re.search(r':(\d+)/', self.said()[0]).group(1))
        self.assertIn(self.said()[1][-13:-1], self.ask('/')[2])      # it says which it is
        self.assertNotEqual(self.who(), old)

    def test_one_that_does_not_say_which_it_is_stays(self):
        """From before this was there: it cannot be told to go."""
        first = self.start()
        self.other()
        self.assertEqual(self.start(), first)

    def test_what_a_dead_one_left_behind_is_no_address(self):
        self.folder('local')
        with open(os.path.join(self.local, 'panel.lock'), 'w', encoding='utf-8') as f:
            f.write('http://forgeband.localhost:1/\n%s\nx' % REPO)
        with open(os.path.join(self.local, 'panel.lock'), 'a+', encoding='utf-8') as lock:
            self.assertIsNone(panel.running(lock))
            self.assertEqual(self.said(), [''])      # at once, not only when the new one is ready
        self.assertNotIn(':1/', self.start()[0])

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
        self.assertNotEqual(self.start()[1], pid)      # at once, while the first is still going away
        self.assertTrue(self.gone(pid))

    def test_many_at_once_are_one(self):
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            said = set(pool.map(lambda _: self.a.run('panel', '--start'), range(6)))
        self.assertEqual(len(said), 1)
        self.assertEqual(said, {self.start()[0] + '\n'})

    def test_one_that_hangs_is_named(self):
        _, pid = self.start()
        self.other(self.said()[2])
        os.kill(pid, signal.SIGSTOP)
        slow = iter([0, 0, 10, 40])
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(panel.time, 'monotonic', lambda: next(slow, 40)), \
                mock.patch.object(panel.http.client.HTTPConnection, 'getresponse',
                                  side_effect=TimeoutError), self.assertRaises(SystemExit) as e:
            panel.start()
        self.assertIn('不肯退出', str(e.exception))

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

    def test_another_picture_needs_another_id(self):
        """Change both here together: with the id of before, notifications keep the picture of before."""
        with open(os.path.join(base.HERE, 'icon.icns'), 'rb') as f:
            picture = hashlib.sha256(f.read()).hexdigest()[:12]
        self.assertEqual((_notice.APP['CFBundleIdentifier'], picture),
                         ('local.forgeband.app', '4f690b0dca37'))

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
