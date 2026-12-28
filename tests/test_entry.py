"""One path for good: a new version takes the place of the old one, and nobody is told a new path."""
import os
import re
import shutil
import subprocess
import unittest

from util import REPO, Case

NEXT = '99.0.0'


class Entry(Case):
    def setUp(self):
        super().setUp()
        self.place = self.folder('maker/.local')
        self.one, self.two = (self.copy(n) for n in ('aaaaaaa', 'bbbbbbb'))
        with open(os.path.join(self.two, 'forgeband', 'base.py'), encoding='utf-8') as f:
            text = f.read()
        with open(os.path.join(self.two, 'forgeband', 'base.py'), 'w', encoding='utf-8') as f:
            f.write(re.sub("VERSION = '[^']+'", "VERSION = '%s'" % NEXT, text))
        self.fixed = os.path.join(self.place, 'current')

    def copy(self, name):
        to = os.path.join(self.place, 'versions', name)
        shutil.copytree(self.tool, to)
        return to

    def point(self, name):
        """As the README says."""
        with open(os.path.join(REPO, 'README.md'), encoding='utf-8') as f:
            line = next(x for x in f if x.startswith('ln -s versions/'))
        subprocess.run(['/bin/zsh', '-c', line.replace('<版本>', name)], check=True,
                       cwd=os.path.dirname(self.place))

    def test_a_new_version_needs_no_new_path(self):
        a = self.chat('claude-1')
        self.tool = self.one
        self.assertIn(self.one + '/band', a.join('--role', '开发').run('state'))      # no fixed one yet
        self.point('aaaaaaa')
        self.tool = self.fixed
        out = a.run('state')
        self.assertIn(self.fixed + '/band', out)
        self.assertNotIn('/versions/', out)
        self.point('bbbbbbb')
        self.assertIn('规则有新版 %s' % NEXT, a.run('state'))
        self.assertIn('规则 ' + NEXT, a.run('rules'))
        self.assertNotIn('规则有新版', a.run('state'))
        self.tool = self.one      # whoever still runs the old copy is led to the one in use
        self.assertIn(self.fixed + '/band', a.run('state'))
        self.point('aaaaaaa')      # and back again
        self.tool = self.fixed
        self.assertNotIn(NEXT, a.run('rules'))

    def test_somebody_elses_folder_of_that_name_is_not_it(self):
        self.assertNotIn('current', self.chat('claude-1').join().run('state'))
        os.makedirs(self.fixed)      # empty: something went wrong there
        self.tool = self.one
        self.assertIn(self.one + '/band', self.chat('claude-1').run('state'))



if __name__ == '__main__':
    unittest.main()
