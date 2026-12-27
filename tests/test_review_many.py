"""Several projects at once: what one click, one folder or one copy does to the others."""
import json
import os
import re
import shutil
import subprocess
import unittest

import test_many


class Clicks(test_many.Many):
    def projects(self):
        return {p['name']: p for p in json.loads(self.ask()[2])['projects']}

    def paused(self):
        return {name: bool(p['paused']) for name, p in self.projects().items()}

    def test_a_project_stopped_alone_is_not_woken_with_the_others(self):
        """The page itself says of an old project: stop it if you do not go on with it."""
        old, _ = self.another('old'), self.another('new')
        self.do('stop', project=old)
        self.do('stop')
        self.assertEqual(self.paused(), {'project': True, 'old': True, 'new': True})
        self.do('continue')
        self.assertEqual(self.paused(), {'project': False, 'old': True, 'new': False})
        self.do('continue', project=old)      # whoever asks for it gets it
        self.assertEqual(self.paused()['old'], False)

    def test_a_whole_project_is_stopped_and_goes_on_as_all_are(self):
        """Who comes later is stopped too, and who was stopped alone before stays so."""
        b = self.another('b')
        self.do('stop', project=b, agents=[1])
        self.chat('claude-2').run('join', cwd=b)
        self.do('stop', project=b)
        self.chat('claude-3').run('join', cwd=b)
        paused = lambda: [a['paused'] for a in self.projects()['b']['agents']]
        self.assertEqual(paused(), [True] * 3)
        self.assertEqual([self.projects()[n]['apart'] for n in ('project', 'b')], [False, True])
        self.do('continue', project=b, agents=[3])
        self.do('stop')
        self.assertEqual(paused(), [True] * 3)
        self.do('continue')      # not this one: it was stopped by itself
        self.assertEqual([self.paused(), paused()], [{'project': False, 'b': True}, [True] * 3])
        self.do('continue', project=b)
        self.assertEqual(paused(), [True, False, False])
        self.do('stop')
        self.do('continue')      # and that is over
        self.assertEqual(paused(), [True, False, False])

    def test_after_a_restart_every_project_keeps_its_place(self):
        """Nobody has a letter, all had work in hand: one line for them, as for letters."""
        b, names = self.another('b'), []
        for n in range(2, 5):
            chat = self.chat('claude-%d' % n)
            chat.run('join', cwd=b)
            chat.run('inbox', cwd=b)
            chat.run('task', 'add', '画图 %d' % n, cwd=b)
            chat.run('task', 'next', cwd=b)
            names += re.findall(r'^你是 ([\w-]+)', chat.run('state', cwd=b), re.M)[-1:]
        self.later(700)
        lines = [n for n in self.projects()['b']['needs'] if any(name in n for name in names)]
        self.assertEqual(len(lines), 1, lines)
        for name in names:
            self.assertIn(name, lines[0])

    def test_a_letter_that_arrived_is_no_failure(self):
        """Two copies of another project are on the list. That is said at the top of the page."""
        b, c = self.another('b'), self.another('c')
        away, copy = b + '-away', os.path.join(self.tmp, 'copy')
        shutil.copytree(b, copy)
        os.rename(b, away)
        self.a.run('state', cwd=copy)
        os.rename(away, b)
        self.assertIn('同一个团队', json.loads(self.ask()[2])['wrong'])
        self.assertEqual(self.do('send', project=c), {'done': ['c'], 'bad': []})


class Folders(test_many.Places):
    def test_here_is_never_dropped_without_a_word(self):
        """A team of several repositories, and below it something new without Git so far."""
        self.chat('claude-1').run('join', '--here', cwd=self.folder('Work'))
        new, chat = self.folder(os.path.join('Work', 'newapp')), self.chat('claude-2')
        r = subprocess.run(chat.argv('join', '--here'), cwd=new, env=chat.environ(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertTrue(r.returncode or '项目 newapp' in r.stdout.decode(), r.stdout.decode()[:300])

    def test_a_dashboard_started_in_a_copy_nobody_joined(self):
        """It may refuse or say so. But the real team goes on being woken."""
        a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join()
        copy = self.project + ' copy'
        shutil.copytree(self.project, copy)
        p = subprocess.Popen(a.argv('panel'), env=a.environ(), cwd=copy, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        self.addCleanup(p.stdout.close)
        self.addCleanup(test_many.stop, p)
        line = p.stdout.readline().decode()
        if '不许开' in line:
            self.skipTest(line)
        self.assertEqual(self.listed(), [self.project])


for made, given in ((Clicks, test_many.Many), (Folders, test_many.Places)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
