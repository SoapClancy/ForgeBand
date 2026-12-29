"""What the chats that use the tool asked for on the board: print less, and tell apart what is theirs."""
import json
import os
import subprocess
import time
import unittest

from util import Case, stop, until

from forgeband import base

LONG = '先看这里：' + '合并以后周期账目还会不会重复记。' * 20 + '最后一句在这里'


class Remarks(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join('--role', '开发')
        self.b = self.chat('acme-1').join('--role', '审查')
        self.a.run('inbox')
        self.b.run('inbox')

    def test_open_items_lie_in_heaps_of_what_they_ask_for(self):
        for kind, title in (('决定', '用蓝色'), ('待办', '加窗'), ('问题', '一般：门卡住'), ('问题', '小：灯不亮'),
                            ('功能', '加门铃')):
            self.a.run('item', 'add', kind, title)
        self.a.run('item', 'fixed', 4, 'HEAD')
        lines = [x.split('｜')[-1] if x[0] == '#' else x for x in self.b.run(
            'item', 'list').split('\n')[:9]]
        self.assertEqual([lines[0], lines[2], lines[4], lines[7]], [
            '没修好的（1）', '等确认的（1）', '待办（2）', '决定（1）'])
        self.assertEqual([lines[1], lines[5], lines[6], lines[8]], ['门卡住', '加窗', '加门铃', '用蓝色'])
        page = self.b.run('state')      # what was decided has a place of its own
        self.assertIn('没关闭的条目：没修好的 1、等确认的 1、待办 2（4）\n- #3', page)
        self.assertRegex(page, '现在有效的决定 1 条.*\n- #1 ')
        self.assertNotIn('没修好的', self.b.run('item', 'list', '--all'))

    def test_a_letter_is_printed_whole_only_once(self):
        self.a.run('send', '--to', self.b.name, LONG)
        self.a.run('send', '--to', self.b.name, '短的')
        long_, short = [r[0] for r in self.db().execute(
            "SELECT id FROM messages WHERE kind = 'ask' ORDER BY id")]
        self.assertIn('没有给你的信', self.a.run('inbox', long_, code=2))      # it is another one's
        self.assertIn('最后一句在这里', self.b.run('inbox', long_))
        self.assertIn('最后一句在这里', self.b.run('inbox'))      # to look at one is not to take it
        again = self.b.run('inbox')
        self.assertIn('先看这里', again)
        self.assertNotIn('最后一句在这里', again)
        self.assertIn('全文：band inbox %d' % long_, again)
        self.assertIn('短的', again)
        self.assertNotIn('band inbox %d' % short, again)
        self.assertIn('最后一句在这里', self.b.run('inbox', long_))
        self.b.run('leave', '到这里')
        c = self.chat('acme-2')      # who takes over has never seen it
        c.join('--takeover', self.b.name)
        self.assertIn('最后一句在这里', c.run('inbox'))
        self.assertNotIn('最后一句在这里', c.run('inbox'))

    def test_who_writes_much_hears_what_it_costs(self):
        self.a.run('task', 'add', '日历')
        self.a.run('task', 'claim', 1)
        much, hint = LONG * 3, '其余写进文件'
        self.assertIn(hint, self.a.run('send', '--to', self.b.name, much))
        self.assertNotIn(hint, self.a.run('send', '--to', self.b.name, '短的'))
        self.assertIn(hint, self.a.run('deliver', 1, '--commit', 'HEAD', '--note', '-', stdin=much))
        self.assertIn('最后一句在这里', self.b.run('inbox'))      # nothing is held back
        out = self.b.run('review', 1, '--commit', self.first, '--change', '--issue', '一般：窄',
                         '--body', '-', stdin=much)
        self.assertIn(hint, out)
        self.assertNotIn(hint, self.b.run('review', 1, '--commit', self.first, '--ok'))

    def test_a_reviewer_is_not_sent_to_build(self):
        self.a.run('task', 'add', '日历')
        self.assertIn('没人接的任务 1 个', self.a.run('end'))
        self.assertNotIn('没人接的任务', self.b.run('end'))
        self.a.run('task', 'add', '看一遍旧审查', '--role', '审查')
        self.assertIn('没人接的任务 1 个', self.b.run('end'))      # that one is for it
        self.b.run('role', '测试')
        self.assertIn('没人接的任务 2 个', self.b.run('end'))
        self.b.run('role', '测试', '--drop')
        self.b.run('task', 'claim', 1)      # it may, if it wants to


class Deaf(Case):
    """Nobody ends a turn without noticing that no letter can wake it."""

    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join('--role', '开发')

    def woken_once(self):
        self.a.run('end')
        p = self.a.watch()
        until(lambda: p.poll() is not None)      # the letter to try it out
        self.a.run('inbox')
        self.assertTrue(self.one('SELECT wake_ok FROM agents')[0])

    def told(self):
        return self.one("SELECT count(*) FROM meta WHERE key LIKE 'deaf-%'")[0]

    def test_it_is_told_once_in_a_turn(self):
        self.woken_once()
        self.assertIn('先别收工', self.a.run('end'))
        self.assertIn('busy', self.one("SELECT value FROM meta WHERE key = 'turn-1'")[0])
        self.assertEqual(self.told(), 1)
        began = time.time()
        self.assertIn('收工了', self.a.run('end'))
        self.assertLess(time.time() - began, 5)
        self.assertEqual(self.told(), 0)      # in the next turn it is told again

    def test_who_listens_or_just_began_to_may_end(self):
        self.woken_once()
        p = subprocess.Popen(['/bin/sh', '-c', 'sleep 2; exec "$@"', 'x'] + self.a.argv(
            'watch', '--tick', '0.05'), env=self.a.environ(), cwd=self.project)
        self.addCleanup(stop, p)
        self.assertIn('收工了', self.a.run('end'))
        self.assertIsNone(p.poll())

    def test_who_never_could_or_was_stopped_may_end(self):
        self.a.run('inbox')
        self.assertIn('收工了', self.a.run('end'))      # nobody knows whether it can listen
        x = self.chat('chatgpt-1').join('--role', '开发')      # others wake this one
        db = self.db()
        db.execute('UPDATE agents SET wake_ok = 1')
        db.close()
        x.run('inbox')
        self.a.run('pause')
        for chat in (self.a, x):
            began = time.time()
            self.assertIn('收工了', chat.run('end'))
            self.assertLess(time.time() - began, 5)


class Pieces(Case):
    """An app that leaves out the middle of what is long gets it in pieces."""

    def test_nothing_is_cut_and_nothing_is_missing(self):
        for lang in ('zh', 'en'):
            with self.subTest(lang):
                os.makedirs(self.env['BAND_LOCAL'], exist_ok=True)
                with open(os.path.join(self.env['BAND_LOCAL'], 'settings.json'), 'w') as f:
                    json.dump({'language': lang}, f)
                x = self.chat('gemini-' + lang, ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-' + lang)
                out = [x.run('join', '--role', 'review')]
                self.assertIn('BypassSandbox', out[0])      # without that it cannot go on
                self.assertRegex(out[0], r'(还没完|There is more).* rules')
                out += [x.run('rules')]
                n = 1
                while 'rules %d' % (n + 1) in out[-1]:
                    n += 1
                    out += [x.run('rules', n)]
                self.assertGreater(n, 1)
                for text in out:
                    self.assertLess(len(text.encode()), 9500)
                with open(os.path.join(os.path.dirname(base.__file__), *['en'] * (lang == 'en'),
                                       'rules.md'), encoding='utf-8') as f:
                    rules = f.read().replace('.forgeband/tmp', os.path.join(
                        self.project, '.forgeband/tmp'))
                for line in rules.split('\n'):
                    self.assertIn(line, '\n'.join(out[1:]))
                self.assertEqual(self.one('SELECT rules FROM agents ORDER BY id DESC')[0], base.VERSION)

    def test_it_is_reminded_until_it_has_read_them(self):
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1')
        x.run('join', '--role', '审查')
        self.assertIn('规则有新版', x.run('who'))
        x.run('rules')
        self.assertIn('规则有新版', x.run('who'))      # there was more
        self.assertNotIn('还没完', x.run('rules', 2))
        self.assertNotIn('规则有新版', x.run('who'))
        self.assertNotIn('还没完', x.run('rules', 2))      # it may look again
        x.run('join')      # it starts over, also if it had read the first one before
        self.assertIn('rules 2', x.run('rules', 2))
        self.assertIn('规则有新版', x.run('who'))
        self.assertNotIn('还没完', x.run('rules', 2))

    def test_who_only_used_simulators_gets_them_in_pieces_too(self):
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1')
        self.assertNotIn('还没完', x.run('join', '--role', '只用模拟器'))
        self.assertNotIn('规则有新版', x.run('who'))
        out = x.run('role', '审查')
        self.assertIn('还没完', out)
        self.assertLess(len(out.encode()), 9500)
        self.assertIn('规则有新版', x.run('who'))

    def test_others_read_it_all_at_once(self):
        out = self.chat('claude-1').run('join', '--role', '审查')
        self.assertIn('没有总指挥', out)
        self.assertIn('聊天被压缩后想不起规则', out)
        self.assertNotIn('还没完', out)
        self.assertNotIn('还没完', self.chat('claude-1').run('rules'))


if __name__ == '__main__':
    unittest.main()
