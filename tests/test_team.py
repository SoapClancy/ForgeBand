"""Places, names, joining, taking over."""
import ast
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from util import REPO, Case, START

from forgeband import base, people
from forgeband.adapters import claude


class Places(Case):
    def test_worktree_uses_the_box_of_the_main_checkout(self):
        self.chat('claude-1').join()
        tree = os.path.join(self.tmp, 'tree')
        self.git('worktree', 'add', '-q', tree)
        out = self.chat('claude-2').run('join', cwd=tree)
        self.assertIn('（%s）' % self.project, out)
        self.assertFalse(os.path.exists(os.path.join(tree, '.forgeband')))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 2)

    def test_worktree_before_anyone_joined(self):
        tree = os.path.join(self.tmp, 'tree')
        self.git('worktree', 'add', '-q', tree)
        os.makedirs(os.path.join(tree, 'deep'))
        self.chat('claude-1').run('join', cwd=os.path.join(tree, 'deep'))
        self.assertTrue(os.path.isfile(os.path.join(self.project, '.forgeband', 'band.db')))
        self.assertFalse(os.path.exists(os.path.join(tree, '.forgeband')))

    def test_a_folder_that_is_no_project_gets_no_box(self):
        other = self.folder('somewhere')
        out = self.chat('chatgpt-1').run('join', cwd=other, code=2)
        self.assertIn('不是 Git 项目', out)
        self.assertEqual(os.listdir(other), [])
        self.chat('chatgpt-1').run('join', '--here', cwd=other)
        self.assertIn('.forgeband', os.listdir(other))

    def test_a_box_below_is_pointed_out_instead_of_making_a_second(self):
        self.chat('claude-1').join()
        above = self.folder('above')
        os.rename(self.project, os.path.join(above, 'inner'))
        self.git('init', '-q', cwd=above)
        out = self.chat('claude-2').run('join', cwd=above, code=2)
        self.assertIn('子文件夹里已经有团队：inner', out)
        self.assertNotIn('.forgeband', os.listdir(above))

    def test_home_folder_under_git_does_not_swallow_everything(self):
        self.git('init', '-q', cwd=self.tmp)
        other = self.folder('somewhere')
        self.assertIn('不是 Git 项目', self.chat('claude-1').run('join', cwd=other, code=2))
        self.assertNotIn('.forgeband', os.listdir(self.tmp))

    def test_box_stays_out_of_git(self):
        self.chat('claude-1').join()
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_read_only_project_says_where_to_open_a_chat(self):
        os.chmod(self.project, 0o555)
        self.addCleanup(os.chmod, self.project, 0o755)
        out = self.chat('chatgpt-1').run('join', code=2)
        self.assertIn('请用户在 %s 新开一个聊天' % self.project, out)

    def test_joined_but_then_read_only(self):
        c = self.chat('chatgpt-1').join()
        box = os.path.join(self.project, '.forgeband')
        for name in os.listdir(box):
            os.chmod(os.path.join(box, name), 0o444)
        os.chmod(box, 0o555)
        self.addCleanup(os.chmod, box, 0o755)
        out = c.run('task', 'add', 'x', code=2)
        self.assertIn('写权限', out)


class Database(Case):
    def test_sixteen_at_once_make_one_team(self):
        chats = [self.chat('claude-%d' % i) for i in range(16)]
        running = [c.start('join') for c in chats]
        for p in running:
            out = p.communicate(timeout=60)[0].decode()
            self.assertEqual(p.returncode, 0, out)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 16)
        self.assertEqual(self.one("SELECT count(*) FROM meta WHERE key = 'project'")[0], 1)
        with open(os.path.join(self.project, '.forgeband', 'id')) as f:
            self.assertEqual(f.read(), self.one("SELECT value FROM meta WHERE key='project'")[0])

    def test_sixteen_open_a_new_project_at_the_same_moment(self):
        """Starting sixteen programs spreads them out; here all of them wait at one line."""
        script = os.path.join(self.tmp, 'open.py')
        with open(script, 'w') as f:
            f.write('''import multiprocessing as mp, os, sys
sys.path.insert(0, sys.argv[1])
from forgeband import base

def work(line, said):
    for n in range(12):
        line.wait(300)
        try:
            db = base.open_box(os.path.join(sys.argv[2], str(n)), True, 300)      # a busy computer
            said.put((n, base.get(db, 'project')))
            db.close()
        except Exception as e:
            said.put((n, repr(e)))

mp = mp.get_context('fork')
line, said = mp.Barrier(16), mp.Queue()
for _ in range(16):
    mp.Process(target=work, args=(line, said), daemon=True).start()
got = [said.get(timeout=300) for _ in range(12 * 16)]
assert len(set(got)) == 12, set(got)
''')
        for n in range(12):
            os.makedirs(os.path.join(self.tmp, 'new', str(n)))
        p = subprocess.run([sys.executable, script, self.tool, os.path.join(self.tmp, 'new')],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(p.returncode, 0, p.stdout.decode())

    def lost(self, change):
        self.chat('claude-1').join()
        box = os.path.join(self.project, '.forgeband')
        for extra in ('band.db-wal', 'band.db-shm'):
            if os.path.exists(os.path.join(box, extra)):
                os.remove(os.path.join(box, extra))
        change(os.path.join(box, 'band.db'))
        before = sorted(os.listdir(box))
        for args in (('join',), ('inbox',)):
            out = self.chat('claude-1').run(*args, code=2)
            self.assertIn('不要新建空的', out)
        self.assertEqual(sorted(os.listdir(box)), before)

    def test_lost_database_is_not_replaced(self):
        self.lost(os.remove)

    def test_emptied_database_is_not_replaced(self):
        self.lost(lambda p: open(p, 'w').close())

    def test_damaged_database_is_reported(self):
        def spoil(p):
            with open(p, 'r+b') as f:
                f.write(b'not a database at all')
        self.lost(spoil)

    def test_older_tool_refuses_newer_data(self):
        c = self.chat('claude-1').join()
        db = self.db()
        db.execute('PRAGMA user_version = 99')
        db.close()
        self.assertIn('新版工具写的', c.run('task', 'add', 'x', code=2))

    def test_the_database_itself_protects_what_must_not_be_lost(self):
        a = self.chat('claude-1').join()
        a.run('task', 'add', 'x')
        a.run('item', 'add', '待办', '以后做')
        a.run('item', 'add', '决定', '用蓝色', '--user')
        a.run('item', 'close', '2', '改主意了', '--user')
        a.run('send', '--to', 'all', 'x', code=2)
        db = self.db()
        for sql in ('DELETE FROM items WHERE id = 1', 'DELETE FROM items WHERE id = 2',
                    'DELETE FROM tasks', "UPDATE items SET title = 'y'",
                    "UPDATE messages SET body = 'y'"):
            with self.assertRaises(Exception, msg=sql):
                db.execute(sql)
        db.close()


class Names(Case):
    def test_same_chat_same_name_everywhere(self):
        a = self.chat('claude-1').join()
        self.assertRegex(a.name, r'^claude-[a-z]+-[a-z]+$')
        other = self.folder('other')
        self.git('init', '-q', cwd=other)
        self.assertIn('你是 %s，' % a.name, self.chat('claude-1').run('join', cwd=other))
        self.assertIn('你是 %s，' % a.name, self.chat('claude-1').run('join'))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)

    def test_a_taken_name_moves_on(self):
        db = base.open_box(self.project, create=True)
        ids = [people.add_agent(db, 'acme', 'generic', None, 'same seed', None, None, None)
               for _ in range(3)]
        names = {people.name_of(db, i) for i in ids}
        db.close()
        self.assertEqual(len(names), 3)

    def test_short_names_work_only_when_clear(self):
        db = base.open_box(self.project, create=True)
        for n in ('acme-otter-maple', 'acme-otter-fox', 'other-cedar-lake'):
            db.execute('INSERT INTO agents (name, provider, adapter, joined, seen)'
                       " VALUES (?, 'x', 'generic', 0, 0)", (n,))
        self.assertEqual(people.find(db, 'maple')['name'], 'acme-otter-maple')
        self.assertEqual(people.find(db, 'cedar-lake')['name'], 'other-cedar-lake')
        for bad in ('otter', 'whale'):
            with self.assertRaises(base.Stop):
                people.find(db, bad)
        db.close()

    def test_word_list(self):
        w = people.words()
        self.assertEqual(len(w), len(set(w)))
        self.assertGreater(len(w), 200)
        self.assertTrue(all(x.isalpha() and x.islower() and 3 <= len(x) <= 8 for x in w))

    def test_every_vendor_may_use_git(self):
        """The user: no AI is kept from it. A sandbox is a reason to ask, not to leave it undone."""
        out = self.chat('chatgpt-1').run('join').replace('\n', '')
        self.assertIn('自己写的代码自己管 Git：开自己的 worktree 和分支、添加、提交', out)
        self.assertIn('用户在这个聊天里同意了合并或推送，也照样申请', out)


class NoSessionNumber(Case):
    """Two unknown clients started from inside a chat whose number they inherit."""

    def test_two_generic_chats_do_not_mix(self):
        host = self.chat('claude-1').join()
        one, two = (self.chat('claude-1').join('--new', 'gemini') for _ in range(2))
        self.assertEqual(len({host.name, one.name, two.name}), 3)
        self.assertRegex(one.token, r'^gemini-[a-z]+-[a-z]+-\d{4}$')
        host.run('send', '--to', one.name, '只给一号')
        self.assertIn('没有信', self.after_test_letter(two))
        self.assertIn('没有信', self.after_test_letter(host))
        self.assertIn('只给一号', one.run('inbox'))
        page = host.run('state')
        self.assertIn(one.name, page)
        self.assertNotIn(one.token, page + host.run('who'))

    def after_test_letter(self, chat):
        chat.run('inbox')
        return chat.run('inbox')

    def test_wrong_or_missing_number_is_refused(self):
        one = self.chat('claude-1').join('--new', 'gemini')
        for bad in (one.name, one.name + '-0000' if not one.token.endswith('0000')
                    else one.name + '-1111'):
            one.token = bad
            self.assertIn('末尾 4 位数字', one.run('inbox', code=2))

    def test_new_is_not_a_way_to_a_second_self(self):
        c = self.chat('claude-1').join()
        self.assertIn('不用 --new', c.run('join', '--new', 'claude', code=2))

    def test_two_vendors_in_one_environment_ask_who_you_are(self):
        c = self.chat('claude-1', CODEX_THREAD_ID='chatgpt-9')
        self.assertIn('认不准你是谁', c.run('join', code=2))
        self.assertTrue(c.join('--new', 'chatgpt').token)

    def test_nobody_known(self):
        c = self.chat('acme-1')
        c.env = {}
        self.assertIn('认不出你是哪个 AI', c.run('join', code=2))

    def test_subtask_may_look_but_not_join(self):
        self.chat('acme-1').join()
        sub = self.chat('acme-2', ACME_CHILD='1')
        self.assertIn('子任务', sub.run('join', code=2))
        self.assertIn('子任务', sub.run('task', 'add', 'x', code=2))
        self.assertIn('项目', sub.run('state'))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)


class TakingOver(Case):
    def test_a_new_chat_inherits_everything_and_the_old_one_is_told(self):
        a = self.chat('acme-1').join('--role', '开发')
        b = self.chat('claude-2').join()
        a.run('inbox')
        a.run('task', 'add', '活')
        a.run('task', 'claim', 1)
        b.run('send', '--to', a.name, '读过的')
        a.run('inbox')
        b.run('send', '--to', a.name, '没读的')
        c = self.chat('acme-3').join()
        self.assertIn('还在动', c.run('join', '--takeover', a.name, code=2))
        self.later(700)
        out = c.run('join', '--takeover', a.name.split('-', 1)[1])
        self.assertIn('已接替 %s' % a.name, out)
        for refused in (('deliver', 1, '--commit', 'HEAD'), ('task', 'add', 'x'), ('join',),
                        ('send', '--to', b.name, 'x'), ('inbox',)):
            self.assertIn('已经由 %s 接替' % c.name, a.run(*refused, code=2))
        got = c.run('inbox')
        self.assertIn('读过的', got)
        self.assertIn('没读的', got)
        self.assertIn(c.name, c.run('task', 'show', 1))
        self.assertIn('开发', c.run('state'))
        self.assertIn(c.name, b.run('send', '--to', a.name, 'x', code=2))
        c.run('deliver', 1, '--commit', 'HEAD')

    def test_after_leaving_no_wait_is_needed(self):
        a = self.chat('acme-1').join()
        a.run('leave', '做到一半，下一步是测试')
        self.assertIn('已接替', self.chat('acme-2').run('join', '--takeover', a.name))

    def test_files_still_changing_mean_someone_is_working(self):
        a = self.chat('acme-1').join()
        a.run('task', 'add', '活', '--files', 'code.txt')
        a.run('task', 'claim', 1)
        self.later(4000)
        os.utime(os.path.join(self.project, 'code.txt'), (self.t - 60, self.t - 60))
        b = self.chat('acme-2').join()
        self.assertIn('还在变', b.run('task', 'claim', 1, code=2))
        os.utime(os.path.join(self.project, 'code.txt'), (self.t - 700, self.t - 700))
        b.run('task', 'claim', 1)
        self.assertIn('由 %s 负责' % b.name, a.run('deliver', 1, '--commit', 'HEAD', code=2))
        self.assertEqual(self.one('SELECT count(*) FROM candidates')[0], 0)

    def test_an_owner_who_moves_or_waits_keeps_its_task(self):
        a, b = self.chat('acme-1').join(), self.chat('acme-2').join()
        a.run('task', 'add', '活')
        a.run('task', 'claim', 1, '--dir', self.folder('elsewhere'))
        self.later(3000)
        self.assertIn('分钟前动过', b.run('task', 'claim', 1, code=2))
        self.later(3000)
        self.active(a)
        self.assertIn('分钟前动过', b.run('task', 'claim', 1, code=2))
        a.run('wait', '跑一夜测试', 600)
        self.later(7200)
        self.assertIn('在等：跑一夜测试', b.run('task', 'claim', 1, code=2))


class Vendors(Case):
    def test_chatgpt_quota_uses_the_newest_reading_of_any_chat(self):
        self.reading('a', 10, 71, START - 500)
        self.reading('b', 95, 82, START - 100)
        self.reading('c', 100, 10, START - 50, limit='premium', empty=True)
        got = self.ask('chatgpt', 'quota', 'a')
        self.assertEqual([w['used'] for w in got['windows']], [95, 82])
        self.assertEqual([w['minutes'] for w in got['windows']], [300, 10080])
        self.assertEqual(got['at'], START - 100)

    def turn(self, at, *used):
        """What a finished turn leaves behind. One that died at a limit gives no numbers."""
        windows = [{'used_percent': u, 'window_minutes': m, 'resets_at': START + r} for u, m, r in
                   zip(used, (300, 10080), (9000, 400000))] or [None, None]
        when = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(at))
        return [{'timestamp': when, 'type': 'event_msg', 'payload': p} for p in (
            {'type': 'token_count', 'info': None, 'rate_limits': {
                'limit_id': 'codex' if used else 'premium',
                'primary': windows[0], 'secondary': windows[1]}},
            {'type': 'task_complete', 'error': None if used else {
                'message': 'x', 'codex_error_info': 'usage_limit_exceeded'}})]

    def test_chatgpt_of_a_company_has_money_instead_of_windows(self):
        path = os.path.join(self.folder('.codex/sessions/2026/12/26'), 'rollout-x-a.jsonl')
        turn = self.turn(START, 1, 1)
        limit = {'used': '181.69', 'limit': '2500', 'unit': 'usd', 'remaining_percent': 93,
                 'resets_at': START + 90000}
        limits = turn[0]['payload']['rate_limits']
        limits.update(primary=None, secondary=None, individual_limit=limit)
        self.write(path, turn)
        month = {'minutes': 44640, 'resets': START + 90000}
        self.assertEqual(self.ask('chatgpt', 'quota', 'a')['windows'], [
            dict(month, used=7.27, money=[181.69, 2500.0, 'usd'])])
        self.write(path, turn + self.turn(START + 60))      # at its limit: no window is made up
        self.assertEqual([(w['minutes'], w['used']) for w in
                          self.ask('chatgpt', 'quota', 'a')['windows']], [(44640, 100)])
        limits['individual_limit'] = dict(limit, limit='unlimited')
        self.write(path, turn)
        self.assertEqual(self.ask('chatgpt', 'quota', 'a')['windows'], [
            dict(month, used=0, money=[181.69, None, 'usd'])])

    def test_chatgpt_used_up_on_another_computer(self):
        path = os.path.join(self.folder('.codex/sessions/2026/12/26'), 'rollout-x-a.jsonl')
        left = lambda: [(w['minutes'], w['used']) for w in
                        self.ask('chatgpt', 'quota', 'a')['windows']]
        first = self.turn(START, 80, 88)
        self.write(path, first)
        self.assertEqual([left(), self.ask('chatgpt', 'cut', 'a')],
                         [[(300, 80), (10080, 88)], False])
        # which of the two is empty is not said: try again when the shorter one is back
        self.write(path, first + self.turn(START + 7000))
        self.assertEqual([left(), self.ask('chatgpt', 'cut', 'a')],
                         [[(300, 100), (10080, 88)], True])
        self.write(path, first + self.turn(START + 7000) + self.turn(START + 9400))
        self.assertEqual(left(), [(10080, 100)])      # so it was the longer one
        self.write(path, first + self.turn(START + 7000) + self.turn(START + 9400, 3, 20))
        self.assertEqual([left(), self.ask('chatgpt', 'cut', 'a')],
                         [[(300, 3), (10080, 20)], False])

    def test_chatgpt_a_new_short_window_nobody_here_has_seen(self):
        """It began and ended on another computer. The week is not to blame for that."""
        path = os.path.join(self.folder('.codex/sessions/2026/12/26'), 'rollout-x-a.jsonl')
        left = lambda: [(w['minutes'], w['used'], w['resets']) for w in
                        self.ask('chatgpt', 'quota', 'a')['windows']]
        died, week = START + 50000, START + 400000
        log = self.turn(START, 40, 30) + self.turn(died)
        self.write(path, log)
        self.assertEqual(left(), [(300, 100, died + 18000), (10080, 30, week)])
        self.write(path, log + self.turn(died + 60))      # tried again at once: nothing new
        self.assertEqual(left(), [(300, 100, died + 18000), (10080, 30, week)])
        self.write(path, log + self.turn(died + 18400))
        self.assertEqual(left(), [(10080, 100, week)])

    def test_chatgpt_a_new_turn_is_no_longer_cut_off(self):
        """It may run for long without a word, or the user may stop it: then nobody goes on."""
        path = os.path.join(self.folder('.codex/sessions/2026/12/26'), 'rollout-x-a.jsonl')
        dead = self.turn(START, 95, 30) + self.turn(START + 60)
        begun = {'timestamp': dead[-1]['timestamp'],      # often within the same second
                 'type': 'turn_context', 'payload': {'model': 'm', 'effort': 'high'}}
        for log, cut in ((dead, True), ([begun] + dead, True), (dead + [begun], False),
                         (dead + [begun] + self.turn(START + 90), True)):
            self.write(path, log)
            self.assertEqual(self.ask('chatgpt', 'cut', 'a'), cut)

    def test_chatgpt_nothing_recorded(self):
        self.assertIsNone(self.ask('chatgpt', 'quota', 'a'))
        self.assertIsNone(self.ask('chatgpt', 'life', 'a'))

    def test_claude_record(self):
        folder = self.folder('.claude/projects/p')
        lines = [{'type': 'assistant', 'effort': 'high', 'message': {
            'model': 'm-1', 'usage': {'input_tokens': 5, 'cache_read_input_tokens': 7}}},
            {'type': 'assistant', 'isSidechain': True, 'error': 'rate_limit', 'message': {}}]
        path = os.path.join(folder, 's1.jsonl')
        self.write(path, lines)
        self.assertEqual(self.ask('claude', 'about', 's1'),
                         {'model': 'm-1', 'effort': 'high', 'context_tokens': 12, 'tokens': 12})
        self.write(path, [      # a long one: a few lines at a time, and nobody waits
            dict(lines[0], message=dict(lines[0]['message'], id=str(n))) for n in range(9)])
        with mock.patch.multiple(claude, STEP=200, counted={}):
            got = [claude.tokens(path) for _ in range(20)]
        self.assertEqual((got[0], got[-1]), (None, 12 * 9))
        self.write(path, lines)
        self.assertIsNone(self.ask('claude', 'quota', 's1'))
        died = {'type': 'assistant', 'error': 'rate_limit', 'timestamp': '2026-12-26T10:00:00.0Z',
                'quotaLimits': {'resetsAt': 1798300000, 'rateLimitType': 'five_hour'},
                'isApiErrorMessage': True, 'message': {'model': 'x'}}
        self.write(path, lines + [died])
        self.assertEqual(self.ask('claude', 'about', 's1')['model'], 'm-1')
        window = {'minutes': 300, 'used': 100, 'own': False, 'resets': 1798300000}
        self.assertEqual(self.ask('claude', 'quota', 's1'),
                         {'at': 1798279200, 'windows': [window]})
        self.assertTrue(self.ask('claude', 'cut', 's1'))
        # Later than what was registered by hand within the same second
        self.write(path, lines + [dict(died, timestamp='2026-12-26T10:00:00.750Z')])
        self.assertEqual(self.ask('claude', 'quota', 's1')['at'], 1798279200.75)
        no_net = {k: v for k, v in died.items() if k != 'quotaLimits'}      # proves nothing
        self.write(path, lines + [died, dict(no_net, timestamp='2026-12-26T10:30:00.0Z')])
        self.assertEqual(self.ask('claude', 'quota', 's1'),
                         {'at': 1798279200, 'windows': [window]})
        again = [dict(lines[0], timestamp='2026-12-26T1%d:00:00.0Z' % h) for h in (1, 2)]
        self.write(path, lines + [died] + again)      # it answered again: the window is open
        self.assertFalse(self.ask('claude', 'cut', 's1'))
        self.assertEqual(self.ask('claude', 'quota', 's1'),
                         {'at': 1798282800, 'windows': [dict(window, used=None)]})
        self.write(path, lines + again + [dict(died, quotaLimits={
            'resetsAt': 1798300000, 'rateLimitType': 'seven_day'})])
        week = self.ask('claude', 'quota', 's1')['windows'][0]
        self.assertEqual((week['minutes'], week['own']), (10080, False))
        self.write(path, [dict(died, quotaLimits={
            'resetsAt': 1798300000, 'rateLimitType': 'seven_day_big'})])
        self.assertTrue(self.ask('claude', 'quota', 's1')['windows'][0]['own'])

    def write(self, path, records):
        with open(path, 'w') as f:
            f.write('\n'.join(json.dumps(r) for r in records) + '\n{"broken')

    def reading(self, name, short, long, at, limit='codex', empty=False):
        folder = self.folder('.codex/sessions/2026/12/26')
        path = os.path.join(folder, 'rollout-x-%s.jsonl' % name)
        window = lambda used, minutes: None if empty else {
            'used_percent': used, 'window_minutes': minutes, 'resets_at': START + 1000}
        self.write(path, [{
            'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(at)),
            'type': 'event_msg', 'payload': {'type': 'token_count', 'info': None, 'rate_limits': {
                'limit_id': limit, 'primary': window(short, 300),
                'secondary': window(long, 10080)}}}])
        os.utime(path, (at, at))

    def ask(self, vendor, question, session):
        code = 'import json,sys; sys.path.insert(0, %r)\nfrom forgeband import people\n' \
               'print(json.dumps(people.adapters()[%r].ask(%r, %r)))' % (
                   self.tool, vendor, question, session)
        r = subprocess.run([sys.executable, '-c', code], env=self.env, stdout=subprocess.PIPE)
        return json.loads(r.stdout)


class Core(unittest.TestCase):
    HERE = os.path.dirname(os.path.realpath(base.__file__))

    def sources(self, folder=''):
        path = os.path.join(self.HERE, folder)
        for n in sorted(os.listdir(path)):
            if n.endswith('.py'):
                with open(os.path.join(path, n), encoding='utf-8') as f:
                    yield n, f.read()

    def test_core_names_no_vendor(self):
        words = 'claude anthropic chatgpt codex openai gemini google antigravity grok xai qwen'
        rules = [('rules.md', base.read(os.path.join(self.HERE, 'rules.md')))]
        for name, text in list(self.sources()) + rules:
            for w in words.split():
                self.assertNotIn(w, text.lower(), name)

    def test_no_name_is_given_twice_in_a_file(self):
        """The second one takes the place of the first, and Python does not say so."""
        for folder in ('forgeband', 'forgeband/adapters', 'tests'):
            for name in sorted(os.listdir(os.path.join(REPO, folder))):
                if name.endswith('.py'):
                    with open(os.path.join(REPO, folder, name), encoding='utf-8') as f:
                        tree = ast.parse(f.read())
                    for part in [tree] + [n for n in tree.body if isinstance(n, ast.ClassDef)]:
                        names = [n.name for n in part.body if hasattr(n, 'name') and not n.decorator_list]
                        names += {a.asname or a.name.split('.')[0] for n in part.body      # imported
                                  if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
                        self.assertEqual(sorted(set(names)), sorted(names), name)

    def test_sizes(self):
        core = list(self.sources())
        lines = {name: text.count('\n') for name, text in core}
        web = [n for n in lines if n.endswith('panel.py')]
        page = base.read(os.path.join(self.HERE, 'panel.html')).count('\n')
        shared = {'device.py': 497, 'sims.py': 280, 'wording.py': 330}
        for name, most in shared.items():
            self.assertLessEqual(lines[name], most, name)
        self.assertLessEqual(sum(lines[n] for n in lines if n not in web + list(shared)), 4630)
        self.assertLessEqual(sum(lines[n] for n in web) + page, 2350)
        self.assertLessEqual(base.read(os.path.join(self.HERE, 'wording.html')).count('\n'), 160)
        for name, text in self.sources('adapters'):
            self.assertLessEqual(text.count('\n'), 195, name)
        for name, text in core + list(self.sources('adapters')):
            self.assertLessEqual(max([len(x) for x in text.split('\n')]), 100, name)
        self.assertLessEqual(len(base.read(os.path.join(self.HERE, 'rules.md'))), 3500)
        self.assertLessEqual(
            len(base.read(os.path.join(self.HERE, '..', 'skill', 'SKILL.md'))), 900)
        for title, text in people.role_cards().values():
            self.assertLessEqual(len(text), 800, title)
        self.assertEqual({t for t, _ in people.role_cards().values()},
                         {'开发', '审查', '测试', '调研', '设计', '文档', '发布', '上架', '只用模拟器'})


if __name__ == '__main__':
    unittest.main()
