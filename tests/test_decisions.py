"""What the user decided: a later word takes the place of an earlier one, and whoever comes new sees
what stands. Two who review the same say first where each looks hardest."""
import contextlib
import unittest

from test_panel import Panel
from util import Case

from forgeband import view
from forgeband.adapters import antigravity


class Decisions(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join('--role', '开发')
        self.b = self.chat('chatgpt-1').join('--role', '审查')

    def decide(self, title, *args):
        return int(self.a.run('item', 'add', '决定', title, '--user', *args).split('#')[1].split(' ')[0])

    def many(self, kind, *titles):
        """All at once: a command for each would take a minute."""
        with contextlib.closing(self.db()) as db, db:
            db.executemany('INSERT INTO items (kind, title, raiser, by_user, state, created) VALUES'
                           " (?, ?, 1, ?, 'open', 0)", [(kind, t, kind == 'decision') for t in titles])

    def row(self, n):
        return dict(self.one('SELECT * FROM items WHERE id = ?', n))

    def test_only_the_words_of_the_user_replace_what_the_user_decided(self):
        old = self.decide('名字叫甲', '--body', '用户：「就叫甲」')
        for more in ((), ('--user',), ('--body', '我觉得乙好'), ('--user', '--body', ''),
                     ('--user', '--body', ' \n\t\u3000')):
            said = self.b.run('item', 'replace', old, '名字叫乙', *more, code=2)
            self.assertIn('不能替用户改写', said)
            self.assertIn('--user', said)
        self.assertEqual(self.one('SELECT count(*) FROM items')[0], 1)
        said = self.b.run('item', 'replace', old, '名字叫乙', '--user', '--body', '用户：「还是乙」')
        self.assertIn('名字叫甲\n用户：「就叫甲」', said)      # to see whether a part of it still stands
        new = self.row(old + 1)
        self.assertEqual([new['title'], new['body'], new['by_user'], new['state'], new['kind']],
                         ['名字叫乙', '用户：「还是乙」', 1, 'open', 'decision'])
        was = self.row(old)
        self.assertEqual([was['state'], was['replaced_by'], was['by_user'], was['body']],
                         ['closed', old + 1, 1, '用户：「就叫甲」'])
        self.assertIn('已经被 #%d 取代' % (old + 1), self.a.run('item', 'show', old))
        self.assertIn('就叫甲', self.a.run('item', 'show', old))
        self.assertIn('取代了 #%d' % old, self.a.run('item', 'show', old + 1))
        self.assertNotIn('取代', self.a.run('item', 'show', old + 1).split('\n')[0])

    def test_two_that_stand_side_by_side(self):
        name, bird, both = map(self.decide, ('名字叫甲', '图标用鸟', '名字叫乙，图标用面包'))
        for n in (name, bird):
            self.assertIn('都写进去了吗', self.b.run('item', 'replace', n, '--by', both, '--user'))
        self.assertIn('取代了 #%d、#%d' % (name, bird), self.a.run('item', 'show', both))
        said = self.a.run('item', 'list', '决定')
        self.assertNotIn('甲', said)
        self.assertNotIn('鸟', said)
        self.assertIn('已经被 #%d 取代' % both, self.a.run('item', 'list', '决定', '--all'))
        self.assertIn('已经被 #%d 取代' % both, self.b.run(
            'item', 'replace', name, '--by', both, '--user', code=2))      # which is where to look now

    def test_what_cannot_take_its_place(self):
        old, new = self.decide('用蓝色'), self.decide('用红色')
        self.a.run('item', 'add', '决定', '我们几个觉得用绿色')
        self.a.run('item', 'add', '待办', '刷漆', '--user')
        for n, by in ((new, old), (old, old), (old, 3), (old, 4), (4, 4), (old, 99), (old, -1)):
            self.a.run('item', 'replace', n, '--by', by, '--user', code=2)
        self.a.run('item', 'replace', old, '--by', new, code=2)
        self.a.run('item', 'replace', old, '用黄色', '--by', new, '--user', code=2)
        self.a.run('item', 'replace', old, '--user', '--body', '「换」', code=2)
        self.a.run('item', 'replace', old, code=2)
        self.a.run('item', 'replace', old, ' \u3000', '--user', '--body', '「换」', code=2)
        self.a.run('item', 'replace', old, '-', '--user', '--body', '「换」', code=2, stdin=' \n')
        self.assertEqual(self.one("SELECT count(*), sum(state = 'open') FROM items")[:], (4, 4))

    def test_what_the_chats_agreed_on_gives_way_to_the_user(self):
        self.a.run('item', 'add', '决定', '我们几个觉得用绿色')
        new = self.decide('用红色')
        self.a.run('item', 'replace', 1, '--by', new, '--user')
        self.a.run('item', 'add', '决定', '门朝左')
        self.a.run('item', 'replace', 3, '门朝右')      # among themselves as before
        self.assertEqual([self.row(4)['by_user'], self.row(3)['replaced_by']], [0, 4])

    def test_it_says_so_when_a_decision_is_noted(self):
        self.assertIn('--by 1 --user', self.a.run('item', 'add', '决定', '用蓝色', '--user'))
        self.assertNotIn('--by', self.a.run('item', 'add', '决定', '用蓝色'))
        self.assertNotIn('--by', self.a.run('item', 'add', '待办', '刷漆', '--user'))

    def test_who_comes_new_sees_the_latest_however_long_the_rest_is(self):
        self.many('decision', *('第 %d 条决定，%s' % (n + 1, '说得很长' * 12) for n in range(84)))
        self.many('todo', *('要做的第 %d 件，%s' % (n, '说得很长' * 12) for n in range(40)))
        self.b.run('leave', '做到一半')
        page = self.chat('claude-3').run('join', '--takeover', self.b.name).split('现在有效的决定')[1]
        self.assertTrue(page.startswith(' 84 条，新的在前。这里没列全、你又没看过的，先看一遍：band item list 决定\n'), page)
        self.assertEqual([x.split('第 ')[1].split(' ')[0] for x in page.split('\n')[1:9]],
                         [str(n) for n in range(84, 76, -1)])
        self.assertIn('待办 40（40）', page)
        self.assertLessEqual(view.tokens(self.a.run('state')), view.LIMIT + 60)
        whole = self.a.run('item', 'list', '决定').split('\n')
        self.assertEqual([x.split('第 ')[1].split(' ')[0] for x in whole[:84]],
                         [str(n) for n in range(84, 0, -1)])
        self.assertIn('说得很长' * 12, whole[83])      # not cut short, or it would have to be opened

    def test_an_app_that_leaves_out_the_middle_gets_it_in_parts(self):
        self.many('decision', *('决定%02d%s' % (n, '说得很长' * 12) for n in range(60)))
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1').join()
        seen, part = '', 1
        while part:
            said = x.run('item', 'list', '决定', *[part] * (part > 1))
            self.assertLess(len(said.encode()), antigravity.MOST + 1500)
            seen += said
            part = 'band item list 决定 %d' % (part + 1) in said and part + 1
        self.assertGreater(seen.count('还没完'), 0)
        self.assertEqual([n for n in range(60) if '决定%02d说' % n not in seen], [])
        self.assertIn('band item list 决定 2 --all', x.run('item', 'list', '决定', '--all'))

    def test_one_kind(self):
        self.decide('用蓝色')
        self.a.run('item', 'add', '待办', '刷漆')
        self.assertIn('刷漆', self.a.run('item', 'list', '待办'))
        self.assertNotIn('蓝', self.a.run('item', 'list', '待办'))
        self.assertIn('用蓝色', self.a.run('item', 'list', 'decision'))
        self.assertIn('没有条目', self.a.run('item', 'list', '路线图'))
        self.assertIn('只能写', self.a.run('item', 'list', '颜色', code=2))

    def test_the_words_stay_when_it_is_long_ago(self):
        old = self.decide('用蓝色', '--body', '用户：「天空那种蓝」')
        self.a.run('item', 'replace', old, '用红色', '--user', '--body', '用户：「红的」')
        self.a.run('task', 'add', '小事', '--risk', '低')
        self.later(40 * 86400)
        self.a.run('inbox')
        self.a.run('task', 'drop', 1, '不做')
        self.assertIn('天空那种蓝', self.a.run('item', 'show', old))


class Reviews(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join('--role', '开发')
        self.b = self.chat('chatgpt-1').join('--role', '审查')
        self.c = self.chat('claude-3').join('--role', '审查')
        self.first = self.commit('one')

    def deliver(self, risk):
        self.a.run('task', 'add', '活', '--risk', risk)
        i = self.one('SELECT max(id) FROM tasks')[0]
        self.a.run('task', 'claim', i)
        for x in (self.b, self.c):
            x.run('inbox')
        self.a.run('deliver', i, '--commit', self.first)
        return i

    def test_each_says_where_it_looks_hardest_before_either_is_done(self):
        i = self.deliver('高')
        for x in (self.b, self.c):
            said = x.run('inbox')
            self.assertIn('band task note %d "主攻：' % i, said)
            self.assertIn('band task show %d' % i, said)
        self.b.run('task', 'note', i, '主攻：断电以后')
        self.assertIn('主攻：断电以后', self.c.run('task', 'show', i))
        self.b.run('review', i, '--commit', self.first, '--change', '--angle', '断电', '--issue',
                   '挡住：断电丢一笔')
        seen = self.c.run('task', 'show', i)      # still nothing of what was found
        self.assertIn('主攻：断电以后', seen)
        self.assertNotIn('丢一笔', seen)
        self.assertNotIn('丢一笔', self.c.run('item', 'list', '问题'))
        self.assertIn('另一位审查写的', self.c.run('item', 'list', '问题'))

    def test_not_for_one_alone_and_not_again(self):
        self.deliver('一般')
        self.assertNotIn('主攻', self.b.run('inbox') + self.c.run('inbox'))
        i = self.deliver('高')
        self.b.run('inbox')
        self.b.run('review', i, '--commit', self.first, '--change', '--angle', '断电', '--issue', '挡住：丢')
        self.a.run('inbox')
        self.a.run('item', 'fixed', 1, '好了')
        self.a.run('deliver', i, '--commit', self.commit('two'))
        said = self.b.run('inbox')
        self.assertIn('你上次审的是', said)
        self.assertNotIn('主攻', said)


class Shown(Panel):
    def test_the_page_leads_from_one_to_the_other(self):
        for x in '甲乙丙':
            self.a.run('item', 'add', '决定', '名字叫' + x, '--user', '--body', '「%s」' % x)
        for n in (1, 2):
            self.a.run('item', 'replace', n, '--by', 3, '--user')
        self.open()
        self.assertEqual([i['title'] for i in self.project_data()['kept']['Requirements']], ['名字叫丙'])
        old, new = self.look(item=1), self.look(item=3)
        self.assertEqual([old['stand'], old['mood'], old['body']], ['已经被新的取代', 'note', '「甲」'])
        self.assertEqual([[i['title'] for i in x] for x in old['swaps']], [['名字叫丙'], []])
        self.assertEqual([[i['title'] for i in x] for x in new['swaps']], [[], ['名字叫甲', '名字叫乙']])
        self.assertEqual(new['stand'], '定下来的，一直有效')


if __name__ == '__main__':
    unittest.main()
