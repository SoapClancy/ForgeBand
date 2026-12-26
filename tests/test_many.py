"""Several projects at once on one computer."""
import json
import os
import re
import unittest

from test_panel import Panel
from util import REPO, Case


class Places(Case):
    def inner(self, name='inner'):
        path = os.path.join(self.project, name)
        os.makedirs(path)
        self.git('init', '-q', cwd=path)
        return path

    def test_a_repository_inside_another_project_does_not_slip_into_its_team(self):
        self.chat('claude-1').join()
        inner, b = self.inner(), self.chat('claude-2')
        out = b.run('join', cwd=inner, code=2)
        self.assertIn('band join --here', out)
        self.assertIn('band -C %s join' % self.project, out)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)
        b.run('join', '--here', cwd=inner)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)
        self.assertIn('项目 inner', b.run('state', cwd=inner))
        b.run('join', cwd=inner)      # reading the rules again is no question any more

    def test_a_team_of_several_repositories(self):
        a = self.chat('claude-1').join()
        inner, b = self.inner('server'), self.chat('claude-2')
        b.run('-C', self.project, 'join')
        for chat in (a, b):
            chat.run('join', cwd=inner)      # they belong here, wherever they stand
            self.assertIn('项目 project', chat.run('state', cwd=inner))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 2)


class Many(Panel):
    """The page itself is looked at by hand; here is what it is given and what it does with a click."""

    def setUp(self):
        super().setUp()
        self.open()
        self.key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]

    def another(self, *path):
        folder = self.folder(os.path.join(*path))
        self.git('init', '-q', cwd=folder)
        self.a.run('join', cwd=folder)
        return folder

    def test_same_folder_names_are_told_apart(self):
        for path in (('one', 'app'), ('two', 'app'), ('x', 'two', 'app')):
            self.another(*path)
        projects = json.loads(self.ask()[2])['projects']
        self.assertEqual([p['name'] for p in projects],
                         ['project', 'one/app', self.tmp.split(os.sep)[-1] + '/two/app', 'x/two/app'])

    def test_a_click_for_one_project_stays_there(self):
        other = self.another('other')
        self.ask('/do', 'POST', json.dumps({'do': 'stop', 'to': {'project': other}}).encode(),
                 X_Band=self.key)
        self.assertIn('叫停', self.a.run('task', 'next', cwd=other, code=2))
        self.assertIn('没有能接的任务', self.a.run('task', 'next'))
        paused = {p['name']: p['paused'] for p in json.loads(self.ask()[2])['projects']}
        self.assertEqual(paused, {'project': False, 'other': True})

    def test_nobody_is_chosen_at_first(self):
        """Or a letter meant for one project would reach them all."""
        with open(os.path.join(REPO, 'forgeband', 'panel.html'), encoding='utf-8') as f:
            page = f.read()
        self.assertTrue(re.search(r'many \? \[\["先选发给谁", null\]', page))
        self.assertIn('$("send").disabled = !to;', page)


if __name__ == '__main__':
    unittest.main()
