"""The dashboard: only from this computer, always plain text, and never more than it knows."""
import concurrent.futures
import http.client
import json
import os
import re
import shutil
import subprocess
import unittest
import urllib.parse
from unittest import mock

from util import REPO, START, Case, until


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

    def look(self, status=200, **what):
        got = self.ask('/look?' + urllib.parse.urlencode(dict({'project': self.project}, **what)))
        self.assertEqual(got[0], status)
        return json.loads(got[2])


class Looking(Panel):
    def test_only_this_computer_may_ask(self):
        self.open()
        self.assertEqual(self.ask('/')[0], 200)
        self.assertEqual(self.ask(Host='evil.example')[0], 403)
        self.assertEqual(self.ask(Host='evil.example:%d' % self.port)[0], 403)
        self.assertEqual(self.ask(Origin='http://evil.example')[0], 403)
        self.assertEqual(self.ask(Origin='null')[0], 403)
        for name in ('forgeband.localhost', '127.0.0.1', 'localhost'):
            here = '%s:%d' % (name, self.port)
            self.assertEqual(self.ask(Host=here, Origin='http://' + here)[0], 200, name)
            self.assertEqual(self.ask(Host=here + '0')[0], 403, name)
        for name in ('evil.localhost', 'forgeband.localhost.evil.example', 'forgeband.example'):
            self.assertEqual(self.ask(Host='%s:%d' % (name, self.port))[0], 403, name)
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

    def test_what_is_noted_down_is_sorted_by_whether_it_is_done(self):
        for kind, title in (('待办', '修门铃'), ('功能', '加灯'), ('功能', '加窗'), ('决定', '用蓝色'),
                            ('路线图', '明年搬家'), ('待办', '旧写法')):
            self.a.run('item', 'add', kind, title, *['--user'] * (kind == '决定'))
        self.a.run('item', 'close', '2', '装好了')
        self.at(START + 9)
        self.a.run('item', 'close', '1', '修好了')
        self.a.run('item', 'replace', '6', '新写法')
        self.a.run('item', 'add', '待办', '擦窗')
        self.a.run('item', 'add', '待办', '换门', '--user')
        for n in ('8', '9'):
            self.a.run('item', 'fixed', n, '做了')
        self.open()
        kept = self.project_data()['kept']
        self.assertEqual([(i['id'], i['title'], i['wait']) for i in kept.pop('等确认')], [
            (9, '换门', '等你确认'), (8, '擦窗', '等 %s 确认' % self.a.name)])      # neither to do nor done
        kept = {k: [i['title'] for i in v] for k, v in kept.items()}
        self.assertEqual(kept.pop('进行中'), [])
        self.assertEqual(list(kept), ['TODO', 'Done', 'Requirements'])      # in this order
        self.assertEqual(kept, {'Requirements': ['用蓝色'], 'TODO': ['新写法', '明年搬家', '加窗'],
                                'Done': ['修门铃', '加灯']})      # rewritten is not done
        db = self.db()
        db.executemany("INSERT INTO items (kind, title, state, created) VALUES (?, ?, 'open', 1)", [
            ('todo', '第 %d 件' % n) for n in range(80)])
        db.close()
        self.assertEqual(len(self.project_data()['kept']['TODO']), 83)      # the page counts them

    def test_one_that_was_noted_down_in_full(self):
        self.a.run('task', 'add', '画图')
        self.a.run('item', 'add', '决定', '用蓝色', '--body', '和海一样', '--task', 1, '--user')
        self.a.run('item', 'add', '待办', '擦窗')
        self.open()
        i = self.look(item=1)
        self.assertEqual([i[k] for k in ('title', 'body', 'kind', 'stand', 'who', 'user', 'closed', 'says')], [
            '用蓝色', '和海一样', '决定', '定下来的，一直有效', self.a.name, True, None, []])
        self.assertEqual(i['task']['title'], '画图')
        i = self.look(item=2)
        self.assertEqual([i['stand'], i['task'], i['user'], i['mood']], ['还没做', None, False, 'note'])
        self.a.run('item', 'fixed', 2, '擦好了')
        i = self.look(item=2)
        self.assertEqual([i['stand'], i['mood']], ['等 %s 确认' % self.a.name, 'wait'])
        self.assertIn('擦好了', i['says'][0]['body'])
        self.a.run('item', 'close', 2, '真的好了')
        i = self.look(item=2)
        self.assertEqual([i['stand'], i['mood'], bool(i['closed'])], ['做完了', 'ok', True])
        self.assertEqual(self.ask('/look?' + urllib.parse.urlencode({
            'project': self.project, 'item': 77}))[0], 404)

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
        steps = self.project_data()['steps']      # of each task only the last
        self.assertEqual([(s['title'], s['what']) for s in steps], [('画图', '做完了')])
        story = self.look(task=1)['story']
        self.assertEqual([(s['what'], s['who']) for s in story], [
            ('接了这个任务', self.a.name), ('交付审查', self.a.name), ('审查通过', b.name),
            ('做完了', self.a.name)])
        self.assertEqual(story[-1]['body'], '图画好了')

    def test_who_waits_for_whom(self):
        b = self.chat('chatgpt-1').join('--role', '审查')
        self.a.run('task', 'add', '日历')
        self.a.run('task', 'claim', 1)
        self.a.run('task', 'add', '月份切换', '--parent', 1)
        self.open()
        now = lambda n=0: [self.project_data()['tasks'][n][k] for k in ('owner', 'mood', 'waits')]
        self.assertEqual([now(), now(1)], [[self.a.name, 'busy', []], [None, 'open', []]])
        self.a.run('task', 'claim', 2)
        self.a.run('deliver', 2, '--commit', 'HEAD')
        self.assertEqual(now(1), [self.a.name, 'wait', [b.name]])
        b.run('review', 2, '--commit', self.first, '--change', '--issue', '挡住：滑不动')
        self.assertEqual(now(1), [self.a.name, 'fix', []])
        self.git('commit', '-q', '--allow-empty', '-m', 'again')
        self.a.run('inbox')
        self.a.run('deliver', 2, '--commit', 'HEAD')      # the issue waits for whoever raised it
        self.assertEqual(now(1), [self.a.name, 'wait', [b.name]])
        self.a.run('deliver', 1, '--commit', 'HEAD')
        self.assertEqual(self.project_data()['tasks'][0]['stand'], '等子任务')
        whole, part = self.look(task=1), self.look(task=2)
        self.assertEqual([(n['title'], n['whole']) for n in whole['near']], [('月份切换', False)])
        self.assertEqual([(n['title'], n['whole']) for n in part['near']], [('日历', True)])
        self.assertEqual([(i['title'], i['who']) for i in part['issues']], [('滑不动', b.name)])

    def test_details_only_of_what_is_there(self):
        self.a.run('task', 'add', '画图', '--body', '<b>要快</b>')
        self.open()
        self.assertEqual(self.look(task=1)['body'], '<b>要快</b>')
        self.look(404, task=9)
        self.look(404, agent=9)
        self.look(404)
        self.look(400, task='x')
        self.look(400, project='/etc', task=1)
        self.assertEqual(self.ask('/look?task=1', Host='evil.example')[0], 403)

    def test_role_and_model_can_change(self):
        path = os.path.join(self.home, '.claude', 'projects', 'p', 'claude-1.jsonl')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        def runs(model, effort):
            with open(path, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'type': 'assistant', 'effort': effort, 'message': {
                    'model': model, 'usage': {'input_tokens': 9}}}) + '\n')
        runs('big-1', 'high')
        self.a.run('state')
        self.a.run('state')
        runs('big-1', 'low')
        self.a.run('inbox')
        self.a.run('role', '审查')
        self.open()
        self.assertEqual([c['body'] for c in self.look(agent=1)['changes']],
                         ['担任角色：审查', '换成 big-1 · low（原来 big-1 · high）'])
        self.assertEqual(self.project_data()['agents'][0]['about']['effort'], 'low')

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
        x.run('end')
        y.run('inbox')
        before = len(self.woken())
        self.open()
        until(lambda: self.one('SELECT count(*) FROM listeners WHERE agent = 0')[0])
        out = y.run('send', '--to', x.name, '来一下')
        self.assertNotIn('收不到信', out)
        until(lambda: len(self.woken()) > before, 25)


class InHand(Panel):
    """What each AI is doing: only what was noted down, and in whose words."""

    def hands(self, who):
        a = [a for a in self.project_data()['agents'] if a['name'] == who.name][0]
        return [(x['do'], x['text'], x['who'], x['task'], bool(x['at'])) for x in a['hands']]

    def test_from_a_task_to_its_review(self):
        b = self.chat('chatgpt-1').join('--role', '审查')
        self.open()
        self.assertEqual([self.hands(self.a), self.hands(b)], [[], []])
        self.a.run('task', 'add', '日历')
        self.a.run('task', 'claim', 1)
        self.assertEqual(self.hands(self.a), [('在做', '日历', None, 1, True)])
        self.a.run('deliver', 1, '--commit', 'HEAD', '--to', b.name)
        self.assertEqual(self.hands(self.a), [])      # it is the other one's turn
        self.assertEqual(self.hands(b), [('等它审', '日历', self.a.name, 1, False)])
        b.run('inbox')
        self.assertEqual(self.hands(b), [('在审', '日历', self.a.name, 1, True)])
        b.run('end')      # it says itself that it stopped, so it is not at it
        self.assertEqual(self.hands(b), [('看了，没审完', '日历', self.a.name, 1, True)])
        b.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：少了一月')
        self.assertEqual(self.hands(b), [])
        self.assertEqual(self.hands(self.a), [('等它改', '日历', b.name, 1, False)])

    def test_letters_the_last_it_took_up_first(self):
        b = self.chat('chatgpt-1').join('--role', '审查')
        self.a.run('task', 'add', '日历')
        self.a.run('send', '--to', b.name, '--task', 1, '先找问题\n第二行')
        self.a.run('send', '--to', b.name, '--info', '只是知会')
        self.open()
        self.assertEqual(self.hands(b), [('来信，还没看', '先找问题 第二行', self.a.name, 1, False)])
        b.run('inbox')
        self.later(60)
        self.a.run('send', '--to', b.name, '再看一眼颜色')
        b.run('inbox')
        self.a.run('send', '--to', b.name, '还没看的')
        self.assertEqual([x[:2] + x[4:] for x in self.hands(b)], [
            ('在办来信', '再看一眼颜色', True), ('在办来信', '先找问题 第二行', True),
            ('来信，还没看', '还没看的', False)])
        last = self.db().execute("SELECT id FROM messages WHERE body = '再看一眼颜色'").fetchone()[0]
        b.run('done', last)
        self.assertEqual([x[1] for x in self.hands(b)], ['先找问题 第二行', '还没看的'])

    def test_the_word_of_the_user(self):
        self.open()
        key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]
        do = lambda do, to, body='': self.ask('/do', 'POST', json.dumps(
            {'do': do, 'body': body, 'to': to}).encode(), X_Band=key)
        for body in ('换成红色', '换成蓝色'):
            do('send', [{'project': self.project, 'agents': [1]}], body)
        self.assertEqual([x[1] for x in self.hands(self.a)], ['换成红色', '换成蓝色'])
        red = [m['id'] for m in self.look(agent=1)['talk'] if m['body'] == '换成红色']
        do('unsend', {'project': self.project, 'agents': [1], 'letter': red[0]})      # taken back
        self.assertEqual(self.hands(self.a), [('你的话，还没看', '换成蓝色', '你', None, False)])
        self.a.run('inbox')
        self.assertEqual(self.hands(self.a), [('在回你的话', '换成蓝色', '你', None, True)])


class Naming(Panel):
    """The user gives the chats names of their own."""
    def setUp(self):
        super().setUp()
        self.b = self.chat('acme-1').join('--role', '审查')
        self.open()
        page = self.ask('/')[2]
        self.key = re.search(r'"X-Band": "([^"]+)"', page).group(1)

    def do(self, do, body='', **to):
        r = self.ask('/do', 'POST', json.dumps({'do': do, 'to': to, 'body': body}).encode(),
                     X_Band=self.key)
        return json.loads(r[2])

    def call(self, i, name):
        """Number 1 is self.a, 2 is self.b. Returns what the page says if it did not work."""
        out = self.do('name', name, project=self.project, agents=[i])
        return out.get('error') or '、'.join(out['bad'])

    def names(self):
        return [r[0] for r in self.db().execute('SELECT name FROM agents ORDER BY id')]

    def test_everybody_sees_the_new_name(self):
        self.a.run('task', 'add', '活')
        self.a.run('task', 'claim', 1)
        old = self.a.name
        self.assertEqual(self.call(1, '小锤'), '')
        self.assertIn('小锤', [p['name'] for p in self.project_data()['agents']])
        self.assertEqual(self.project_data()['tasks'][0]['owner'], '小锤')
        self.assertIn('你是 小锤', self.a.run('state'))
        self.assertIn('把 %s 改名为 小锤' % old, self.b.run('state'))
        self.b.run('send', '--to', '小锤', '新名字的信')
        self.b.run('send', '--to', old, '旧名字的信')      # it still remembers that one
        letters = self.a.run('inbox')
        self.assertIn('新名字的信', letters)
        self.assertIn('旧名字的信', letters)

    def test_no_two_have_the_same_name(self):
        self.assertEqual(self.call(1, 'Hammer'), '')
        before = self.names()
        for name in ('Hammer', 'hammer', 'ＨＡＭＭＥＲ', ' Hammer ', self.a.name, self.a.name.upper()):
            self.assertIn('重名了', self.call(2, name))      # also what it was called before
        self.assertEqual(self.names(), before)
        self.b.run('leave', '走了')
        gone = self.b.name
        self.chat('claude-3').join()
        self.assertIn('重名了', self.call(3, gone))      # and who left: its letters are still there
        self.assertEqual(len(set(n.casefold() for n in self.names())), 3)

    def test_a_project_is_called_what_the_user_likes(self):
        def say(name, project=self.project):
            out = self.do('name', name, project=project)
            return out.get('error') or '、'.join(out['bad'])
        there = self.project + '-2'
        subprocess.run(['git', 'init', '-q', there], check=True)
        self.chat('claude-9').run('-C', there, 'join')
        shown = lambda: {p['path']: p['name'] for p in json.loads(self.ask()[2])['projects']}
        one, two = (os.path.basename(p) for p in (self.project, there))
        self.assertEqual(shown(), {self.project: one, there: two})
        self.assertEqual(say(' 分账  App '), '')
        self.assertEqual(shown(), {self.project: '分账 App', there: two})
        self.assertIn('项目 ' + one, self.a.run('state'))      # agents go by the folder
        for name in ('分账 app', '分账　ＡＰＰ', one.upper()):      # the last is free: it is shown nowhere
            self.assertEqual('重名了' in say(name, there), name != one.upper(), name)
        self.assertIn('重名了', say(''))      # its own folder's name went to the other one meanwhile
        self.assertEqual(say('', there), '')
        self.assertIn('重名了', say(two))
        self.assertIn('最多 24', say('x' * 25))
        for name in ('a\u202eb', 'a\x00b'):
            self.assertIn('看不见的字', say(name), repr(name))
        self.assertEqual(shown(), {self.project: '分账 App', there: two})
        self.assertEqual(self.do('send', '来', project=self.project)['done'], ['分账 App'])
        self.assertEqual(say(''), '')
        self.assertEqual(shown(), {self.project: one, there: two})
        self.assertIn('看不懂', json.loads(self.ask('/do', 'POST', json.dumps(
            {'do': 'name', 'to': [], 'body': ''}).encode(), X_Band=self.key)[2])['error'])

    def test_two_at_once_and_the_same_name(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            said = list(pool.map(lambda n: self.do('name', '同名', project=self.project,
                                                   agents=[n % 2 + 1]), range(16)))
        self.assertEqual(self.names().count('同名'), 1)
        self.assertEqual(sum('重名了' in ''.join(s['bad']) for s in said), 8)

    def test_a_new_chat_never_gets_a_name_that_was_used(self):
        from forgeband import people
        db, first = self.db(), 'acme-old-name'
        db.execute("INSERT INTO meta VALUES ('was-' || ?, '1')", (first,))
        with mock.patch.object(people, 'name_for', lambda p, s, k: [first, 'acme-new-name'][k]):
            i = people.add_agent(db, 'acme', 'generic', None, 'x', '1234', None, None)
        self.assertEqual(people.name_of(db, i), 'acme-new-name')
        db.close()

    def test_back_to_its_own_old_name(self):
        old = self.a.name
        for name in ('甲', '乙', '甲', old, old):
            self.assertEqual(self.call(1, name), '')
        self.assertEqual(self.names()[0], old)
        for name in ('甲', '乙', old):
            self.b.run('send', '--to', name, '给你的')
        self.assertEqual(self.a.run('inbox').count('给你的'), 3)

    def test_what_is_no_name(self):
        before = self.names()
        for name in ('', '  ', '1', '-x', '_x', 'a b', "a'b", 'a;b', 'a\nb', '$(x)', '角色:审查', 'x' * 25,
                     'all', 'ALL', '全部', '用户', '工具', 'claude', 'ChatGPT', 'a\u200bb', 'a\u202eb'):
            self.assertTrue(self.call(1, name), repr(name))
        self.assertEqual(self.names(), before)
        for to in ({'agents': [1]}, {},
                   {'project': self.project, 'agents': [1, 2]}, {'project': self.project, 'agents': []}):      # of whom?
            self.assertIn('看不懂', self.do('name', '甲', **to)['error'])
        self.assertIn('没有', self.do('name', '甲', project=self.project, agents=[99])['error'])
        self.assertEqual(self.names(), before)

    def test_a_chat_the_tool_cannot_recognise(self):
        """It says its first name with every command, for ever."""
        out = subprocess.run(self.b.argv('join', '--new', 'other'), env=self.env, cwd=self.project,
                             stdout=subprocess.PIPE).stdout.decode()
        as_name = re.search(r'--as (\S+)', out).group(1)
        i = self.one('SELECT max(id) FROM agents')[0]
        self.assertEqual(self.do('name', '老王', project=self.project, agents=[i])['bad'], [])

        def run(name):
            return subprocess.run(self.b.argv('--as', name, 'inbox'), env=self.env,
                                  cwd=self.project, stdout=subprocess.PIPE)
        self.assertIn('你是 老王', run(as_name).stdout.decode())
        self.assertIn('你是 老王', run('老王-' + as_name[-4:]).stdout.decode())
        self.assertEqual(run('老王-' + '%04d' % ((int(as_name[-4:]) + 1) % 10000)).returncode, 2)

    def test_letters_go_to_the_number_the_page_shows(self):
        self.call(1, '甲')
        self.do('send', '给它一个', project=self.project, agents=[1])
        self.assertIn('给它一个', self.a.run('inbox'))
        self.assertNotIn('给它一个', self.b.run('inbox'))
        self.assertIn('看不懂', self.do('stop', agents=[1])['error'])      # number 1 of every project
        self.assertEqual(self.one('SELECT count(*) FROM agents WHERE paused')[0], 0)

    def test_a_talk_with_one_of_them(self):
        """The answer is nobody's letter: it wakes no one, and only this page shows it."""
        self.do('send', '做到哪了？', project=self.project, agents=[1])
        i = self.one("SELECT id FROM messages WHERE kind = 'user'")[0]
        self.assertIn('band send --re %d' % i, self.a.run('inbox'))
        self.assertIn('用户在面板上看得到', self.a.run('send', '--re', i, '快好了'))
        self.assertEqual([(m['body'], m['mine'], m['state']) for m in self.look(agent=1)['talk']],
                         [('做到哪了？', False, '它说办完了'), ('快好了', True, '')])
        self.assertEqual(self.look(agent=2)['talk'], [])
        self.assertEqual([a['said'] for a in self.project_data()['agents']], [i + 1, 0])
        self.assertNotIn('快好了', self.b.run('inbox'))
        self.assertNotIn('快好了', self.a.run('inbox'))
        self.b.run('send', '--to', self.a.name, '同伴的信')      # no part of the talk
        self.a.run('inbox')
        self.a.run('send', '--re', i + 2, '回同伴')
        self.assertEqual(len(self.look(agent=1)['talk']), 2)
        self.assertIn('回同伴', self.b.run('inbox'))

    def test_what_it_has_not_seen_can_be_taken_back(self):
        talk = lambda n=1: [(m['body'], m['state'], m['unseen']) for m in self.look(agent=n)['talk']]
        last = lambda: self.one('SELECT max(id) FROM messages')[0]
        back = lambda n, *who: self.do('unsend', project=self.project, agents=[*who], letter=n)
        self.do('send', '删掉旧图', project=self.project, agents=[1])
        self.assertEqual(talk(), [('删掉旧图', '还没看', True)])
        self.assertIn('撤不了', back(last(), 2)['bad'][0])      # it went to the other one
        self.assertEqual(back(last(), 1), {'done': ['project'], 'bad': []})
        self.assertEqual(talk(), [('删掉旧图', '撤回了', False)])
        self.assertEqual(self.project_data()['sent'][0]['to'][0]['state'], '撤回了')
        self.assertEqual(self.project_data()['agents'][0]['unread'], 0)
        self.assertNotIn('删掉旧图', self.a.run('inbox'))
        self.assertIn('撤不了', back(last(), 1)['bad'][0])

        self.do('send', '画新图', project=self.project, agents=[1])
        self.assertIn('画新图', self.a.run('inbox'))      # before the page was drawn again
        self.assertIn('撤不了', back(last(), 1)['bad'][0])
        self.assertEqual(talk()[-1], ('画新图', '看到了', False))

        self.do('send', '都停一下', project=self.project)      # to all: each has its own copy
        self.assertEqual([talk()[-1], talk(2)[-1]], [('都停一下', '还没看', True)] * 2)
        self.assertIn('都停一下', self.a.run('inbox'))
        self.assertIn('撤不了', back(last(), 1)['bad'][0])
        self.assertEqual(back(last(), 2)['bad'], [])
        self.assertEqual([talk()[-1], talk(2)[-1]], [('都停一下', '看到了', False), ('都停一下', '撤回了', False)])
        self.assertNotIn('都停一下', self.b.run('inbox'))
        self.assertEqual([t['state'] for t in self.project_data()['sent'][0]['to']], ['看到了', '撤回了'])
        for bad in ({'letter': 1}, {'agents': [1]}, {'agents': [1, 2], 'letter': 1},
                    {'agents': [1], 'letter': '1'}, {'agents': [1], 'letter': 2 ** 70}):
            self.assertIn('看不懂', self.do('unsend', project=self.project, **bad)['error'])

    def test_true_is_not_number_one(self):
        self.do('send', '别走', project=self.project, agents=[1])
        n = self.one('SELECT max(id) FROM messages')[0]
        for do, to in (('send', {'agents': [True]}), ('stop', {'agents': [True]}), ('stop', {'agents': [1.0]}),
                       ('name', {'agents': [True]}), ('unsend', {'agents': [True], 'letter': n}),
                       ('unsend', {'agents': [1], 'letter': True}), ('board', {'remark': True, 'state': 'yes'}),
                       ('ask', {'ask': True, 'state': 'yes'})):
            self.assertIn('看不懂', self.do(do, '甲', **dict(to, project=self.project)).get('error', ''), (do, to))
        self.assertEqual([self.one('SELECT max(id) FROM messages')[0], self.names()[0]], [n, self.a.name])

    def test_what_was_taken_back_stays_so_for_a_successor(self):
        for text in ('第一句', '第二句'):
            self.do('send', text, project=self.project, agents=[1])
        first = self.one("SELECT min(id) FROM messages WHERE kind = 'user'")[0]
        self.do('unsend', project=self.project, agents=[1], letter=first)
        self.a.run('leave', '换人')
        c = self.chat('acme-3')
        c.run('join', '--takeover', self.a.name)
        now = [(m['id'], m['unseen']) for m in self.look(agent=3)['talk']]
        self.assertEqual(now, [(first + 1, True)])
        self.assertIn('撤不了', self.do('unsend', project=self.project, agents=[1], letter=first + 1).get(
            'bad', ['撤不了'])[0])      # that one is gone
        self.assertEqual(self.do('unsend', project=self.project, agents=[3], letter=first + 1)['bad'], [])
        self.assertNotIn('第', self.one("SELECT group_concat(body) FROM mailbox WHERE fresh AND kind = "
                                       "'user'")[0] or '')

    def test_taken_back_from_one_and_handed_on_by_the_other(self):
        """Both had a copy, and one goes on for the other. It is gone only if both were taken back;
        and no copy can be taken back any more once one of them was read."""
        def send(*cases):
            for case in cases:
                self.do('send', '第%s句' % '和'.join(case), project=self.project, agents=pair)
                n = self.one('SELECT max(id) FROM messages')[0]
                for who, how in zip(pair, case):
                    if how == '撤':
                        self.assertEqual(self.do('unsend', project=self.project, agents=[who],
                                                 letter=n)['bad'], [])

        def after(cases):
            a.run('join', '--takeover', b.name)
            got = {m['body'][1:-1]: (m['state'], m['unseen']) for m in self.look(agent=pair[0])['talk']}
            self.assertEqual(got, {'和'.join(c): x for c, x in cases.items()})
            out = a.run('inbox')
            for case in cases:
                self.assertEqual('第%s句' % '和'.join(case) in out, case != ('撤', '撤'), case)

        a, b, pair = self.a, self.b, [1, 2]      # the one who goes on never looked
        send(('没读', '读'), ('撤', '读'))
        b.run('inbox')
        send(('没读', '没读'), ('没读', '撤'), ('撤', '没读'), ('撤', '撤'))
        b.run('leave', '做到一半')
        after({('没读', '读'): ('还没看', False), ('撤', '读'): ('还没看', False),
               ('没读', '没读'): ('还没看', True), ('没读', '撤'): ('还没看', True),
               ('撤', '没读'): ('还没看', True), ('撤', '撤'): ('撤回了', False)})
        a, b, pair = self.chat('acme-5').join(), self.chat('acme-6').join(), [3, 4]
        send(('读', '读'))
        b.run('inbox')
        send(('读', '没读'), ('读', '撤'))
        a.run('inbox')
        b.run('leave', '做到一半')
        after({c: ('看到了', False) for c in (('读', '读'), ('读', '没读'), ('读', '撤'))})

    def test_what_goes_from_hand_to_hand_was_not_taken_back(self):
        self.do('send', '画图', project=self.project)
        n = self.one('SELECT max(id) FROM messages')[0]
        self.do('unsend', project=self.project, agents=[1], letter=n)
        told = lambda: [t['state'] for t in self.project_data()['sent'][0]['to']]
        self.assertEqual(told(), ['撤回了', '还没看'])
        self.b.run('leave', '换人')
        self.a.run('join', '--takeover', self.b.name)      # for whom it still has to be done
        self.assertEqual(told(), ['还没看', '不用了'])
        self.a.run('leave', '换人')      # it never looked
        c = self.chat('acme-7')
        c.run('join', '--takeover', self.a.name)
        self.assertEqual(told(), ['不用了', '不用了', '还没看'])
        self.assertIn('画图', c.run('inbox'))

    def test_what_the_one_before_it_read_is_not_taken_back(self):
        """It may be half done, and only the letter tells the successor to go on with it."""
        self.do('send', '换掉旧图', project=self.project, agents=[1])
        n = self.one('SELECT max(id) FROM messages')[0]
        self.a.run('inbox')
        self.a.run('leave', '做到一半')
        c = self.chat('acme-3')
        c.run('join', '--takeover', self.a.name)
        self.assertEqual([m['unseen'] for m in self.look(agent=3)['talk']], [False])
        self.assertIn('撤不了', self.do('unsend', project=self.project, agents=[3], letter=n)['bad'][0])
        self.assertIn('换掉旧图', c.run('inbox'))

    def test_the_tool_wants_no_answer(self):
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', 'HEAD')
        self.b.run('inbox')
        i = self.one("SELECT max(id) FROM messages WHERE sender IS NULL AND kind != 'user'")[0]
        self.assertIn('不用回', self.b.run('send', '--re', i, '好', code=2))
        self.assertEqual(self.look(agent=2)['talk'], [])

    def test_several_at_once_and_nobody_else(self):
        c, other = self.chat('acme-2').join(), self.folder('other')
        self.git('init', '-q', cwd=other)
        self.a.run('join', cwd=other)
        self.b.run('join', cwd=other)
        def send(*to):
            return json.loads(self.ask('/do', 'POST', json.dumps(
                {'do': 'send', 'to': to, 'body': '看一下'}).encode(), X_Band=self.key)[2])
        self.assertIn('看不懂', send({'project': self.project, 'agents': [1, 3]},
                                  {'project': other, 'agents': [2]})['error'])
        for name, to in (('project', {'project': self.project, 'agents': [1, 3]}),
                         ('other', {'project': other, 'agents': [2]})):
            self.assertEqual(send(to), {'done': [name], 'bad': []})
        got = [(chat.name, folder) for folder in (self.project, other)
               for chat in (self.a, self.b, c) if (chat, folder) != (c, other)
               and '看一下' in chat.run('inbox', cwd=folder)]
        self.assertEqual([len(got), got[:2]], [3, [(self.a.name, self.project),
                                                   (c.name, self.project)]])
        self.assertEqual(self.one("SELECT count(*) FROM messages WHERE kind = 'user'")[0], 1)
        c.run('leave', '走了')
        self.assertIn('不在了', send({'project': self.project, 'agents': [1, 3]})['bad'][0])
        self.assertIn('没有', send({'project': self.project, 'agents': [3]})['error'])
        self.assertIn('没有', send({'project': self.project, 'agents': []})['error'])

    def test_what_it_uses_goes_by_the_new_name(self):
        self.a.run('device', 'claim', '应用:Foo', '--for', '试')
        self.call(1, '甲')
        self.assertEqual(json.loads(self.ask()[2])['uses'][0]['agent'], '甲')
        self.assertIn('放掉了', self.a.run('device', 'release'))


if __name__ == '__main__':
    unittest.main()
