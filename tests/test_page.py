"""What the page itself does, run in the JavaScript engine that comes with macOS. The browser around
it is a small stand-in (page.js): it knows nothing of layout, nor of how a real one treats keys."""
import html.parser
import json
import os
import re
import subprocess
import tempfile
import unittest

from test_panel import Panel
from util import REPO, until

HERE = os.path.dirname(os.path.realpath(__file__))
JSC = '/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc'
START = """
const A = agent(1, "claude-a"), B = agent(2, "claude-b"), C = agent(1, "claude-c");
const task = { id: 7, title: "画图", parent: null, mood: "busy", owner: "claude-a", stand: "在做", waits: [] };
const p = more => proj("p", [A, B], { tasks: [task], ...more }), q = proj("q", [C]);
const pick = (path, i) => { T.toggle([JSON.stringify([path, i])]); settle(); };
const open = (path, i) => { T.show({ project: path, agent: i }); settle(); };
const press = (box, key, code) => { box.fire("keydown", { key, keyCode: code || 0, shiftKey: false, isComposing: false }); settle(); };
const click = x => { id(x).click(); settle(); };
const same = (is, should) => { if (JSON.stringify(is) !== JSON.stringify(should)) throw new Error("是 " + JSON.stringify(is) + "，应该是 " + JSON.stringify(should) + "\\n" + new Error().stack); };
document.documentElement = {dataset:{}};
globalThis.matchMedia = () => ({matches:true, addEventListener(){}});
start(data([p(), q]));
"""


class Tree(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.top = {'t': 'body', 'a': {}, 'k': []}
        self.open = [self.top]

    def handle_starttag(self, tag, attrs):
        node = {'t': tag, 'a': dict(attrs), 'k': []}
        self.open[-1]['k'].append(node)
        if tag not in ('input', 'br'):
            self.open.append(node)

    def handle_endtag(self, tag):
        self.open.pop()

    def handle_data(self, text):
        if text.strip():
            self.open[-1]['k'].append(text)


@unittest.skipUnless(os.path.exists(JSC), '这台电脑没有自带的 JavaScript 引擎')
class Script(unittest.TestCase):
    def js(self, test):
        with open(os.path.join(REPO, 'forgeband', 'panel.html'), encoding='utf-8') as f:
            page = f.read()
            body = re.search('<body>(.*?)<script', page, re.S).group(1)
            head, script = re.findall('<script[^>]*>(.*?)</script>', page, re.S)
            script = head + '\n' + script
        with open(os.path.join(HERE, 'page.js'), encoding='utf-8') as f:
            browser = f.read()
        tree = Tree()
        tree.feed(body)
        with tempfile.NamedTemporaryFile('w', suffix='.js', encoding='utf-8') as f:
            f.write('const PAGE = %s, SCRIPT = %s;\n' % (json.dumps(tree.top['k']), json.dumps(script))
                    + 'const HEAD = %s;\n' % json.dumps(head) + browser + START + test
                    + '\nprint("fertig");')
            f.flush()
            r = subprocess.run([JSC, f.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=60)
        self.assertEqual(r.stdout.decode(), 'fertig\n')

    def test_saved_light_before_body(self):
        self.js("""
            localStorage.setItem("theme", JSON.stringify("light"));
            document.documentElement = {dataset:{}};
            (0, eval)(HEAD);
            same(document.documentElement.dataset.theme, "light");""")

    def test_theme_and_title(self):
        self.js("""
            same(id("theme").textContent, "切换浅色");
            click("theme"); same(document.documentElement.dataset.theme, "light");
            same(JSON.parse(localStorage.getItem("theme")), "light");
            click("theme"); same(document.documentElement.dataset.theme, "dark");
            refresh(data([q])); same(id("answer").textContent, "都忙完了，随时叫我们");
            refresh(data([proj("q", [{...C, mood:"busy"}])]));
            same(id("answer").textContent, "大家在忙，你先歇会儿");""")

    def test_nobody_is_chosen_at_first(self):
        """Or a letter meant for one project would reach them all."""
        self.js("""
            same([id("send").disabled, id("stop").textContent], [true, "全部停下"]);
            id("body").value = "别动数据库"; press(id("body"), "Enter"); same(posts, []);
            pick("/q", 1); press(id("body"), "Enter");
            same(posts.map(x => x.to), [[{ project: "/q", agents: [1] }]]);""")

    def test_who_left_is_not_replaced_by_anybody_else(self):
        self.js("""
            pick("/p", 1); pick("/p", 2); id("body").value = "接着做";
            refresh(data([proj("p", [B, agent(3, "claude-d")]), q])); press(id("body"), "Enter");
            same(posts.map(x => x.to), [[{ project: "/p", agents: [2] }]]);""")

    def test_half_a_reply_waits_for_its_own_chat(self):
        self.js("""
            open("/p", 1); id("line").value = "写了一半";
            refresh(); same(id("line").value, "写了一半");
            T.show({ project: "/p", task: 7 }); settle(); click("back");
            same(id("line").value, "写了一半");
            open("/p", 2); same(id("line").value, "");      // never to somebody else
            press(document.on.keydown ? id("line") : null, "Escape"); same(id("side").hidden, true);
            open("/p", 1); same(id("line").value, "写了一半");
            refresh(data([proj("p", [B]), q])); same(id("side").hidden, true);      // it left, and is back
            refresh(data([p(), q])); open("/p", 1); same(id("line").value, "写了一半");
            press(id("line"), "Enter"); same(posts.map(x => [x.to, x.body]), [[{ project: "/p", agents: [1] }, "写了一半"]]);
            same(id("line").value, ""); T.hide(); open("/p", 1); same(id("line").value, "");      // sent once""")

    def test_a_new_name_for_a_project_or_a_chat(self):
        self.js("""
            const heading = () => id("projects").querySelectorAll(".title")[0], call = () => heading().querySelector(".bare");
            const folded = heading().parent.open;
            call().click(); same([id("naming").open, id("called").value, heading().parent.open], [true, "p", folded]);
            id("called").value = "分账"; refresh(); same(id("called").value, "分账");
            open("/p", 1); press(id("called"), "Escape"); same(id("side").hidden, false);      // it only closes the question
            answer = () => ({ done: [], bad: ["重名了"] });
            id("called").fire("submit"); settle();
            same([id("naming").open, id("refused").textContent], [true, "重名了"]);
            answer = () => ({ done: ["p"], bad: [] });
            id("called").fire("submit"); settle(); same(id("naming").open, false);
            same(posts.map(x => [x.do, x.to, x.body])[1], ["name", { project: "/p" }, "分账"]);
            click("rename"); T.show({ project: "/p", agent: 2 }); id("called").value = "甲"; id("called").fire("submit"); settle();
            same(posts[2].to, { project: "/p", agents: [1] });      // whom it was asked for""")

    def test_a_reply_that_did_not_get_out_stays(self):
        self.js("""
            answer = () => ({ done: [], bad: ["p（正被别的程序占着，过一会儿再点一次）"] });
            open("/p", 1); id("line").value = "很长的信"; press(id("line"), "Enter");
            same(id("line").value, "很长的信");
            same(id("told").textContent, "没成功的：p（正被别的程序占着，过一会儿再点一次）");""")

    def test_keys_that_belong_to_the_input_of_chinese(self):
        self.js("""
            open("/p", 1); id("line").value = "ni"; press(id("line"), "Enter", 229); same(posts, []);
            press(id("line"), "Escape", 229); same(id("side").hidden, false);""")

    def test_nobody_chosen_any_more_is_not_everybody(self):
        self.js("""
            pick("/q", 1); same(id("stop").textContent, "让选中的停下");
            refresh(data([p(), proj("q", [])]));
            same(id("said").textContent, "选的人里有 1 个已经不在了。");
            click("stop"); same(posts, []);
            same(id("said").textContent, "选的人已经不在了。真要对全部，再点一次。");
            click("stop"); same(posts.map(x => x.to), [{}]);""")

    def test_chosen_anew_it_asks_nothing(self):
        self.js("""
            pick("/q", 1); refresh(data([p(), proj("q", [])]));
            pick("/p", 2); click("stop"); same(posts.map(x => x.to), [[{ project: "/p", agents: [2] }]]);""")

    def test_a_project_that_is_busy_for_a_moment_keeps_who_was_chosen(self):
        self.js("""
            pick("/q", 1);
            refresh(data([p(), { path: "/q", name: "q", agents: [], needs: ["打不开"], broken: "x" }]));
            click("stop"); same(posts.map(x => x.to), [[{ project: "/q", agents: [1] }]]);
            refresh(data([p(), q])); same(id("stop").textContent, "让选中的停下");""")

    def test_what_did_not_get_everywhere_stays_in_the_box(self):
        self.js("""
            pick("/p", 1); pick("/q", 1); id("body").value = "别动数据库";
            answer = () => ({ done: ["p"], bad: ["q（选的人都不在了）"], left: [{ project: "/q", agents: [1] }] });
            world = data([p(), proj("q", [])]);
            press(id("body"), "Enter");
            same(id("said").textContent, "发出去了。没成功的：q（选的人都不在了）");
            same(id("body").value, "别动数据库");""")

    def test_while_something_is_selected_the_page_says_how_old_it_is(self):
        self.js("""
            const was = id("when").textContent, later = data([p({ needs: ["点一下 claude-a"] }), q], NOW + 3600);
            selected = true; refresh(later);
            same([id("when").textContent, id("answer").textContent], [was, "还有任务没完成"]);
            same(document.title, "(1) ForgeBand");      // seen from another window
            selected = false; refresh();
            same([id("when").textContent !== was, id("answer").textContent], [true, "有 1 件事要你管"]);
            refresh(data([p({ needs: ["点一下 claude-a"] }), q], NOW + 3610));
            same(id("answer").textContent, "有 1 件事要你管");""")

    def test_only_what_is_done_is_shortened(self):
        self.js("""
            const n = (word, many) => Array.from({ length: many }, (_, i) => word + i);
            refresh(data([p({ kept: { Requirements: ["用蓝色"], TODO: n("待", 12), Done: n("完", 12) } })]));
            const box = document.querySelectorAll(".lists")[0], lists = box.kids.map(x => x.kids[1].kids.map(li => li.textContent));
            same(box.kids.map(x => x.kids[0].textContent), ["Requirements", "TODO", "Done"]);
            same(lists.map(x => x.length), [1, 12, 9]);
            same(lists[2].slice(-2), ["完7", "更早的还有 4 条"]);
            same(box.parent.kids[0].textContent, "记着的：Requirements 1，TODO 12，Done 12 ");
            refresh(data([p({ kept: { Requirements: [], TODO: ["待"], Done: [] } })]));      // no empty column
            same(document.querySelectorAll(".lists")[0].kids.length, 1);""")

    def test_an_answer_shows_on_a_folded_project(self):
        self.js("""
            refresh(data([p(), proj("q", [agent(1, "claude-c", { said: 9 })]), proj("r", [B])]));
            same(id("projects").kids.map(b => [b.open, b.kids[0].textContent.includes("回你话了")]), [[false, false], [false, true], [false, false]]);
            open("/q", 1); same(id("projects").kids[1].kids[0].textContent.includes("回你话了"), true);      // until it was read""")

    def test_the_limit_of_one_model_belongs_to_one_chat_in_one_project(self):
        self.js("""
            const w = used => ({ account: "小王", minutes: 10080, used, resets: NOW + 9000, at: NOW });
            refresh(data([proj("p", [agent(1, "小王", { quota: [w(99)] })]), proj("q", [agent(4, "小王", { quota: [w(98)] })])]));
            const back = [...id("accounts").all()].filter(n => n.tag === "button");
            same(id("accounts").kids.map(k => k.kids[0].textContent), ["claude", "小王（p）", "小王（q）"]);
            back[1].click(); settle(); same(posts.map(x => [x.do, x.to]), [["back", { account: "小王", project: "/q" }]]);""")


class Clicks(Panel):
    """What the server answers when what was chosen is not there any more, in two projects."""

    def setUp(self):
        super().setUp()
        self.open()
        self.key = self.ask('/')[2].split('"X-Band": "', 1)[1].split('"', 1)[0]
        self.other = self.folder('other')
        self.git('init', '-q', cwd=self.other)

    def click(self, do, to, body=''):
        return json.loads(self.ask('/do', 'POST', json.dumps(
            {'do': do, 'to': to, 'body': body}).encode(), X_Band=self.key)[2])

    def test_all_who_were_chosen_in_one_project_are_gone(self):
        b = self.chat('acme-1')
        b.run('join', cwd=self.other)
        to = [{'project': self.project, 'agents': [1]}, {'project': self.other, 'agents': [1]}]
        b.run('leave', '换人', cwd=self.other)      # after the page was drawn
        self.assertEqual(self.click('send', to, '别动数据库'), {
            'done': ['project'], 'bad': ['other（选的人都不在了）'], 'left': to[1:]})

    def test_a_namesake_elsewhere_is_woken_although_this_one_is_out_of_quota(self):
        x, y = self.chat('acme-1'), self.chat('acme-2')
        for chat, folder, i in ((x, self.project, 2), (y, self.other, 1)):
            chat.run('join', cwd=folder)
            chat.run('inbox', cwd=folder)
            self.click('name', {'project': folder, 'agents': [i]}, '小王')
        x.run('usage', '模型7d:99:%d' % (self.t + 5 * 86400))      # the limit of its own model
        y.run('state', cwd=self.other)
        y.run('end', cwd=self.other)
        self.later(700)
        self.click('send', {'project': self.other, 'agents': [1]}, '接着做')
        found = {p['name']: p for p in json.loads(self.ask()[2])['projects']}
        self.assertIn('额度用完', found['project']['agents'][1]['words'])
        self.assertNotIn('额度用完', found['other']['agents'][0]['words'])
        until(lambda: any('acme-2' in w for w in self.woken()), 25)


SIMS = """
const sim_ = (name, more) => ({ name, mood: "busy", state: "在用", words: ["甲（一）登记着：量内存"], on: true, cpu: 6.6, bytes: 3.5 * 2 ** 30, crash: [], facts: [["编号", [name]], ["系统", ["iOS 27.3"]], ["开着的应用", []]], ...more });
const seen = (devices, more) => ({ ok: true, good: NOW, at: NOW, devices, needs: [], off: [], taken: [], all: { cpu: 91, memory: 44, bytes: 64 * 2 ** 30, busy: true, sims: [22.6, 14 * 2 ** 30] }, ...more });
const looked = s => { globalThis.sims = s; T.look(); settle(); };
start(data([q]));
const says = (where, ...parts) => parts.forEach(x => { if (!id(where).textContent.includes(x)) throw new Error("没有「" + x + "」：" + id(where).textContent); });
"""


class Sims(unittest.TestCase):
    """The simulators on the page. What it is told is made up."""
    js = Script.js

    def test_each_and_all_together(self):
        self.js(SIMS + """
            looked(seen([sim_("手机"), sim_("手表", { on: false, mood: "open", state: "登记着，还没开" })], { off: ["旧的一", "旧的二"] }));
            says("sims", "91%", "共 64 GB", "很忙", "其中模拟器合计：CPU 23%，内存 14.0 GB", "手机", "在用；甲（一）登记着：量内存",
                "CPU 7%，内存 3.5 GB", "登记着，还没开", "另有 2 台关着", "旧的一、旧的二", "iOS 27.3");
            says("few", "模拟器 1 台开着，CPU 23%");
            same([id("few").hidden, id("taken").hidden, id("needs").hidden], [false, true, true]);
            looked(seen([]));
            says("sims", "没有开着的模拟器");
            same(id("few").hidden, true);""")

    def test_what_the_user_has_to_see_to(self):
        self.js(SIMS + """
            looked(seen([sim_("手机", { crash: ["甲", "乙"] })], { needs: ["手机 上撞车了"] }));
            says("needs", "手机 上撞车了");
            same([id("answer").textContent, document.title], ["有 1 件事要你管", "(1) ForgeBand"]);
            looked(seen([sim_("手机")]));
            same([id("needs").hidden, document.title], [true, "ForgeBand"]);""")

    def test_who_took_what_stays_until_it_is_read(self):
        """It is known by when it was, not by the words: those get a date after midnight."""
        self.js(SIMS + """
            const one = { at: NOW, text: "甲接手了手机" }, two = { at: NOW + 5, text: "乙接手了手机" };
            looked(seen([], { taken: [one] }));
            says("taken", "甲接手了手机");
            looked(seen([], { taken: [one] }));
            same(id("taken").hidden, false);
            id("taken").querySelector("button").click(); settle();
            same(id("taken").hidden, true);
            looked(seen([], { taken: [{ ...one, text: "说法变了" }] }));
            same(id("taken").hidden, true);
            looked(seen([], { taken: [two, one] }));
            says("taken", "乙接手了手机");
            same(id("taken").textContent.includes("甲"), false);
            says("sims", "一天内谁接手了谁的", "甲接手了手机");""")

    def test_a_page_of_an_older_dashboard(self):
        """It would draw what a newer one sends as [object Object]. It loads itself again instead."""
        self.js(SIMS + """
            looked(seen([sim_("手机")]));
            globalThis.run = "another";
            looked(seen([], { taken: [{ other: "shape" }] }));
            same([reloads, id("taken").hidden, id("sims").textContent.includes("手机")], [1, true, true]);
            id("body").value = "写了一半";
            refresh();
            same([reloads, id("lost").hidden], [1, false]);
            says("lost", "换了新版", "复制下来");
            id("body").value = "";
            refresh();
            same(reloads, 2);""")

    def test_nobody_answers(self):
        self.js(SIMS + """
            looked(seen([sim_("手机", { mood: "lost", state: "不知道有没有人在用" })], { ok: false, all: null }));
            says("sims", "现在查不到模拟器的情况，上次查到是", "只有登记过的", "不知道有没有人在用");
            const was = id("sims").textContent;
            looked(null);
            same(id("sims").textContent, was);""")

    def test_nobody_looks(self):
        self.js(SIMS + """
            looked(seen([])); const was = globalThis.looks;
            document.hidden = true; T.look(); settle();
            same(globalThis.looks, was);
            document.hidden = false; T.look(); settle();
            same(globalThis.looks, was + 1);""")


if __name__ == '__main__':
    unittest.main()
