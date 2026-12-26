"""The dashboard: only from this computer, always plain text, and never more than it knows."""
import http.client
import json
import os
import re
import shutil
import unittest

from util import REPO, Case, until


class Panel(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join('--role', '开发')
        self.a.run('inbox')

    def open(self):
        p = self.a.start('panel')
        line = p.stdout.readline().decode()
        if '不许开' in line:
            self.skipTest(line)
        self.port = int(re.search(r':(\d+)/', line).group(1))
        return p

    def ask(self, path='/data', method='GET', body=None, **headers):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        c.putrequest(method, path, skip_host=True)
        c.putheader('Host', headers.pop('Host', '127.0.0.1:%d' % self.port))
        for k, v in headers.items():
            c.putheader(k.replace('_', '-'), v)
        if body is not None:
            c.putheader('Content-Length', str(len(body)))
        c.endheaders(body)
        r = c.getresponse()
        out = r.read().decode()
        c.close()
        return r.status, r, out

    def project_data(self, n=0):
        return json.loads(self.ask()[2])['projects'][n]


class Looking(Panel):
    def test_only_this_computer_may_ask(self):
        self.open()
        self.assertEqual(self.ask('/')[0], 200)
        self.assertEqual(self.ask(Host='evil.example')[0], 403)
        self.assertEqual(self.ask(Host='evil.example:%d' % self.port)[0], 403)
        self.assertEqual(self.ask(Origin='http://evil.example')[0], 403)
        self.assertEqual(self.ask(Origin='null')[0], 403)
        self.assertEqual(self.ask(Origin='http://127.0.0.1:%d' % self.port)[0], 200)
        self.assertEqual(self.ask('/../band')[0], 404)
        self.assertIn("default-src 'none'", self.ask('/')[1].getheader('Content-Security-Policy'))

    def test_what_agents_write_is_never_markup(self):
        with open(os.path.join(REPO, 'forgeband', 'panel.html'), encoding='utf-8') as f:
            page = f.read()
        for risky in ('innerHTML', 'outerHTML', 'insertAdjacent', 'document.write', 'eval('):
            self.assertNotIn(risky, page)
        self.a.run('task', 'add', '<script>alert(1)</script>')
        self.open()
        self.assertEqual(self.project_data()['tasks'][0]['title'], '<script>alert(1)</script>')
        self.assertTrue(self.ask()[1].getheader('Content-Type').startswith('application/json'))

    def test_who_does_what_and_what_the_user_must_do(self):
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', 1)
        self.open()
        p = self.project_data()
        self.assertEqual([p['needs'], p['agents'][0]['mood']], [[], 'busy'])
        self.assertEqual(p['agents'][0]['doing'][0]['title'], '画图')
        self.later(1500)
        p = self.project_data()
        self.assertEqual(p['agents'][0]['mood'], 'bad')
        self.assertIn('看一下 ' + self.a.name, p['needs'][0])
        self.a.run('wait', '跑测试', 60)
        self.later(1500)
        p = self.project_data()
        self.assertEqual([p['needs'], p['agents'][0]['words']], [[], '在等：跑测试'])

    def test_steps_name_the_task_not_its_number(self):
        b = self.chat('chatgpt-1').join('--role', '审查')
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', 'HEAD')
        self.later(60)
        b.run('review', 1, '--commit', self.first, '--ok')
        self.later(60)
        self.a.run('task', 'close', 1, '图画好了')
        self.open()
        steps = self.project_data()['steps']
        self.assertEqual([(s['title'], s['what']) for s in steps],
                         [('画图', '做完了'), ('画图', '审查通过'), ('画图', '交付审查')])
        self.assertEqual(steps[0]['more'], '图画好了')

    def test_one_broken_project_hides_no_other(self):
        self.open()
        other = os.path.join(self.tmp, 'other')
        os.makedirs(other)
        self.git('init', '-q', cwd=other)
        self.a.run('join', cwd=other)
        with open(os.path.join(other, '.forgeband', 'band.db'), 'r+b') as f:
            f.write(b'rubbish' * 2000)
        for tail in ('-wal', '-shm'):
            path = os.path.join(other, '.forgeband', 'band.db' + tail)
            if os.path.exists(path):
                os.remove(path)
        found = {p['name']: p for p in json.loads(self.ask()[2])['projects']}
        self.assertIn('broken', found['other'])
        self.assertEqual(len(found['project']['agents']), 1)
        shutil.rmtree(other)
        self.assertEqual(len(json.loads(self.ask()[2])['projects']), 1)

    def test_a_second_one_only_says_where_the_first_is(self):
        self.open()
        self.assertIn(':%d/' % self.port, self.a.run('panel'))

    def test_it_wakes_like_a_listener(self):
        """A team of sandboxed chats only: the open dashboard is what delivers."""
        x = self.chat('acme-1').join()
        y = self.chat('acme-2', ACME_SANDBOX='1').join()
        x.run('inbox')
        y.run('inbox')
        before = len(self.woken())
        self.open()
        until(lambda: self.one('SELECT count(*) FROM listeners WHERE agent = 0')[0])
        out = y.run('send', '--to', x.name, '来一下')
        self.assertNotIn('收不到信', out)
        until(lambda: len(self.woken()) > before, 25)


if __name__ == '__main__':
    unittest.main()
