"""A word on the Mac's screen when something waits for the user: once for each, and never by a test."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from util import START, Case, until
import test_panel
from forgeband import base, device, panel
from forgeband.adapters import _notice

GOT = '#!/bin/sh\nprintf "%s\\037" "$@" >> "$0.got"\nprintf "\\036" >> "$0.got"\n'


class Told(Case):
    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.tmp, 'notice')
        with open(self.fake, 'w', encoding='utf-8') as f:
            f.write(GOT)
        os.chmod(self.fake, 0o700)
        some = mock.patch.dict(os.environ, BAND_LOCAL=self.folder('local'), BAND_NOTICE=self.fake,
                               BAND_CLOCK=self.clock)
        some.start()
        self.addCleanup(some.stop)

    def got(self):
        """What was shown since the last look, a list of [title, how many, words, address]."""
        try:
            with open(self.fake + '.got', encoding='utf-8') as f:
                said = f.read()
            os.remove(self.fake + '.got')
        except OSError:
            return []
        return [x.split('\x1f')[:-1] for x in said.split('\x1e')[:-1]]

    def tell(self, *needs, root='/p', name='花园日记'):
        _notice.tell({root: (name, 'http://x.test/#' + root, list(needs))})
        return self.got()

    def test_each_is_told_once(self):
        a, b, c = ('a', '点一下 甲'), ('b', '定一下 乙'), ('c', '看一下 丙：停下 1 小时了')
        self.assertEqual(self.tell(a), [['花园日记', '', '点一下 甲', 'http://x.test/#/p']])
        self.assertEqual(self.tell(a), [])
        self.assertEqual(self.tell(a, b, c, ('d', '丁')), [      # several at a time are one
            ['花园日记', '3 件事要你管', '定一下 乙\n看一下 丙：停下 1 小时了', 'http://x.test/#/p']])
        self.at(START + 86400)      # the computer slept, or the page was closed in between
        self.assertEqual(self.tell(a, b, ('c', '看一下 丙：停下 1 天了')), [])

    def test_what_comes_back(self):
        """Something that comes and goes is no news each time; what was gone for long is."""
        need = ('a', '点一下 甲')
        self.assertEqual(len(self.tell(need)), 1)
        for later, times in ((60, 0), (3000, 0), (6700, 1), (4900, 0)):      # put back at last
            self.tell()
            self.at(START + later)
            self.assertEqual(len(self.tell(need)), times, later)

    def test_projects_apart(self):
        need = ('a', '点一下 甲')
        self.assertEqual(len(self.tell(need)), 1)
        self.assertEqual([x[0] for x in self.tell(need, root='/q', name='天气')], ['天气'])
        self.assertEqual(self.tell(need), [])      # and one that could not be read stays as it was

    def test_one_that_cannot_be_shown_is_no_reason_to_stop(self):
        os.chmod(self.fake, 0o600)
        self.assertEqual(self.tell(('a', '甲')), [])
        os.chmod(self.fake, 0o700)
        self.assertEqual((self.tell(('a', '甲')), len(self.tell(('a', '甲'), ('b', '乙')))), ([], 1))
        for broken in ('{"/p": ', ''):
            with open(os.path.join(base.local(), 'notices.json'), 'w') as f:
                f.write(broken)
            self.assertEqual(len(self.tell(('a', '甲'))), 1)

    def test_words_stay_words(self):
        """They come from the AIs, and go into a file, never into a command or the script."""
        odd = '"; rm -rf ~ $(date) `date` \\ \n\t多行'
        self.assertEqual(self.tell(('a', odd)), [
            ['花园日记', '', '"; rm -rf ~ $(date) `date` \\ 多行', 'http://x.test/#/p']])
        run, wrote = [], {}
        with mock.patch.dict(os.environ), mock.patch.object(_notice, 'app', lambda: '/x.app'), \
                mock.patch.object(_notice, 'run', lambda *cmd: run.append(cmd)), \
                mock.patch.object(_notice, 'write', lambda p, t: wrote.update({os.path.basename(p): t})):
            del os.environ['BAND_NOTICE']
            _notice.show('甲', [odd], 'http://x.test/')
        self.assertEqual(run, [('open', '-n', '-g', '-W', '/x.app')])      # each a new one
        self.assertEqual(wrote, {'notice.url': 'http://x.test/',
                                 'notice.txt': '甲\n\n"; rm -rf ~ $(date) `date` \\ 多行'})

    def test_what_did_not_get_out_is_not_left_for_the_next_click(self):
        with mock.patch.dict(os.environ), mock.patch.object(_notice, 'app', lambda: '/x.app'), \
                mock.patch.object(_notice, 'run', side_effect=OSError('error -600')):
            del os.environ['BAND_NOTICE']
            _notice.tell({'/p': ('甲', 'http://x.test/', [('a', '乙')])})
        self.assertEqual(sorted(os.listdir(base.local())), ['notice.url', 'notices.json'])


@unittest.skipUnless(sys.platform == 'darwin', 'only a Mac has such apps')
class App(Case):
    def test_it_is_made_once_and_again_when_it_changed(self):
        """Made for real, but never started: that would show something."""
        with mock.patch.dict(os.environ, BAND_LOCAL=self.folder('local')):
            path = _notice.app()      # to read the whole app would make the system remember it
            inside = os.path.join(path, 'Contents', 'Resources', 'Scripts', 'main.scpt')
            subprocess.run(['codesign', '--verify', path], check=True)
            script = subprocess.run(['osadecompile', inside], check=True, stdout=subprocess.PIPE)
            self.assertIn('display notification', script.stdout.decode())
            with mock.patch.object(_notice, 'run', side_effect=AssertionError('made again')):
                self.assertEqual(_notice.app(), path)
            with mock.patch.object(_notice, 'SCRIPT', 'on run\n\tbeep 0\nend run\n'):
                _notice.app()
            script = subprocess.run(['osadecompile', inside], check=True, stdout=subprocess.PIPE)
            self.assertNotIn('display', script.stdout.decode())


class Waiting(test_panel.Panel):
    def waits(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            base.known.clear()
            return panel.pending('http://x.test/')

    def test_what_the_page_says_only_the_user_can_do(self):
        name, url, needs = self.waits()[self.project]
        self.assertEqual((name, url, needs), ('project', 'http://x.test/#' + self.project, []))
        self.a.run('item', 'add', '待办', '擦窗', '--user')
        self.a.run('item', 'add', '待办', '自己的事')
        for n in ('1', '2'):
            self.a.run('item', 'fixed', n, '做了')
        (key, words), = self.waits()[self.project][2]
        self.assertEqual(words, '等你确认：#1 擦窗')
        self.a.run('item', 'bounce', '1', '还有灰')      # done once more: that is news
        self.assertEqual(self.waits()[self.project][2], [])
        self.a.run('item', 'fixed', '1', '又擦了')
        self.assertNotEqual(self.waits()[self.project][2], [(key, words)])
        self.assertEqual([w for _, w in self.waits()[self.project][2]], [words])
        self.a.run('device', 'ask', 'iPhone 99 iOS 99', '--for', '要测')
        asked = [x for x in self.waits()[self.project][2] if x[0].startswith('ask')]
        self.assertEqual(len(asked), 1)
        self.assertIn('申请用「iPhone 99 iOS 99」', asked[0][1])

    def test_how_long_it_takes_is_no_news(self):
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', '1')
        keys, words = set(), set()
        for hours in (2, 3, 30):
            self.at(START + hours * 3600)
            (key, said), = self.waits()[self.project][2]
            keys.add(key)
            words.add(said)
        self.assertEqual((len(keys), len(words)), (1, 3))


if __name__ == '__main__':
    unittest.main()
