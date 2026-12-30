"""The board: short, signed, nothing twice, and the user has the last word."""
import json
import os
import re
import unittest

from test_page import Script
from test_panel import Panel
from util import until

LIST = '关任务时会连临时文件夹一起删，差点丢了清单'


class Board(Panel):
    """One team makes ForgeBand (self.project: what is shared lies in it), another only uses it."""

    def setUp(self):
        super().setUp()
        self.env['BAND_LOCAL'] = os.path.join(self.project, '.local')
        self.a.run('state')
        self.other = self.folder('other')
        self.git('init', '-q', cwd=self.other)
        self.x, self.y = (self.elsewhere(n) for n in ('acme-1', 'acme-2'))

    def elsewhere(self, name):
        chat = self.chat(name)
        run = chat.run
        chat.run = lambda *args, **k: run(*args, **dict({'cwd': self.other}, **k))
        return chat.join('--role', '开发')

    def show(self):
        self.open()
        self.key = re.search(r'"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)

    def board(self):
        return json.loads(self.ask()[2])['board']

    def rule(self, n, body='', state=None):
        return json.loads(self.ask('/do', 'POST', json.dumps({'do': 'board', 'body': body, 'to': {
            'remark': n, 'state': state}}).encode(), X_Band=self.key)[2])

    def test_everybody_signs(self):
        self.x.run('board', 'say', LIST)
        self.y.run('board', 'vote', 1)
        self.a.run('board', 'vote', 1, '--down')
        out = self.a.run('board', 'list')
        self.assertIn('1｜%s｜赞 1 踩 1｜还没定｜%s（other）' % (LIST, self.x.name), out)
        self.show()
        r = self.board()[0]
        self.assertEqual((r['by'], r['up'], r['down']), tuple([self.x.name + '（other）', [
            self.y.name + '（other）'], [self.a.name + '（project）']]))
        self.assertNotIn('acme-1', json.dumps(r).replace(self.x.name, ''))      # no session's number
        name = json.loads(self.ask('/do', 'POST', json.dumps({'do': 'name', 'body': '小甲', 'to': {
            'project': self.other, 'agents': [1]}}).encode(), X_Band=self.key)[2])
        self.assertEqual(name['bad'], [])
        self.assertEqual(self.board()[0]['by'], '小甲（other）')

    def test_who_wrote_it_hears_of_an_answer_once(self):
        self.x.run('board', 'say', LIST)
        self.a.run('board', 'answer', 1, '下一版改')
        self.assertNotIn('有人回了', self.y.run('inbox'))      # not its own
        out = self.x.run('inbox')
        self.assertIn('你在留言板写的第 1 条「关任务时会连临时文件夹一…」有人回了。%s（project）：下一版改' % self.a.name, out)
        self.assertNotIn('有人回了', self.x.run('inbox'))
        self.show()
        self.later(5)
        self.rule(1, '好', 'yes')
        self.assertIn('有人回了。用户：要做，好', self.x.run('inbox'))
        self.assertNotIn('有人回了', self.a.run('inbox').replace('留言板第', ''))
        self.assertEqual(self.x.run('board', 'list').count('下一版改'), 1)

    def test_what_the_user_decided_is_not_taken_back_as_a_letter(self):
        """The tool told it in the user's name; the decision would stand all the same."""
        self.env['BAND_XCRUN'] = '/usr/bin/false'
        self.show()
        for n, tongue in enumerate(('zh', 'en'), 1):
            with open(os.path.join(self.env['BAND_LOCAL'], 'settings.json'), 'w') as f:
                json.dump({'language': tongue}, f)
            self.x.run('board', 'say', (LIST, 'The numbers on the map are too small')[n - 1])
            self.rule(n, '好', 'yes')
            self.a.run('device', 'ask', 'iPhone SE iOS 26.%d' % n, '--for', 'small screen')
            for do, to in (('ask', {'ask': n, 'state': 'no'}), ('send', {
                    'project': self.project, 'agents': [1]})):
                self.ask('/do', 'POST', json.dumps({'do': do, 'body': 'hello', 'to': to}).encode(),
                         X_Band=self.key)
            talk = self.look(agent=1)['talk'][-3:]
            self.assertEqual([m['unseen'] for m in talk], [False, False, True], talk)

    def test_a_broken_board_keeps_nobody_from_its_letters(self):
        self.x.run('board', 'say', LIST)
        self.y.run('send', '--to', self.x.name, '看一下')
        with open(os.path.join(self.env['BAND_LOCAL'], 'machine.db'), 'wb') as f:
            f.write(b'no database at all' * 99)
        self.assertIn('看一下', self.x.run('inbox'))

    def test_one_vote_each_and_none_for_oneself(self):
        self.x.run('board', 'say', LIST)
        self.assertIn('不用投', self.x.run('board', 'vote', 1, code=2))
        self.assertIn('没有第 7 条', self.y.run('board', 'vote', 7, code=2))
        for args, now in (((), '赞 1 踩 0'), ((), '赞 1 踩 0'), (('--down',), '赞 0 踩 1')):
            self.assertIn(now, self.y.run('board', 'vote', 1, *args))

    def test_nothing_twice(self):
        self.x.run('board', 'say', LIST)
        for again in (LIST, LIST + '。', '  ' + LIST.replace('，', ' ')):
            out = self.y.run('board', 'say', again, code=2)
            self.assertIn('1｜' + LIST, out)
            self.assertNotIn('--other', out)
            self.y.run('board', 'say', again, '--other', code=2)      # there is nothing to weigh
        near = '关任务时把临时文件夹一起删了，差点丢了日志'
        self.assertIn('--other', self.y.run('board', 'say', near, code=2))
        self.assertIn('第 2 条', self.y.run('board', 'say', near, '--other'))
        self.assertIn('第 3 条', self.y.run('board', 'say', '额度的数更新得太慢'))

    def test_one_short_line(self):
        for bad in ('', '  ', '……', '长' * 81, 'a\x1b[31mb'):
            self.x.run('board', 'say', bad, code=2)
        self.x.run('board', 'say', '长' * 80)
        self.x.run('board', 'say', 'A letter is short, so there may be more of them ⚠️ ' + 'x' * 250)
        self.x.run('board', 'say', 'x' * 321, code=2)
        self.x.run('board', 'say', '-', stdin='两行\n变一行\n')
        self.assertIn('3｜两行 变一行｜', self.x.run('board', 'list'))

    def test_the_user_decides_and_the_makers_hear_of_it(self):
        self.x.run('board', 'say', LIST)
        self.assertIn('只有做 ForgeBand 的团队', self.y.run('board', 'answer', 1, '不关我事', code=2))
        self.assertIn('还没定', self.a.run('board', 'answer', 1, '修好了', '--done', code=2))
        self.show()
        self.assertEqual(self.rule(1, '先说说怎么改')['done'], [self.a.name])
        out = self.a.run('inbox')
        self.assertIn(LIST, out)
        self.assertIn('用户说：先说说怎么改', out)
        self.a.run('board', 'answer', 1, '不大的先放一周再删')
        self.assertEqual(self.rule(1, '', 'yes')['bad'], [])
        self.assertIn('用户定了：要做。', self.a.run('inbox'))
        self.a.run('board', 'answer', 1, '换上了', '--done')
        r = self.board()[0]
        self.assertEqual((r['state'], r['stand']), ('done', '做完了'))
        self.assertEqual([(x['by'], x['stand'], x['body']) for x in r['replies']], [
            ('', '', '先说说怎么改'), (self.a.name + '（project）', '', '不大的先放一周再删'),
            ('', '要做', ''), (self.a.name + '（project）', '做完了', '换上了')])
        self.assertNotIn(LIST, self.x.run('board', 'list'))
        self.assertIn('用户：先说说怎么改', self.x.run('board', 'list', '--all'))
        self.assertNotIn(LIST, self.x.run('inbox'))      # only the makers get letters about it

    def test_only_a_part_of_it(self):
        """The user: between yes and no there is "only this part", and it says which."""
        self.x.run('board', 'say', LIST)
        self.show()
        self.assertIn('error', self.rule(1, ' ', 'part'))
        self.assertEqual(self.board()[0]['state'], 'open')
        self.rule(1, '只做清单，别的先不做', 'part')
        self.assertIn('用户定了：只做部分。只做清单，别的先不做', self.a.run('inbox'))
        self.assertIn('只做部分，只做清单，别的先不做', self.x.run('inbox'))      # who wrote it
        self.assertIn(LIST, self.x.run('board', 'list'))      # it is still to do
        self.a.run('board', 'answer', 1, '清单换上了', '--done')
        self.assertEqual(self.board()[0]['state'], 'done')

    def test_what_the_page_sends_is_looked_at(self):
        self.x.run('board', 'say', LIST)
        self.show()
        for n, body, state in ((1, '', None), (1, 'x', 'done'), (9, 'x', None), ('x', 'x', None)):
            self.assertIn('error', self.rule(n, body, state))
        self.assertEqual(self.board()[0]['replies'], [])

    def test_nobody_makes_it_here(self):
        """A tool that only came as a copy: what the user decides is kept, and it says who heard."""
        self.env['BAND_LOCAL'] = os.path.join(self.folder('alone'), '.local')
        self.x.run('board', 'say', LIST)
        self.show()
        self.assertIn('写这条的 %s 下次收信会看到' % self.x.name, self.rule(1, '是哪一步')['bad'][0])
        self.assertIn('用户：是哪一步\n要回他：band board answer 1', self.x.run('inbox'))
        self.x.run('board', 'answer', 1, '交付以后')      # who wrote it may answer, not more
        self.assertIn('只有做', self.x.run('board', 'answer', 1, '好了', '--done', code=2))
        self.assertNotIn('有人回了', self.x.run('inbox'))      # not its own words
        self.assertEqual(self.board()[0]['replies'][1]['by'], self.x.name + '（other）')
        self.x.run('leave', '走了')
        self.assertIn('没有 AI', self.rule(1, '', 'no')['bad'][0])
        self.assertEqual(self.board()[0]['state'], 'no')

    def test_a_sandbox_asks_somebody_outside(self):
        shared = os.path.join(self.project, '.local', 'machine.db')
        self.x.run('board', 'say', LIST)
        os.chmod(shared, 0o444)
        self.y.run('inbox')
        self.assertIn('太长', self.y.run('board', 'say', '长' * 81, code=2))      # known at once
        self.assertIn('代办', self.y.run('board', 'vote', 1))
        self.later(1)
        self.assertIn('代办', self.y.run('board', 'say', '额度的数更新得太慢'))
        self.assertIn(LIST, self.y.run('board', 'list'))
        os.chmod(shared, 0o644)
        self.show()      # it does what sandboxes ask for, too
        until(lambda: len(self.board()) == 2, 25)
        self.assertEqual(self.board()[0]['up'], [self.y.name + '（other）'])
        out = self.y.run('inbox')
        self.assertIn('留言板：第 1 条你投了赞', out)
        self.assertIn('留言板：第 2 条写上去了', out)
        self.assertNotIn('设备', out)

    def test_a_word_about_it_once_a_day(self):
        said = lambda: '今天只提这一次' in self.x.run('inbox')
        self.assertFalse(said())
        self.later(3601)
        self.assertEqual([said(), said()], [True, False])
        self.later(86401)
        self.assertEqual([said(), said()], [True, False])
        self.later(80000)
        self.x.run('board', 'say', LIST)      # it knows
        self.later(80000)
        self.assertFalse(said())


class OnThePage(unittest.TestCase):
    js = Script.js

    def page(self, test):
        self.js("""
            const remark = (n, more) => ({ id: n, at: NOW + n, body: "第" + n + "件", by: "甲（q）", state: "open", stand: "还没定", up: [], down: [], replies: [], ...more });
            const board = (...all) => refresh({ ...data([p(), q]), board: all });
            const rows = () => id("board").querySelectorAll(".remark").map(r => r.querySelector(".name").textContent.split(" 条 ")[1]);
            const look = n => { id("board").querySelectorAll(".remark").find(r => r.textContent.includes("第" + n + "件")).click(); settle(); };
            """ + test)

    def test_the_list(self):
        self.page("""
            same(id("board").hidden, true); go("#board");
            same([id("board").hidden, id("project").hidden, id("write").hidden, id("answer").textContent], [false, true, true, "还没有人留言"]);
            board(remark(1), remark(2, { up: ["乙（p）", "丙（p）"], down: ["丁（q）"] }), remark(3, { state: "yes", stand: "要做" }), remark(4, { state: "no", stand: "不做" }));
            same([rows(), id("answer").textContent, id("many").textContent], [["第2件", "第1件", "第3件", "第4件"], "有 2 条留言可以定", "留言板 2"]);
            const all = id("board").textContent; for (const x of ["赞 2", "踩 1", "赞：乙（p）、丙（p）", "踩：丁（q）", "甲（q）", "定完的 1 条", "不做"]) if (!all.includes(x)) throw new Error("没有" + x + all);""")

    def test_answering_and_deciding(self):
        self.page("""
            board(remark(1), remark(2)); go("#board"); look(1); same([id("whose").textContent, id("board").querySelector(".name").textContent], ["第 1 条 第1件", "第 2 条 第2件"]);
            same(["yes", "no", "hold", "resume", "rename", "reply"].map(x => id(x).hidden), [false, false, true, true, true, false]);
            id("line").value = "怎么改"; send(id("line")); same(posts.pop(), { do: "board", to: { remark: 1, state: null }, body: "怎么改" }); same(id("line").value, "");
            click("yes"); same(posts.pop(), { do: "board", to: { remark: 1, state: "yes" }, body: "" });
            id("line").value = "太麻烦"; click("no"); same(posts.pop(), { do: "board", to: { remark: 1, state: "no" }, body: "太麻烦" });
            send(id("line")); same(posts, []);      // nothing written, nothing decided
            id("line").value = "写了一半"; look(2); same(id("line").value, ""); look(1); same(id("line").value, "写了一半");
            board(remark(1, { state: "yes", stand: "要做", replies: [{ at: NOW, by: "", stand: "要做", body: "快点" }] })); same([id("yes").hidden, id("no").hidden, id("talk").textContent.includes("定了：要做。快点")], [true, false, true]);
            go("#sims"); same([id("side").hidden, id("board").hidden], [true, true]);
            go("#board"); look(1); board(); same(id("side").hidden, true);""")

    def test_only_a_part_wants_a_word_about_which(self):
        self.page("""
            board(remark(1)); go("#board"); look(1); same(id("part").hidden, false);
            click("part"); same([posts, id("told").textContent.includes("做哪部分")], [[], true]);
            id("line").value = "只做清单"; click("part"); same(posts.pop(), { do: "board", to: { remark: 1, state: "part" }, body: "只做清单" });
            board(remark(1, { state: "part", stand: "只做部分" }), remark(2)); T.hide();
            same([rows(), id("answer").textContent, id("board").textContent.includes("只做部分")], [["第2件", "第1件"], "有 1 条留言可以定", true]);""")

    def test_all_read_at_once(self):
        self.page("""
            const said = n => remark(n, { replies: [{ at: NOW + 60, by: "乙（p）", stand: "", body: "改好了" }] });
            const told = () => id("board").textContent.split("回你话了").length - 1, all = () => id("board").querySelectorAll("button").find(b => b.textContent === "全部已读");
            board(said(1), said(2), remark(3)); go("#board"); same(told(), 2);
            all().click(); settle(); same([told(), !!all()], [0, false]);
            board(said(1), said(2), remark(3)); same(told(), 0);      // and it stays so
            board(remark(1, { replies: [{ at: NOW + 90, by: "乙（p）", stand: "", body: "又改了" }] }), said(2)); same([told(), !!all()], [1, true]);""")

    def test_something_new_shows_on_the_tab_until_it_was_seen(self):
        self.page("""
            const news = () => id("many").title.includes("有新的留言");
            same(news(), false); board(remark(1)); same(news(), true);
            go("#board"); same(news(), false); go("#/p"); same(news(), false);
            board(remark(1, { replies: [{ at: NOW + 50, by: "", stand: "", body: "我自己写的" }] })); same(news(), false);
            board(remark(1, { replies: [{ at: NOW + 60, by: "乙（p）", stand: "", body: "改好了" }] })); same(news(), true);
            const told = () => id("board").textContent.includes("回你话了");
            go("#board"); same([news(), told()], [false, true]); look(1); T.hide(); same(told(), false);""")


for name in [n for n in dir(Panel) if n.startswith('test_')]:
    setattr(Board, name, None)


if __name__ == '__main__':
    unittest.main()
