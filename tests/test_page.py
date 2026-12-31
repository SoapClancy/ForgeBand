"""What the page itself does, run in the JavaScript engine that comes with macOS. The browser around
it is a small stand-in (page.js): it knows nothing of layout, nor of how a real one treats keys."""
import html
import html.parser
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from test_panel import Panel
from util import REPO, Case, until      # first: it says where the package is

from forgeband import base, cli, panel, people

HERE = os.path.dirname(os.path.realpath(__file__))
PACKAGE = os.path.dirname(os.path.realpath(panel.__file__))
JSC = '/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc'
START = """
const A = agent(1, "claude-a"), B = agent(2, "claude-b"), C = agent(1, "claude-c");
const task = { id: 7, title: "画图", parent: null, mood: "busy", owner: "claude-a", stand: "在做", waits: [] };
const p = more => proj("p", [A, B], { tasks: [task], ...more }), q = proj("q", [C]);
const pick = (path, i) => { T.toggle([JSON.stringify([path, i])]); settle(); };
const open = (path, i) => { T.show({ project: path, agent: i }); settle(); };
const answered = () => document.querySelectorAll(".tab").map(t => [t.textContent, t.title.includes("回你话了")]);
const press = (box, key, code, more) => { box.fire("keydown", { key, keyCode: code || 0, metaKey: false, ctrlKey: false, isComposing: false, ...more }); settle(); };
const send = (box, code) => press(box, "Enter", code, { metaKey: true });
const click = x => { id(x).click(); settle(); };
const ways = () => id("ways").querySelectorAll("button").map(b => b.dataset.key), way = k => { id("ways").querySelectorAll("button").find(b => b.dataset.key === k).click(); settle(); };
const same = (is, should) => { if (JSON.stringify(is) !== JSON.stringify(should)) throw new Error("是 " + JSON.stringify(is) + "，应该是 " + JSON.stringify(should) + "\\n" + new Error().stack); };
document.documentElement = ROOT;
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
    def js(self, test, root=None):
        """`root`: what the page itself was given, such as the time zone."""
        with open(os.path.join(REPO, 'forgeband', 'panel.html'), encoding='utf-8') as f:
            page = panel.written(f.read())
            body = re.search('<body>(.*?)<script', page, re.S).group(1)
            head, script = re.findall('<script[^>]*>(.*?)</script>', page, re.S)
            script = head + '\n' + script
        with open(os.path.join(HERE, 'page.js'), encoding='utf-8') as f:
            browser = f.read()
        tree = Tree()
        tree.feed(body)
        with tempfile.NamedTemporaryFile('w', suffix='.js', encoding='utf-8') as f:
            f.write('const PAGE = %s, SCRIPT = %s;\n' % (json.dumps(tree.top['k']), json.dumps(script))
                    + 'const WORDS = %s, SKILL = %s;\n' % (json.dumps(dict(
                        panel.prompts(), folder='/tool')), json.dumps(skill('/tool')))
                    + 'const HEAD = %s, ROOT = %s;\n' % (json.dumps(head), json.dumps(
                        root or {'dataset': {}})) + browser + START + test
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
            same(id("theme").title, "换成浅色");
            click("theme"); same([id("theme").title, id("theme").textContent], ["换成深色", ""]); same(document.documentElement.dataset.theme, "light");
            same(JSON.parse(localStorage.getItem("theme")), "light");
            click("theme"); same(document.documentElement.dataset.theme, "dark");
            go("#/q"); same(id("answer").textContent, "都忙完了，随时叫我们");
            refresh(data([proj("q", [{...C, mood:"busy"}])]));
            same(id("answer").textContent, "大家在忙，你先歇会儿");""")

    def test_times_in_the_zone_the_user_chose(self):
        for zone, is_, soon, far in (('Asia/Tokyo', '23:00', '明天 00:30', '1月4日周日 00:30'),
                                     ('America/New_York', '09:00', '今天 10:30', '1月3日周六 10:30'),
                                     ('Not/AZone', None, None, None)):      # then as this computer has it
            self.js("""
                const at = Date.UTC(2026, 0, 1, 15, 30) / 1000;
                Date.now = () => (at - 5400) * 1000;
                refresh(data([proj("p", [agent(1, "claude-a", { said: 0, quota: [{ minutes: 300, used: 5, resets: at, at: at - 9000, warn: 80, full: 95, account: "claude" }, { minutes: 10080, used: 5, resets: at + 2 * 86400, at: at - 9000, warn: 95, full: 98, account: "claude" }] })])], at - 5400));
                const [is, soon, far] = %s, all = id("accounts").textContent + id("when").textContent;
                if (is && !(id("when").textContent.startsWith(is + " ") && all.includes(soon) && all.replace(/日 周/, "日周").includes(far))) throw new Error(all);
                same(id("when").textContent.endsWith(%s), true);""" % (
                    json.dumps([is_, soon, far]), json.dumps(zone)),
                    {'dataset': {'zone': zone}})

    def test_another_zone_or_language_is_chosen_for_the_whole_computer(self):
        self.js("""
            same([id("zones").hidden, id("language").textContent], [true, "EN"]);
            click("zone"); same([id("zones").hidden, document.activeElement === id("seek")], [false, true]);
            const rows = () => id("places").querySelectorAll(".place"), ids = () => rows().map(r => r.dataset.zone);
            same(ids(), ["", "Asia/Shanghai", "Asia/Tokyo", "Europe/London", "America/New_York", "America/Los_Angeles", "UTC"]);
            const seek = x => { id("seek").value = x; id("seek").fire("input"); }, key = (k, more) => id("seek").fire("keydown", { key: k, ...more });
            for (const [x, z] of [["东京", "Asia/Tokyo"], ["日本", "Asia/Tokyo"], ["los ang", "America/Los_Angeles"], ["New_York", "America/New_York"], ["巴黎", "Europe/Paris"], ["法国", "Europe/Paris"], ["kathm", "Asia/Kathmandu"], ["开罗", "Africa/Cairo"], ["维也纳", "Europe/Vienna"], ["波士顿", "America/New_York"], ["悉尼", "Australia/Sydney"]]) { seek(x); same([x, ids()], [x, [z]]); }
            seek("美国"); same(ids().slice(0, 2), ["America/New_York", "America/Los_Angeles"]);
            for (const x of ["新德里", "胡志明市", "河内", "吉隆坡", "马尼拉", "斯德哥尔摩"]) { seek(x); same([x, ids().length], [x, 1]); }      // the name of the zone may be the old one
            seek("美"); if (rows().length < 2 || rows().length > 50) throw new Error(rows().length);
            seek("没有这个地方"); same([ids(), id("places").textContent.includes("没找到")], [[], true]); key("Enter"); same(posts, []);
            seek(""); key("ArrowDown"); key("ArrowDown"); key("Enter", { isComposing: true }); same(posts, []); key("Enter"); settle();
            same([posts.pop(), id("zones").hidden], [{ do: "choose", to: { name: "zone", value: "Asia/Tokyo" }, body: "" }, true]);
            click("zone"); key("Escape"); same([id("zones").hidden, document.activeElement === id("zone")], [true, true]);
            click("zone"); id("seek").fire("pointerdown"); same(id("zones").hidden, false); id("answer").fire("pointerdown"); same(id("zones").hidden, true);
            click("zone"); rows()[0].click(); settle(); same(posts.pop().to, { name: "zone", value: "" });
            click("language"); same(posts.pop(), { do: "choose", to: { name: "language", value: "en" }, body: "" });""")

    def test_which_ai_it_is_shows_beside_its_name(self):
        """Also when the user gave it another name, and when it has left. The name stays as it is."""
        self.js("""
            const faces = where => where.querySelectorAll(".face").map(f => [f.title, f.dataset.letter]);
            refresh(data([proj("p", [agent(1, "小明", { provider: "chatgpt" }), agent(2, "claude-b"), agent(3, "gemini-c", { provider: "gemini" })])]));
            go("#/p"); const rows = id("project").querySelectorAll("tr").slice(1);
            same(rows.map(r => faces(r)), [[["chatgpt", "C"]], [["claude", "C"]], [["gemini", "G"]]]);
            same(rows[0].querySelectorAll(".link")[0].textContent, "小明");
            const said = { id: 1, at: NOW, body: "留言", by: "chatgpt-x-y（q）", state: "open", stand: "还没定", up: ["小明（p）"], down: [], replies: [{ at: NOW, by: "小明（p）", body: "好", stand: "" }, { at: NOW, by: "", body: "做", stand: "做" }] };
            refresh({ ...data([proj("p", [agent(1, "小明", { provider: "chatgpt" })])]), board: [said] }); go("#board");
            id("board").querySelectorAll(".remark")[0].click(); settle();
            same(faces(id("facts")), [["chatgpt", "C"], ["chatgpt", "C"]]);
            same(id("talk").querySelectorAll(".stamp").map(faces), [[["chatgpt", "C"]], []]);""")

    def test_the_pictures_come_from_the_apps_on_this_computer(self):
        """A missing app is no trouble: then it is a letter."""
        self.addCleanup(panel.icons.cache_clear)
        for path, found in (('/none.icns', []), ('/System/Library/CoreServices/CoreTypes.bundle/'
                                                'Contents/Resources/GenericApplicationIcon.icns', ['claude'])):
            panel.icons.cache_clear()
            with mock.patch.object(people.adapters()['claude'], 'ICON', path, create=True), \
                    mock.patch.object(people.adapters()['chatgpt'], 'ICON', None, create=True), \
                    mock.patch.object(people.adapters()['antigravity'], 'ICON', None, create=True):
                out = json.loads(html.unescape(panel.icons()))
            self.assertEqual(list(out), found)
            for x in out.values():
                self.assertTrue(x.startswith('data:image/png;base64,iVBOR'), x[:40])

    def test_a_picture_that_is_not_where_it_usually_is(self):
        self.addCleanup(panel.icons.cache_clear)
        with tempfile.TemporaryDirectory() as home:
            app = os.path.join(home, 'Applications/Some.app/Contents')
            os.makedirs(app + '/Resources')
            with open(app + '/Info.plist', 'wb') as f:
                plistlib.dump({'CFBundleIconFile': 'Mine'}, f)
            with mock.patch.dict(os.environ, HOME=home):
                self.assertEqual(panel.drawn('/Applications/Some.app/Contents/Resources/x.icns'),
                                 app + '/Resources/Mine.icns')
        real = panel.picture
        def slow(path):
            if 'Claude' in path:
                raise OSError
            return b'x'
        for slot, read, there in (1, slow, False), (1, lambda path: b'x', False), (2, lambda path: b'x', True):
            with mock.patch.object(panel, 'picture', read), \
                    mock.patch.object(panel, 'drawn', lambda usual: usual):
                found = json.loads(html.unescape(panel.icons(slot)))
            self.assertEqual(('chatgpt' in found, 'claude' in found), (True, there))      # not the others, and it is tried again

    def test_the_picture_that_is_sharp_enough(self):
        def part(wide):
            data = b'\x89PNG' + bytes(12) + wide.to_bytes(4, 'big') + b'end'
            return b'icon' + (len(data) + 8).to_bytes(4, 'big') + data
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, 'x.icns')
        for wides, best in ((1024, 32, 128, 256), 128), ((16, 32), 32), ((64, 128), 64):
            with open(path, 'wb') as f:
                f.write(b'icnsSIZE' + b'ARGB' + (12).to_bytes(4, 'big') + b'more' + b''.join(map(part, wides)))
            self.assertEqual(panel.picture(path), part(best)[8:])

    def test_a_program_from_before_the_page_is_named(self):
        self.js('same([id("stale").hidden, id("tool").hidden], [false, true]);')      # nobody filled it in

    def test_nobody_is_chosen_at_first(self):
        """Or a letter meant for one project would reach them all."""
        self.js("""
            same([id("send").disabled, id("stop").textContent, id("stop").hidden], [true, "停下", false]);
            id("body").value = "别动数据库"; send(id("body")); same(posts, []);
            pick("/q", 1); send(id("body")); same(posts, []);      // nor one of a project that is not on the page
            go("#/q"); id("body").value = "别动数据库"; send(id("body"));
            same(posts.map(x => x.to), [[{ project: "/q", agents: [1] }]]);""")

    def test_who_left_is_not_replaced_by_anybody_else(self):
        self.js("""
            pick("/p", 1); pick("/p", 2); id("body").value = "接着做";
            refresh(data([proj("p", [B, agent(3, "claude-d")]), q])); send(id("body"));
            same(posts.map(x => x.to), [[{ project: "/p", agents: [2] }]]);""")

    def test_one_picture_at_a_time_of_the_one_who_was_clicked(self):
        self.js("""
            const hand = (job, text, who, more) => Object.assign({ job, text, who, task: null, do: "在办", at: NOW }, more);
            const todo = (n, more) => Object.assign({ id: n, title: "任务" + n, parent: null, mood: "busy", owner: "a", stand: "在做", waits: [] }, more);
            const work = { tasks: [todo(1), todo(2, { mood: "wait", stand: "等 b 审", waits: ["b"] }), todo(3, { owner: null, mood: "open", stand: "没人做" })] };
            const both = more => [agent(1, "a", { mood: "busy", words: "在干活", hands: [hand("own", "任务1", null, { task: 1, do: "在做" })] }),
              agent(2, "b", Object.assign({ mood: "busy", words: "在干活", hands: [hand(null, "看看颜色", "a"), hand("review", "任务2", "a", { task: 2, do: "在审" })] }, more)), agent(3, "c", { mood: "busy", words: "在干活" })];
            refresh(data([proj("p", both(), work), proj("q", both(), work)]));
            const row = n => document.querySelectorAll("tr").find(r => r.querySelector(".name") && r.querySelector(".name").textContent === n);
            const now = () => [document.querySelectorAll(".map").length, document.querySelectorAll("tr").filter(r => r.matches(".shown")).map(r => r.querySelector(".name").textContent),
              document.querySelectorAll(".job").map(j => j.title || j.textContent), id("side").hidden, id("project").textContent.includes("还没人接的任务 1")];
            const first = [1, ["a"], ["任务1", "任务2"], true, true], second = [1, ["b"], ["任务2", "看看颜色"], true, true];
            same(now(), first);      // at first whoever has a task
            row("b").click(); settle(); same(now(), second);
            refresh(); same(now(), second);      // and it stays when the page is drawn again
            row("c").click(); settle(); same(now(), [1, ["c"], ["手上没有登记着的事"], true, true]);
            go("#/q"); same(now(), first); go("#/p"); same(now()[1], ["c"]);      // each project has its own
            document.querySelectorAll(".node")[0].click(); settle(); same([id("side").hidden, id("whose").textContent.includes("c")], [false, true]);
            row("b").click(); settle(); same([now()[1], id("whose").textContent.includes("b")], [["b"], true]);      // an open talk goes along
            T.hide(); row("a").querySelector(".name").click(); settle(); same([now()[1], id("side").hidden], [["a"], false]);
            T.hide(); row("b").click(); refresh(data([proj("p", [both()[0]], work)])); same(now(), first);      // it left""")

    def test_checked_agents_share_the_picture_and_task(self):
        self.js("""
            const sharedTask = { id: 7, title: "共享任务", parent: null, mood: "wait", owner: "a", stand: "等审查", waits: ["b"], since: null };
            const agents = [agent(1, "a"), agent(2, "b"), agent(3, "c")];
            refresh(data([proj("p", agents, { tasks: [sharedTask] }), proj("q", [agent(1, "q")])]));
            const jobs = () => document.querySelectorAll(".job").map(e => e.title || e.textContent);
            pick("/p", 2); same(jobs(), ["共享任务"]);
            pick("/p", 1); same(jobs(), ["共享任务"]);
            same(document.querySelectorAll(".map")[0].querySelectorAll(".node").length, 4);
            document.querySelector(".job").click(); settle(); same(id("side").hidden, false);
            T.hide(); pick("/p", 2); same(jobs(), ["共享任务"]);
            pick("/p", 1); same(jobs(), ["共享任务"]);
            go("#/q"); same(jobs(), []); go("#/p"); same(jobs(), ["共享任务"]);
        """)

    def test_select_all_merges_letters_but_keeps_different_ones(self):
        self.js("""
            const hand = (letter, text) => ({ letter, text, job: null, task: null, do: "在办来信", who: "c", at: NOW });
            const agents = [agent(1, "a", { hands: [hand(8, "共享来信"), hand(9, "同样文字")] }),
              agent(2, "b", { hands: [hand(8, "共享来信"), hand(10, "同样文字")] }), agent(3, "c")];
            refresh(data([proj("p", agents)]));
            const all = document.querySelectorAll("input").find(e => e.dataset.key === "every/p");
            all.fire("change"); settle();
            same(document.querySelectorAll(".job").map(e => e.title), ["共享来信", "同样文字", "同样文字"]);
            same(id("choose").textContent, "选了 3 个");
            document.querySelectorAll("input").find(e => e.dataset.key === "every/p").fire("change"); settle();
            same(document.querySelectorAll(".job").map(e => e.title), ["共享来信", "同样文字"]);
            same(id("choose").textContent, "选人");
        """)

    def test_selected_picture_shows_all_tasks_without_changing_single_picture(self):
        self.js("""
            const tasks = Array.from({ length: 10 }, (_, i) => ({ id: i + 1, title: "任务" + i, owner: "a", mood: "busy", stand: "在做", waits: [], parent: null }));
            refresh(data([proj("p", [agent(1, "a"), agent(2, "b")], { tasks })]));
            same(document.querySelectorAll(".job").length, 6);
            pick("/p", 1); same(document.querySelectorAll(".job").length, 10);
            pick("/p", 2); same(document.querySelectorAll(".job").length, 10);
            pick("/p", 1); same(document.querySelectorAll(".job").map(e => e.textContent), ["手上没有登记着的事"]);
            pick("/p", 2); same(document.querySelectorAll(".job").length, 6);
        """)

    def test_relationship_labels_and_nodes_can_be_brought_forward(self):
        self.js("""
            const todo = { id: 7, title: "共享任务", owner: "a", mood: "wait", stand: "等审查", waits: ["b"], parent: null };
            refresh(data([proj("p", [agent(1,"a"), agent(2,"b")], {tasks:[todo]})]));
            pick("/p",1);pick("/p",2);
            const box = () => document.querySelector(".map");
            const measure = () => { const b = box(); [b,...b.querySelectorAll(".node"),...b.querySelectorAll(".job")].forEach(e=>e.getBoundingClientRect=()=>({left:0,right:200,top:0,bottom:100,width:200,height:100})); resized.get(b)([{target:b}]); };
            measure(); const labels = () => box().querySelectorAll(".relation");
            same(labels().length,2); labels()[0].click();
            same(labels().map(e=>e.classList.contains("front")),[true,false]);
            const key=labels()[0].dataset.key; refresh();measure();
            same(labels().find(e=>e.dataset.key===key).classList.contains("front"),true);
            labels()[1].focus(); labels()[1].fire("focusin");same(labels()[1].classList.contains("front"),true);
            const focusedKey=labels()[1].dataset.key; refresh();measure();same(document.activeElement.dataset.key,focusedKey);
            box().querySelector(".job").click();settle();measure();
            same([id("side").hidden,box().querySelector(".job").classList.contains("front")],[false,true]);
            same(labels().some(e=>e.classList.contains("front")),false);
        """)

    def test_whose_answer_it_waits_for_is_in_the_picture(self):
        self.js("""
            const wrote = (letter, task, who) => ({ letter, task, who, text: "信" + letter });
            const todo = (id, more) => Object.assign({ id, title: "任务" + id, parent: null, mood: "off", owner: "a", stand: "做到一半", waits: [] }, more);
            refresh(data([proj("p", [agent(1, "a", { asked: [wrote(7, 1, "b"), wrote(8, null, "b"), wrote(8, null, "c"), wrote(9, 2, "b")] }), agent(2, "b"), agent(3, "c")],
              { tasks: [todo(1), todo(2, { mood: "ok", stand: "审过了，等它自己收尾" })] })]));
            same(document.querySelectorAll(".job").map(j => [j.title, j.textContent.includes("等回信")]), [["任务1", true], ["任务2", false], ["信8", true], ["信9", true]]);
            same(document.querySelectorAll(".node").length, 3);      // a, b once, and c
            same(document.querySelectorAll("tr").find(r => r.querySelector(".name")).querySelector(".now").textContent.includes("手上 2 件"), true);""")

    def test_approved_and_not_closed_waits_for_itself(self):
        self.js("""
            const one = more => { refresh(data([proj("p", [agent(1, "a", { mood: "wait", words: "在等：真机测试" }), agent(2, "b")], { tasks: [{ id: 5, title: "擦窗", parent: null, mood: "ok", owner: "a", stand: "审过了，等它自己收尾", waits: [], since: NOW - 720, why: null, ...more }] })])); return [document.querySelector(".job").textContent, document.querySelectorAll(".node").map(n => n.textContent)]; };
            let [job, nodes] = one(); same([job.includes("12 分钟前审过"), job.includes("它说"), nodes], [true, false, ["a", "它自己在等：真机测试"]]);
            [job] = one({ why: "等用户试过" }); same(job.includes("它说：等用户试过"), true);
            globalThis.job = { owner: "a", stand: "审过了，等它自己收尾", mood: "ok", since: NOW - 720, why: "等用户试过" }; T.show({ project: "/p", task: 5 }); settle();
            same(id("facts").textContent.includes("只差它自己收尾它说：等用户试过"), true);""")

    def test_local_and_remote_each_mean_themselves(self):
        self.js("""
            const shop = proj("shop", [agent(2, "b")], { far: "box:/srv/shop", needs: ["定一下"] }), both = data([proj("p", [agent(1, "a")]), shop]);
            const names = () => id("tabs").children.map(t => t.textContent), on = () => id("mode").children.filter(c => c.className === "on").map(c => c.textContent), side = n => { id("mode").children[n].click(); settle(); };
            refresh(both); same([names(), on(), id("mode").textContent.includes("1")], [["p"], ["本地"], true]);      // something waits over there
            side(0); same([names(), on()], [["p"], ["本地"]]);      // it is the one on the page: nothing happens
            side(1); side(1); same([names().length, names()[0].includes("shop"), on(), id("project").hidden], [1, true, ["云端"], false]);
            side(0); same([names(), on()], [["p"], ["本地"]]);
            location.hash = "#/shop"; refresh(both); same(on(), ["云端"]);      // a link leads there
            refresh(data([proj("p", [agent(1, "a")])])); side(0); side(1);
            same([id("project").hidden, id("answer").textContent.includes("云端还没有项目")], [true, true]);""")

    def test_what_it_is_doing(self):
        self.js("""
            const hand = (text, more) => Object.assign({ job: null, text, who: "a", task: null, do: "在办来信", at: NOW }, more);
            const said = (more, tasks) => { refresh(data([proj("p", [agent(1, "a", more)], { tasks: tasks || [] })])); const r = document.querySelectorAll("tr").find(r => r.querySelector(".name")); return r.querySelector(".now").textContent; };
            const busy = { mood: "busy", words: "在干活" }, off = { mood: "off", words: "歇着" };
            same(said(busy), "在干活没登记在做什么");      // nobody noted it down: it says so
            same(said({}), "空闲，叫得醒");
            same(said({ ...busy, hands: [hand("看颜色")] }), "在干活在办来信：看颜色");
            same(said({ ...busy, away: ["甲", "乙"] }), "在干活手上有 甲、乙 的事");      // the same chat is in others too
            same(said({ ...off, hands: [hand("画图", { job: "own", do: "做到一半" })] }), "歇着画图");      // the words before say how far
            same(said({ ...busy, hands: [hand("画图", { job: "own", task: 7, do: "在做" })] }), "在干活在做：任务 7 画图");
            same(said({ ...off, hands: [hand("看颜色", { do: "看了，没办完" })] }), "歇着看了，没办完：看颜色");
            same(said({ ...busy, hands: [hand("没看过的", { at: null, do: "来信，还没看" })] }), "在干活没登记在做什么");
            same(said({ ...busy, hands: [hand("看颜色"), hand("没看过的", { at: null })] }), "在干活　手上 2 件在办来信：看颜色");
            const t = { id: 1, title: "T", parent: null, mood: "fix", owner: "a", stand: "要修改", waits: [] };
            said({}, [t]); same(document.querySelectorAll("tr").some(r => r.textContent.includes("负责人")), false);      // nobody leads the others
            // its task is not counted twice, and one that somebody else has is
            const fix = hand("T", { job: "fix", task: 1, do: "在改" }), jobs = () => document.querySelectorAll(".job").length;
            same([said({ ...busy, hands: [fix] }, [t]), jobs()], ["在干活在改：任务 1 T", 1]);
            same([said({ ...busy, hands: [fix, hand("看颜色")] }, [{ ...t, owner: "别人" }]), jobs()], ["在干活　手上 2 件在改：任务 1 T", 2]);
            // a letter opens where it stands, one with work to do opens the task
            said({ ...busy, hands: [hand("很长的信", { letter: 7 }), hand("另一封", { letter: 8 })] });
            const whole = () => document.querySelectorAll(".job").map(j => !!j.querySelector(".whole")), tap = n => { document.querySelectorAll(".job")[n].click(); settle(); };
            same(whole(), [false, false]); tap(0); same([whole(), id("side").hidden], [[true, false], true]);
            refresh(); same(whole(), [true, false]); tap(0); same(whole(), [false, false]);
            said({ ...busy, hands: [{ ...fix, letter: 9 }] }, [{ ...t, owner: "别人" }]); tap(0); same(id("side").hidden, false);""")

    def test_only_what_it_has_not_seen_can_be_taken_back(self):
        self.js("""
            const m = (id, more) => ({ id, at: NOW, body: "第" + id + "句", mine: false, state: "看到了", unseen: false, back: false, ...more });
            globalThis.talk = [m(5), m(6, { mine: true, state: "" }), m(7, { state: "撤回了", back: true }), m(8, { state: "还没看", unseen: true })];
            open("/p", 1);
            const lines = () => id("talk").kids.map(k => [k.className, k.querySelectorAll("button").map(b => b.textContent)]);
            same(lines(), [["user", []], ["", []], ["user back", []], ["user", ["撤回"]]]);
            id("line").value = "别的话"; id("talk").querySelector("button").click(); settle();
            same(posts, [{ do: "unsend", to: { project: "/p", agents: [1], letter: 8 }, body: "" }]);
            same([id("line").value, id("told").textContent], ["别的话", "撤回了，它看不到这句了。"]);
            globalThis.answer = () => ({ done: [], bad: ["撤不了：它已经看到了"] });
            id("talk").querySelector("button").click(); settle();
            same(id("told").textContent, "撤不了：它已经看到了");""")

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
            send(id("line")); same(posts.map(x => [x.to, x.body]), [[{ project: "/p", agents: [1] }, "写了一半"]]);
            same(id("line").value, ""); T.hide(); open("/p", 1); same(id("line").value, "");      // sent once""")

    def test_a_new_name_for_a_project_or_a_chat(self):
        self.js("""
            click("retitle"); same([id("naming").open, id("called").value], [true, "p"]);
            id("called").value = "分账"; refresh(); same(id("called").value, "分账");
            open("/p", 1); press(id("called"), "Escape"); same(id("side").hidden, false);      // it only closes the question
            answer = () => ({ done: [], bad: ["重名了"] });
            go("#/q"); id("called").fire("submit"); settle();
            same([id("naming").open, id("refused").textContent], [true, "重名了"]);
            answer = () => ({ done: ["p"], bad: [] });
            id("called").fire("submit"); settle(); same(id("naming").open, false);
            same(posts.map(x => [x.do, x.to, x.body])[1], ["name", { project: "/p" }, "分账"]);      // which it was asked for
            go("#/p"); open("/p", 1); click("rename"); T.show({ project: "/p", agent: 2 }); id("called").value = "甲"; id("called").fire("submit"); settle();
            same(posts[2].to, { project: "/p", agents: [1] });""")

    def test_what_was_written_and_chosen_stays_with_its_project(self):
        self.js("""
            pick("/p", 1); id("body").value = "给 p 的"; open("/p", 2);
            go("#/q");
            same([id("side").hidden, id("body").value, id("send").disabled, id("choose").textContent], [true, "", true, "选人"]);
            id("body").value = "给 q 的"; go("#sims"); same([id("write").hidden, id("project").hidden, id("accounts").hidden, id("sims").hidden], [true, true, true, false]);
            go("#/p"); same([id("body").value, id("choose").textContent, id("sims").hidden], ["给 p 的", "选了 1 个", true]);
            send(id("body")); same(posts.map(x => [x.to, x.body]), [[[{ project: "/p", agents: [1] }], "给 p 的"]]);
            go("#/q"); same(id("body").value, "给 q 的"); go("#/p"); same(id("body").value, "");""")

    def test_a_letter_that_is_under_way_when_the_page_is_turned(self):
        self.js("""
            pick("/p", 1); id("body").value = "只发一次"; id("body").fire("keydown", { key: "Enter", metaKey: true });
            location.hash = "#/q"; T.draw(world, true); settle();
            go("#/p"); same([posts.length, id("body").value], [1, ""]);""")

    def test_the_address_says_which_page(self):
        self.js("""
            const on = () => document.querySelectorAll(".tab").filter(t => t.getAttribute("aria-current")).map(t => t.textContent);
            same([location.hash, on()], ["#/p", ["p"]]);
            go("#/q"); refresh(data([proj("a", [A]), p(), q])); same(on(), ["q"]);      // a new one before it moves nothing
            location.hash = ""; T.draw(world, true); same([location.hash, on()], ["#/q", ["q"]]);      // the last one seen
            const far = { ...proj("我的 项目#1%", [A]) };
            refresh(data([far, q])); same(on(), ["q"]);
            go(document.querySelectorAll(".tab")[0].getAttribute("href")); same([location.hash, on()], ["#/%E6%88%91%E7%9A%84%20%E9%A1%B9%E7%9B%AE#1%25", ["我的 项目#1%"]]);
            refresh(data([q])); same(on(), ["q"]); refresh(data([q, far])); same(on(), ["我的 项目#1%"]);      // it could not be read for a moment
            refresh(data([])); same([on(), id("write").hidden, id("answer").textContent.slice(0, 5)], [[], true, "还没有项目"]);
            go("#sims"); same([on(), id("answer").textContent], [["模拟器"], "正在看模拟器…"]);""")

    def test_what_needs_the_user_elsewhere_shows_on_its_tab(self):
        self.js("""
            refresh(data([p(), proj("q", [C], { needs: ["点一下 claude-c", "合并"] })]));
            same([id("answer").textContent, id("needs").hidden, document.title], ["还有任务没完成", true, "(2) ForgeBand"]);
            const t = document.querySelectorAll(".tab")[1]; same([t.textContent, t.title.startsWith("2 件事要你管")], ["q2", true]);
            go("#/q"); same([id("answer").textContent, id("needs").textContent], ["有 2 件事要你管", "点一下 claude-c合并"]);
            refresh({ ...data([p(), q]), wrong: "项目名单读不出来" });
            for (const at of ["#/p", "#sims"]) { go(at); same(id("needs").textContent, "项目名单读不出来"); }""")

    def test_stopping_only_what_is_on_the_page(self):
        self.js("""
            const off = (name, more) => proj(name, [agent(1, "x", { paused: true, mood: "off" })], { paused: true, together: true, ...more });
            const there = () => ["stop", "continue"].filter(x => !id(x).hidden), names = () => ["claude-a", "claude-b", "claude-c"].filter(n => id("ways").textContent.includes(n));
            same(there(), ["stop"]); click("stop");      // nobody chosen: there is nothing to ask, only to warn
            same([id("asking").open, id("question").textContent, ways(), names(), document.activeElement === id("never"), posts], [true, "停下p？", [], ["claude-a", "claude-b"], true, []]);
            click("never"); same([id("asking").open, posts], [false, []]);
            click("stop"); click("sure"); same([id("asking").open, posts.map(x => [x.do, x.to])], [false, [["stop", { project: "/p", known: [1, 2] }]]]);
            pick("/p", 1); click("stop"); same([id("sure").hidden, ways()], [true, ["some", "here"]]);
            way("some"); same([id("sure").hidden, names()], [false, ["claude-a"]]); click("sure"); same(posts[1].to, { project: "/p", agents: [1], known: [1] });
            refresh(data([off("p"), off("q")])); same([there(), id("answer").textContent], [["continue"], "都停下了，你点继续才会接着做"]);
            pick("/p", 1); click("continue"); same([id("asking").open, posts[2].do, posts[2].to], [false, "continue", { project: "/p" }]);      // going on needs no warning
            refresh(data([off("p"), q])); same(there(), ["continue"]); go("#/q"); same(there(), ["stop"]);
            for (const x of posts) same(x.to.project, "/p");""")

    def test_nobody_is_stopped_whom_the_warning_did_not_name(self):
        self.js("""
            click("stop"); refresh(data([proj("p", [A, B, agent(3, "claude-neu")]), q]));
            click("sure"); same([posts, id("asking").open, id("ways").textContent.includes("claude-neu"), id("ways").textContent.includes("名单变了")], [[], true, true, true]);
            click("sure"); same(posts.map(x => x.to), [{ project: "/p", known: [1, 2, 3] }]);
            click("stop"); refresh(data([proj("p", [A]), q])); click("sure"); same(posts.length, 2);      // fewer is no surprise
            click("stop"); refresh(data([proj("p", [agent(1, "claude-a", { paused: true })], { paused: true, together: true }), q]));
            click("sure"); same([posts.length, id("asking").open, id("said").textContent], [2, false, "它们已经停了。"]);
            refresh(data([p(), q])); click("stop"); go("#/q"); click("sure"); same([posts.length, id("asking").open], [2, false]);      // another project is on the page by now""")

    def test_the_list_of_limits_keeps_its_shape(self):
        self.js("""
            const w = (minutes, used, more) => ({ account: "claude", minutes, used, resets: NOW + 9000, at: NOW, ...more });
            const rows = quota => { refresh(data([proj("p", [agent(1, "a", { quota })])])); return id("accounts").querySelectorAll(".gauge").map(r => r.kids.length + r.kids[0].textContent + r.kids[2].textContent); };
            same(rows([w(10080, 28), w(300, 65)]), ["55 小时65%", "5每周28%"]);      // the short one first, however they come
            same(rows([w(300, 100), w(10080, 28)]), ["55 小时100%", "5每周28%"]);
            same(rows([w(300, 65, { resets: NOW - 5 }), w(10080, 28, { resets: null })]), ["55 小时—", "5每周28%"]);
            const says = (d, words) => { refresh(data([proj("p", [agent(1, "a", { quota: [w(300, 28, { resets: d / 1000 })] })])], d / 1000 - 60)); same([words, id("accounts").textContent.includes(words)], [words, true]); };
            says(new Date(2027, 1, 6, 9, 5).getTime(), "2月6日 周六 09:05 恢复");
            const d = new Date(); d.setHours(23, 9, 0, 0); says(d.getTime(), "今天 23:09 恢复"); d.setDate(d.getDate() + 1); says(d.getTime(), "明天 23:09 恢复");""")

    def test_money_where_there_are_no_windows(self):
        self.js("""
            const end = Date.UTC(2027, 2, 1) / 1000, w = money => ({ account: "claude", minutes: 44640, used: 98.5, resets: end, at: end - 14 * 86400, money });
            const says = (money, now = end - 14 * 86400) => { refresh(data([proj("p", [agent(1, "a", { quota: [w(money)] })])], now)); return id("accounts").querySelectorAll(".gauge").map(r => r.textContent); };
            const [bar, spent] = says([984.65, 1000, "usd"]);      // February has 28 days
            same([bar.startsWith("每月"), bar.includes("时间过了 50%"), spent], [true, true, "本月花了 $984.65，上限 $1000.00，还剩 $15.35"]);
            same(says([12.5, null, "usd"]), ["本月花了 $12.50，没有上限"]);
            same(says([12, 50, "credit"])[1], "本月花了 12 点，上限 50 点，还剩 38 点");
            same(says([984.65, 1000, "usd"], end + 60).length, 1);      // the month is over""")

    def test_how_much_of_the_time_has_passed(self):
        self.js("""
            const says = (minutes, left, now = NOW) => { refresh(data([proj("p", [agent(1, "a", { quota: [{ account: "claude", minutes, used: 40, resets: left === null ? null : NOW + left, at: NOW }] })])], now));
              const row = id("accounts").querySelector(".gauge"), line = row.querySelector("b"); return [row.kids[3].textContent, line && line.style.left, row.title.includes("竖线是时间")]; };
            same(says(300, 3.75 * 3600), ["时间过了 25%", "25%", true]);
            same(says(10080, 1.4 * 86400), ["时间过了 80%", "80%", true]);
            same(says(300, 3.75 * 3600, NOW + 3600), ["时间过了 45%", "45%", true]);      // the same reading, an hour later
            same(says(300, 5 * 3600), ["时间过了 0%", "0%", true]);
            same(says(300, 5 * 3600 + 600), ["时间过了 0%", "0%", true]);      // its clock is a little ahead
            same([says(300, -5), says(300, null)], [["", null, false], ["", null, false]]);      // nobody knows""")

    def test_words_to_copy_are_filled_in(self):
        self.js("""
            go("#prompts"); const card = name => id("texts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === name);
            const says = name => card(name).querySelector("pre").textContent, tap = (name, what) => { card(name).querySelectorAll("button").find(b => b.textContent === what).click(); settle(); };
            const set = (x, v, type) => { id(x).value = v; id(x).fire(type || "change"); settle(); };
            same([id("prompts").hidden, id("project").hidden, id("answer").textContent], [false, true, "要跟它们说什么？"]);
            same(says("审查").includes("`/tool/band -C /p join --role 审查`"), true);
            same([card("接替另一个聊天").querySelector("button").disabled, id("who").value], [true, ""]); set("who", "claude-b"); same(says("接替另一个聊天").includes("join --takeover claude-b`"), true);
            same(says("直接做").includes("（在这里写）"), true); set("aim", "修好 {who} 的 $& 按钮", "input"); same(says("直接做").split("\\n")[0], "做这件事：修好 {who} 的 $& 按钮");
            tap("审查", "复制"); same(copied, [says("审查")]);
            set("where", "/q"); same([id("who").value, card("接替另一个聊天").querySelector("button").disabled], ["", true]);      // that one is not here
            refresh(data([p(), proj("q", [C], { gone: ["claude-weg"] })])); same(id("who").textContent.includes("claude-weg（已交班）"), true);
            set("who", "claude-weg"); same(says("接替另一个聊天").includes("--takeover claude-weg`"), true); refresh(); same(id("where").value, "/q");
            set("where", ""); same([id("folder").hidden, id("whoever").hidden, card("审查").querySelector("button").disabled], [false, true, true]);
            set("folder", "/Users/x/我的 项目/", "input"); same(says("审查").includes("-C '/Users/x/我的 项目' join"), true);
            same([card("接替另一个聊天").querySelector("button").disabled, card("忘了规则").querySelector("pre").textContent.includes("`/tool/band -C '/Users/x/我的 项目' rules`")], [true, true]);
            same(card("重装 skill").querySelector("pre").textContent, SKILL);
            id("mode").children[1].click(); same([id("where").value, id("folder").value], ["", ""]);
            set("folder", "/Users/x", "input"); same(card("审查").querySelector("button").disabled, true);
            set("folder", "work-vm:/home/me/app", "input"); same(says("审查").includes("-C work-vm:/home/me/app join"), true);
            for (const c of id("texts").querySelectorAll("pre")) same([c.textContent, /\\{(band|folder|aim)\\}/.test(c.textContent.replaceAll("{who} 的", ""))], [c.textContent, false]);""")

    def test_words_go_to_the_box_and_the_user_sends_them(self):
        self.js("""
            go("#prompts");
            const card = id("texts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === "问进度");
            card.querySelectorAll("button").find(b => b.textContent === "发给一个…").click(); settle();
            same([posts, location.hash, id("write").hidden, id("body").value.startsWith("现在怎么样了"), id("choose").textContent], [[], "#/p", false, true, "选人"]);
            for (const name of ["同意合并", "同意推送", "重装 skill"]) { go("#prompts"); same(id("texts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === name).querySelectorAll("button").length, 1); }""")

    def test_words_for_everybody_choose_everybody(self):
        self.js("""
            go("#/q"); go("#prompts"); id("where").value = "/p"; id("where").fire("change"); settle();
            const put = (name, to) => { id("texts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === name).querySelectorAll("button").find(b => b.textContent === to).click(); settle(); };
            put("今天先到这里", "发给全体…");
            same([posts, location.hash, id("choose").textContent], [[], "#/p", "选了 2 个"]);
            same(id("body").value.startsWith("今天先到这里。"), true);
            send(id("body")); same(posts.map(x => x.to), [[{ project: "/p", agents: [1, 2] }]]);
            pick("/p", 1); pick("/p", 2); go("#prompts"); put("问进度", "发给一个…"); same(id("choose").textContent, "选人");      // the others leave it to the user""")

    def test_who_does_what_and_what_to_say_to_them(self):
        """The picture on top: each role opens beside the page, with the words that go with it."""
        self.js("""
            go("#prompts"); const role = name => id("team").querySelectorAll(".node").find(e => e.querySelector("b").textContent === name);
            const names = () => id("facts").querySelectorAll(".words").map(c => c.querySelector("b").textContent), says = () => id("facts").querySelector("pre").textContent;
            same(id("team").querySelectorAll(".node").length, 10); role("审查").click(); settle();
            same([id("side").hidden, id("whose").textContent, id("talk").hidden, id("reply").hidden, role("审查").className], [false, "审查", true, true, "node shown front"]);
            same(names(), ["审查", "第二个审查", "卡住了，换个角度看", "再审一遍，省着点"]); same(says().includes("`/tool/band -C /p join --role 审查`"), true);
            same([...measured].filter(e => e === id("team").querySelector(".map")).length, 1);      // else its lines are gone
            id("facts").querySelectorAll("button").find(b => b.textContent === "开发").click(); settle(); same([id("whose").textContent, id("back").hidden], ["开发", false]);
            id("aim").value = "修好门"; id("aim").fire("input"); settle(); same(says().endsWith("要做的事：修好门"), true);
            id("facts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === "直接做").querySelectorAll("button").find(b => b.textContent === "发给一个…").click(); settle();
            same([location.hash, id("side").hidden, id("body").value.startsWith("做这件事：修好门")], ["#/p", true, true]);
            for (const page of ["#commands", "#models"]) { go(page); same(id("team").hidden, true); }""")

    def test_one_kind_of_words_at_a_time(self):
        self.js("""
            go("#prompts"); const heads = () => id("texts").querySelectorAll("h3").map(e => e.textContent), tap = name => { id("texts").querySelectorAll(".pill").find(b => b.textContent === name).click(); settle(); };
            same(heads().length, WORDS.groups.length); tap("换人和退出"); same(heads(), ["换人和退出"]); refresh(data([p(), q], NOW + 60)); same(heads(), ["换人和退出"]);
            same(id("texts").querySelectorAll(".tag").map(e => e.textContent), ["贴进它的聊天", "贴进新聊天", "贴进它的聊天"]);      // where they are not all the same
            tap("加人"); same(id("texts").querySelectorAll(".tag").length, 0); tap("全部"); same(heads().length, WORDS.groups.length);
            go("#commands"); same(id("texts").querySelectorAll(".pill").length, 0);""")

    def test_every_role_is_in_the_picture(self):
        """A role without a place there would break the page, one without words would open empty."""
        cards, p = people.role_cards(), panel.prompts()
        team = {t['how']: t['name'] for t in p['team']['texts']}
        self.assertEqual({k: v for k, v in team.items() if k != 'you'},
                         {k: title for k, (title, _) in cards.items()})
        said = [r for g in p['groups'] for t in g['texts'] for r in t['roles']]
        self.assertEqual(set(said), set(team))
        self.assertEqual({t['how'] for g in p['groups'] for t in g['texts']},
                         {'new', 'send', 'all', 'chat', 'terminal'})
        page = base.read(os.path.join(REPO, 'forgeband', 'panel.html'))
        places, ties = (re.search(r'const %s = (.*?);\n' % n, page, re.S).group(1)
                        for n in ('PLACES', 'TIES'))
        self.assertEqual(set(re.findall(r'(\w+): \[', places)), set(team))
        self.assertEqual(set(re.findall(r'"([a-z]+)"', ties)), set(team) - {'sims'})

    def test_what_band_can_do(self):
        self.js("""
            go("#commands"); const rows = () => id("texts").querySelectorAll(".words"), row = name => rows().find(c => c.querySelector("b").textContent === name);
            same([id("prompts").hidden, id("wish").hidden, id("whoever").hidden, id("where").value], [false, true, true, "/p"]);
            same([row("band state").querySelector("pre").textContent, row("band task show 编号").querySelector("pre").textContent], ["/tool/band -C /p state", "/tool/band -C /p task show 编号"]);
            row("band state").querySelectorAll("button").find(b => b.textContent === "复制").click(); settle(); same(copied, ["/tool/band -C /p state"]);
            same(id("texts").querySelectorAll(".verb").find(v => v.kids[0].textContent === "deliver").querySelectorAll("button").length, 0);      // for the AIs only
            go("#prompts"); same([id("wish").hidden, id("whoever").hidden, id("texts").querySelectorAll(".verb").length], [false, false, 0]);""")

    def test_the_models_side_by_side(self):
        """What the page shows is what models.md says, and nothing is drawn anew every second."""
        m = panel.models()
        self.assertEqual((m['makers'], [len(x) for x in m['rows']]),
                         (['claude', 'chatgpt', 'gemini'], [3] * len(m['rows'])))
        for i in range(3):
            column = [x for *_, cells in m['rows'] for x in cells[i]]
            self.assertIn([1, 1], [x['times'] for x in column])      # the one to compare with
            self.assertEqual(column, sorted(column, key=lambda x: -x['times'][1]))      # dearest first
            for x in column:      # both prices say the same, so that one number is enough
                self.assertAlmostEqual(float(x['price'][1]) / float(x['price'][0]), 5)
        self.js("""
            go("#models"); const table = id("texts").querySelector(".models"), of = name => table.querySelectorAll(".model").find(e => e.querySelector("b").textContent === name);
            same([id("prompts").hidden, id("fill").hidden, id("answer").textContent], [false, true, "该选哪个模型？"]);
            same(table.querySelectorAll(".tag").length, 0);
            same(["Opus 5.6", "GPT-6.2 Sol", "Neon"].map(n => of(n).querySelector(".rate").textContent), ["价格 1×", "价格 1×", "价格 1×"]); same(of("Haiku 5.5").querySelector(".rate").textContent, "价格 1/40 – 1/8×");
            refresh(data([p(), q], NOW + 60)); same(id("texts").querySelector(".models") === table, true);
            go("#commands"); same([id("fill").hidden, !!id("texts").querySelector(".models"), id("texts").querySelectorAll(".verb").length > 0], [false, false, true]);
            go("#models"); same(id("texts").querySelectorAll(".models").length, 1);""")

    def test_only_with_command_does_enter_send(self):
        self.js("""
            pick("/p", 1); let kept = 0;
            for (const box of ["body", "line"]) {
                if (box === "line") open("/p", 1);
                id(box).value = "第一行"; press(id(box), "Enter", 0, { preventDefault() { kept++; } }); press(id(box), "Enter", 0, { shiftKey: true, preventDefault() { kept++; } });
                same([posts, id(box).value, kept], [[], "第一行", 0]);      // the browser itself begins a new line
                press(id(box), "Enter", 0, { [box === "body" ? "metaKey" : "ctrlKey"]: true }); same([posts.length, id(box).value], [1, ""]); posts.length = 0;
            }
            open("/p", 1); id("line").value = "按住了"; press(id("line"), "Enter", 0, { metaKey: true, repeat: true }); same(posts, []);
            pick("/p", 1); id("body").value = "x"; send(id("body")); same([posts, id("said").textContent, id("body").value], [[], "还没选发给谁。", "x"]);""")

    def test_a_reply_that_did_not_get_out_stays(self):
        self.js("""
            answer = () => ({ done: [], bad: ["p（正被别的程序占着，过一会儿再点一次）"] });
            open("/p", 1); id("line").value = "很长的信"; send(id("line"));
            same(id("line").value, "很长的信");
            same(id("told").textContent, "没成功的：p（正被别的程序占着，过一会儿再点一次）");""")

    def test_keys_that_belong_to_the_input_of_chinese(self):
        self.js("""
            open("/p", 1); id("line").value = "ni"; send(id("line"), 229); same(posts, []);
            press(id("line"), "Escape", 229); same(id("side").hidden, false);""")

    def test_nobody_chosen_any_more_is_not_everybody(self):
        self.js("""
            pick("/p", 1); click("stop"); same(ways()[0], "some"); click("never");
            refresh(data([proj("p", [B]), q]));
            same(id("said").textContent, "选的人里有 1 个已经不在了。");
            click("stop"); same([posts, ways()], [[], ["here"]]); way("here"); same(posts, []);
            click("sure"); same(posts.map(x => x.to), [{ project: "/p", known: [2] }]);""")

    def test_going_on_asks_when_who_was_chosen_is_gone(self):
        self.js("""
            const off = i => agent(i, "x" + i, { paused: true, mood: "off" }), held = { paused: true, together: true };
            refresh(data([proj("p", [off(1), off(2)], held)])); pick("/p", 1); refresh(data([proj("p", [off(2)], held)]));
            click("continue"); same([posts, ways()], [[], ["here"]]); way("here"); same(posts.map(x => x.to), [{ project: "/p" }]);""")

    def test_chosen_anew_it_asks_nothing(self):
        self.js("""
            pick("/p", 1); refresh(data([proj("p", [B]), q]));
            pick("/p", 2); click("stop"); way("some"); click("sure"); same(posts.map(x => x.to), [{ project: "/p", agents: [2], known: [2] }]);""")

    def test_a_project_that_is_busy_for_a_moment_keeps_who_was_chosen(self):
        self.js("""
            go("#/q"); pick("/q", 1); id("body").value = "写了一半";
            refresh(data([p(), { path: "/q", name: "q", agents: [], needs: ["打不开"], broken: "它说的原因" }]));
            same([id("write").hidden, id("retitle").hidden, id("project").textContent], [true, true, "它说的原因"]);
            refresh(data([p(), q])); same([id("choose").textContent, id("body").value], ["选了 1 个", "写了一半"]);""")

    def test_what_did_not_arrive_stays_in_the_box(self):
        self.js("""
            pick("/p", 1); id("body").value = "别动数据库";
            answer = () => ({ done: [], bad: ["p（正被别的程序占着，过一会儿再点一次）"] });
            send(id("body"));
            same(id("said").textContent, "没成功的：p（正被别的程序占着，过一会儿再点一次）");
            same([id("body").value, id("choose").textContent], ["别动数据库", "选了 1 个"]);""")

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

    def test_each_kind_is_sorted_and_opened_apart(self):
        self.js("""
            const n = (word, many, more) => Array.from({ length: many }, (_, i) => ({ id: i + 1, title: word + i, wait: "", kind: "待办", at: NOW - i, took: null, ...more && more(i) }));
            const parts = () => document.querySelectorAll(".kept"), titles = i => parts()[i].querySelectorAll(".short").map(x => x.textContent.split(" ")[1]), head = i => parts()[i].querySelector(".head");
            const menu = i => head(i).querySelector("select"), flip = i => head(i).querySelector("button"), more = i => parts()[i].kids[2];
            const took = i => ({ took: { time: 60 * i, written: 0, cost: [5, 900, 0.004, 72][i], least: false, back: [0, 0, 3, 1][i], part: false } });
            const kept = { TODO: n("待", 70), Done: n("完", 4, took), Requirements: n("用", 1) };
            refresh(data([p({ kept })]));
            same(parts().map((x, i) => [x.querySelector("h3").textContent, head(i).kids[1].textContent, titles(i).length, !!menu(i), !!flip(i)]), [["TODO", "70", 3, true, true], ["Done", "4", 3, true, true], ["Requirements", "1", 1, false, false]]);
            flip(0).click(); same([titles(0).length, flip(0).textContent, more(0).textContent, titles(1).length], [30, "收起", "显示更多，还有 40 条", 3]);      // only this one
            more(0).click(); refresh(data([p({ kept })], NOW + 60)); same([titles(0).length, more(0).textContent], [60, "显示更多，还有 10 条"]);      // it stays as it was put
            more(0).click(); same([titles(0).length, !!more(0)], [70, false]); flip(0).click(); same([titles(0).length, flip(0).textContent, !!more(0)], [3, "展开", false]);
            const sorts = i => menu(i).kids.map(o => o.value), by = (i, how) => { menu(i).value = how; menu(i).fire("change"); return titles(i); };
            same([sorts(0), sorts(1)], [["new", "old"], ["new", "old", "cost", "time", "written", "back"].filter(x => x !== "written")]);      // only what tells them apart
            same(["cost", "time", "back", "old", "new"].map(how => by(1, how)), [["完1", "完3", "完0"], ["完3", "完2", "完1"], ["完2", "完3", "完0"], ["完3", "完2", "完1"], ["完0", "完1", "完2"]]);
            by(1, "cost"); same([titles(0)[0], JSON.parse(localStorage.getItem("sorts"))], ["待0", { Done: "cost" }]); refresh(data([p({ kept })], NOW + 120)); same([menu(1).value, titles(1)[0]], ["cost", "完1"]);
            const own = n("确", 4, i => ({ mine: i === 2 })); refresh(data([p({ kept: { 等确认: own, TODO: [] } })])); same([parts().length, sorts(0), titles(0)], [1, ["mine", "new", "old"], ["确2", "确0", "确1"]]);      // no empty part
            refresh(data([p({ kept: { 等确认: own.map(r => ({ ...r, mine: true })) } })])); same(sorts(0), ["new", "old"]);
            localStorage.setItem("sorts", JSON.stringify({ TODO: "back" })); refresh(data([p({ kept: { TODO: n("待", 2) } })])); same(menu(0).value, "new");      // nothing here was sent back""")

    def test_nothing_moves_under_an_open_menu(self):
        self.js("""
            const one = t => data([p({ kept: { TODO: [{ id: 1, title: t, wait: "", kind: "待办", at: NOW }, { id: 2, title: "乙", wait: "", kind: "待办", at: NOW - 9 }] } })]), menu = () => document.querySelector(".kept").querySelector("select"), first = () => document.querySelector(".kept").querySelector(".short").textContent.split(" ")[1];
            for (const how of ["pointerdown", "keydown"]) {
              refresh(one("甲")); menu().fire(how); refresh(one("丙")); same(first(), "甲");
              menu().fire("blur"); refresh(one("丙")); same(first(), "丙"); }
            menu().fire("pointerdown"); menu().value = "old"; menu().fire("change"); same(first(), "乙"); refresh(one("丁")); same(document.querySelector(".kept").textContent.includes("丁"), true);
            menu().fire("pointerdown"); const then = Date.now; Date.now = () => then() + 21000; refresh(one("戊")); same(document.querySelector(".kept").textContent.includes("戊"), true); Date.now = then;      // it was left open""")

    def test_each_opens_in_full(self):
        self.js("""
            const card = i => document.querySelectorAll(".card")[i], below = i => [...card(i).querySelectorAll(".small")].map(x => x.textContent);
            const all = { kept: { "等确认": [{ id: 5, title: "换门", wait: "等你确认", kind: "待办", at: NOW, mine: true }], Requirements: [{ id: 4, title: "用蓝色", wait: "", kind: "决定", at: NOW }] }, disputes: [{ id: 6, title: "谁对", at: NOW, says: [{ who: "甲", body: "我" }, { who: "乙", body: "我" }] }],
              sent: [{ at: NOW - 60, body: "快一点", to: [{ id: 99, name: "走了", state: "看到了" }, { id: A.id, name: A.name, state: "看到了" }] }] };
            refresh(data([p(all)]));
            same(document.querySelectorAll(".kept").map(x => x.querySelector("h3").textContent), ["有分歧", "等确认", "Requirements", "你最近发的"]);
            same([below(0), below(1)[0], below(2)[0].startsWith("决定，"), below(3)[0].includes("走了 看到了、")], [["甲：我", "乙：我"], "等你确认", true, true]);
            globalThis.item = { title: "用蓝色", body: "和海一样", stand: "定下来的，一直有效", mood: "note", kind: "决定", who: "claude-a", user: true, at: NOW, closed: null, task: null, swaps: [[], []], says: [{ who: "claude-b", at: NOW, body: "照做" }] };
            card(2).click(); settle(); const said = id("facts").textContent;
            same(["和海一样", "一直有效", "claude-a，你亲口定的", "照做"].filter(x => !said.includes(x)), []);
            same([id("whose").textContent, id("talk").hidden, id("reply").hidden, said.includes("做完"), card(2).className], ["#4 用蓝色", true, true, false, "card shown"]);
            for (const [i, item] of [[1, "5"], [0, "6"]]) { card(i).click(); settle(); same(globalThis.asked.split("item=")[1], item); }
            T.hide(); card(3).click(); settle(); same([id("whose").textContent.includes(A.name), id("talk").hidden], [true, false]);      // its talk has it in full
            T.hide(); all.sent[0].to.pop(); refresh(data([p(all)])); same([card(3).className, card(3).tag], ["card", "div"]);      // nobody there who has it""")

    def test_from_what_was_replaced_to_what_stands(self):
        self.js("""
            refresh(data([p({})]));
            let n = 20;
            const see = swaps => { globalThis.item = { title: "用蓝色", body: "", stand: "已经被新的取代", mood: "note", kind: "决定", who: "claude-a", user: true, state: "closed", at: NOW, closed: NOW, task: null, by: null, says: [], swaps }; T.show({ project: "/p", item: n++ }); settle(); return id("facts").querySelectorAll("dt").map(x => x.textContent).filter(x => ["现在是", "取代了", "被取代", "做完"].includes(x)); };
            same(see([[], []]), ["做完"]); same(see([[], [{ id: 4, title: "用黄色", stand: "" }]]), ["取代了", "做完"]);
            same(see([[{ id: 9, title: "用红色", stand: "" }], []]), ["现在是", "被取代"]);
            id("facts").querySelectorAll("button").find(b => b.textContent === "#9 用红色").click(); settle();
            same(globalThis.asked.split("item=")[1], "9");""")

    def test_the_user_says_whether_it_is_done(self):
        self.js("""
            const all = { kept: { "等确认": [{ id: 5, title: "换门", wait: "等你确认", at: NOW }, { id: 6, title: "擦窗", wait: "等 claude-a 确认", at: NOW }] } };
            refresh(data([p(all)]));
            const it = more => ({ title: "换门", body: "", stand: "等你确认", mood: "wait", kind: "待办", who: "claude-a", user: true, state: "fixed", at: NOW, closed: null, task: null, by: { id: 7, title: "打扫", stand: "已关闭" }, says: [], swaps: [[], []], ...more });
            const see = (i, more) => { globalThis.item = it(more); T.show({ project: "/p", item: i }); settle(); return ["reply", "done", "undone", "talk"].map(x => id(x).hidden); };
            const sends = () => id("reply").querySelector(".go").hidden;
            same(see(6, { user: false }), [true, true, true, true]); same(see(6, { state: "open" }), [true, true, true, true]);
            same([see(5), sends()], [[false, false, false, true], true]);
            same(["yes", "no", "part", "hold", "pass"].map(x => id(x).hidden), [true, true, true, true, true]);
            click("undone"); same([posts, id("told").textContent], [[], "先写一句哪里没做好，再点一次。"]);
            id("line").value = "歪的"; click("undone");
            same(posts, [{ do: "undone", to: { project: "/p", item: 5 }, body: "歪的" }]);
            same([id("line").value, id("told").textContent], ["", "放回 TODO 了。"]);
            id("line").value = "还歪"; send(id("line")); same(posts[1].do, "undone");      // Enter says what is wrong, never that it is done
            click("done"); same(posts[2], { do: "done", to: { project: "/p", item: 5 }, body: "" });
            id("line").value = "写了一半"; see(6, { user: false }); see(5); same(id("line").value, "写了一半");
            open("/p", 1); same([id("done").hidden, id("undone").hidden, sends(), id("line").value], [true, true, false, ""]);
            same(see(5)[0], false); id("facts").querySelectorAll("button").find(b => b.textContent === "任务 7 打扫").click(); settle();
            same([id("whose").textContent, id("reply").hidden], ["任务 1 T", true]);""")

    def test_the_user_puts_the_list_in_order(self):
        """Held for a moment, a row follows the mouse. Only this list changes, and the page remembers it."""
        self.js("""
            let later = []; globalThis.setTimeout = (f, ms) => { later.push([f, ms]); return later.length; }; globalThis.clearTimeout = n => { if (n) later[n - 1] = null; };
            const X = agent(1, "claude-a"), Y = agent(2, "claude-b", { roles: ["审查"] }), Z = agent(3, "claude-c"), W = agent(4, "claude-d"), team = (...a) => refresh(data([proj("p", a), proj("q", [X, Y])]));
            const rows = () => id("project").querySelectorAll("tr").slice(1), names = () => rows().map(r => r.querySelector(".name").textContent.slice(-1)).join("");
            const flat = () => rows().forEach(r => { r.getBoundingClientRect = () => { const top = r.parent.children.indexOf(r) * 40; return { top, height: 40 }; }; });
            const down = (i, more) => { flat(); rows()[i].fire("pointerdown", { button: 0, clientY: i * 40 + 20, ...more }); }, held = () => { const all = later; later = []; all.forEach(x => x && x[1] && x[0]()); }, to = (what, y) => document.on[what] && [...document.on[what]].forEach(f => f({ type: what, clientY: y }));
            document.removeEventListener = (t, f) => { document.on[t] = (document.on[t] || []).filter(x => x !== f); };
            team(X, Y, Z); same(names(), "abc");
            down(0); to("pointermove", 90); held(); to("pointerup", 90); same(names(), "abc");      // pulled at once: no
            down(0); to("pointerup", 20); held(); same([names(), body.className], ["abc", ""]);      // a click
            down(0, { button: 2 }); held(); to("pointermove", 90); to("pointerup", 90); same(names(), "abc");
            down(0); held(); to("pointermove", 110); same(names(), "bca");
            team(X, Y, Z, W); same(names(), "bca");      // nothing is drawn under the hand
            to("pointerup", 110); settle(); same([names(), body.className], ["bcad", ""]);      // who came later: at the end
            down(3); held(); to("pointermove", 1); to("keydown"); same(names(), "dbca"); [...document.on.keydown].forEach(f => f({ type: "keydown", key: "Escape" })); same(names(), "bcad");
            down(3); held(); to("pointercancel"); same(names(), "bcad");
            rows()[0].fire("keydown", { key: "ArrowDown", altKey: true }); same(names(), "cbad"); rows()[0].fire("keydown", { key: "ArrowUp", altKey: true }); rows()[0].fire("keydown", { key: "ArrowDown" }); same(names(), "cbad");
            team(X, Y, W); same(names(), "bad"); team(X, Y, Z, W); same(names(), "cbad");
            T.only.add("开发"); T.draw(world, true); same(names(), "cad"); down(0); held(); to("pointermove", 119); to("pointerup", 119); settle(); same(names(), "adc");
            T.only.clear(); T.draw(world, true); same(names(), "abdc");      // b, not shown then, kept its place
            go("#/q"); same(names(), "ab");""")

    def test_the_user_puts_the_accounts_in_order(self):
        """Held for a moment, a quota card moves in the grid, and the page remembers it per project."""
        self.js("""
            let later = []; globalThis.setTimeout = (f, ms) => { later.push([f, ms]); return later.length; }; globalThis.clearTimeout = n => { if (n) later[n - 1] = null; };
            const X = agent(1, "claude-a", { account: "claude" }), Y = agent(2, "chatgpt-b", { account: "chatgpt" }), Z = agent(3, "gemini-c", { account: "gemini" });
            const show = (...a) => refresh(data([proj("p", a), proj("q", [X, Y])]));
            const cards = () => id("accounts").querySelectorAll(".gauges"), names = () => cards().map(c => c.dataset.account).join(",");
            const flat = () => cards().forEach(c => { c.getBoundingClientRect = () => { const i = c.parent.children.indexOf(c), col = i % 2, row = Math.floor(i / 2); return { left: col * 400, right: col * 400 + 380, top: row * 80, bottom: row * 80 + 70, height: 70 }; }; });
            const down = (i, x, y, more) => { flat(); cards()[i].fire("pointerdown", { button: 0, clientX: x, clientY: y, target: cards()[i], ...more }); };
            const held = () => { const all = later; later = []; all.forEach(x => x && x[1] && x[0]()); };
            const to = (what, x, y) => document.on[what] && [...document.on[what]].forEach(f => f({ type: what, clientX: x, clientY: y, key: what === "keydown" ? "Escape" : undefined }));
            document.removeEventListener = (t, f) => { document.on[t] = (document.on[t] || []).filter(x => x !== f); };
            show(X, Y, Z); same(names(), "claude,chatgpt,gemini");
            down(0, 10, 10); to("pointermove", 500, 10); held(); to("pointerup", 500, 10); same(names(), "claude,chatgpt,gemini");
            down(0, 10, 10); held(); to("pointermove", 500, 10); to("pointerup", 500, 10); settle(); same(names(), "chatgpt,claude,gemini");
            down(2, 10, 90); held(); to("pointermove", 10, 10); to("keydown"); same(names(), "chatgpt,claude,gemini");
            cards()[0].fire("keydown", { key: "ArrowRight", altKey: true }); same(names(), "claude,chatgpt,gemini");
            cards()[2].fire("keydown", { key: "ArrowUp", altKey: true }); same(names(), "claude,gemini,chatgpt");
            same([cards()[0].tabIndex, !!cards()[0].dataset.key], [0, true]);
            const tall = () => { const h = { claude: 140, chatgpt: 60, gemini: 40 }; let y = 0; cards().forEach(c => { const b = { left: 0, right: 380, top: y, bottom: y + h[c.dataset.account], height: h[c.dataset.account] }; y = b.bottom + 14; c.getBoundingClientRect = () => b; }); };
            go("#/p"); show(X, Y, Z); tall(); cards()[0].fire("pointerdown", { button: 0, clientX: 20, clientY: 20, target: cards()[0] }); held();
            const seen = []; for (let y = 20; y <= 240; y += 10) { to("pointermove", 20, y); seen.push(names()); }
            to("pointerup", 20, 240); settle();
            const swaps = seen.filter((s, i) => i && s !== seen[i - 1]).length;
            same([swaps <= 2, names()], [true, "gemini,chatgpt,claude"]);
            go("#/q"); same(names(), "claude,chatgpt");""")

    def test_several_at_once_are_done(self):
        """What is listed counts: one can be left out, and what comes in meanwhile is not in it."""
        self.js("""
            const row = (i, mine) => ({ id: i, title: "事" + i, wait: "", kind: "待办", at: NOW - i, mine }), show = (...some) => refresh(data([p({ kept: { 等确认: some } })]));
            const all = () => document.querySelectorAll("button").find(b => b.textContent === "这几条都做好了"), ticks = () => id("ways").querySelectorAll("input");
            show(row(1, true), row(2, false)); same(!!all(), false);      // one of them opens and has its own button
            show(row(1, true), row(2, false), row(3, true), row(4, true)); all().click(); settle();
            same([id("asking").open, id("question").textContent, ticks().length, id("sure").textContent], [true, "这 3 条都做好了？", 3, "都做好了"]);
            const flip = (n, on) => { ticks()[n].checked = on; ticks()[n].fire("change", {}); };
            [0, 1, 2].forEach(n => flip(n, false)); same(id("sure").disabled, true);
            flip(0, true); flip(2, true); same([id("sure").disabled, posts], [false, []]);
            show(row(1, true), row(3, true), row(4, true), row(5, true));
            click("sure"); same(posts.map(x => [x.do, x.to.project, [...x.to.items].sort()]), [["done", "/p", [1, 4]]]);
            settle(); same(id("asking").open, false);
            all().click(); settle(); click("never"); same([id("asking").open, posts.length], [false, 1]);
            click("stop"); same([id("sure").textContent, id("sure").disabled], ["确认停下", false]);""")

    def test_what_has_a_number_starts_with_it(self):
        """A task and a noted item may have the same one: they never look alike."""
        self.js("""
            const at = NOW, job = { id: 5, title: "擦窗", parent: null, mood: "busy", owner: A.name, stand: "在做", waits: [B.name] }, free = { ...job, id: 6, title: "洗碗", owner: null, waits: [] };
            const hands = [{ job: "own", task: 5, do: "在做", text: "擦窗", who: null, at }], letters = [{ job: "review", task: 9, do: "在审", text: "量尺寸", who: A.name, at, letter: 3 }, { job: null, task: 9, do: "来信，还没看", text: "来信的话", who: A.name, at: null, letter: 4 }];
            const all = proj("p", [{ ...A, mood: "busy", hands }, { ...B, mood: "busy", hands: letters }], { tasks: [job, free], steps: [{ at, who: A.name, id: 8, title: "扫地", sign: "closed", what: "做完了", main: "" }],
              disputes: [{ id: 5, title: "谁对", at, says: [] }], sent: [{ at, body: "快一点", to: [] }],
              kept: { TODO: [{ id: 5, title: "换门", wait: "", kind: "待办", at }], Done: [{ id: 5, title: "擦窗", wait: "", at, task: true }] } });
            refresh(data([all]));
            const texts = (s, more) => document.querySelectorAll(s).map(x => (more ? x.querySelector(more) : x).textContent);
            same(texts(".short"), ["在做：任务 5 擦窗", "在审：任务 9 量尺寸", "任务 5 擦窗", "#5 谁对", "#5 换门", "任务 5 擦窗", "快一点"]);
            same(texts(".step", ".title-of"), ["任务 6 洗碗", "任务 8 扫地"]);
            document.querySelectorAll("tr").find(r => r.querySelector(".name") && r.querySelector(".name").textContent === B.name).click(); settle(); same(texts(".job", ".text").map(x => x.split("　")[0]), ["任务 5 擦窗", "任务 9 量尺寸", "来信的话"]);      // a letter is no task
            open("/p", 1); same(id("facts").querySelectorAll("button").map(b => b.textContent), ["任务 5 擦窗"]);""")

    def test_what_a_task_took(self):
        self.js("""
            refresh(data([p([A, B])]));
            const took = (agent, who, own, model, effort, time, more) => ({ agent, who, provider: who.split("-")[0], own, model, effort, time, ...more });
            const see = job => { globalThis.job = job; T.show({ project: "/p", task: 1 }); settle(); const c = id("facts").querySelectorAll(".cost"); return [c.length, ...(c.length ? [c[0].kids.map(line => line.kids.map(x => x.textContent)), id("facts").textContent] : [])]; };
            same(see({ begun: null, spent: [] }), [0]);
            const all = [took(1, A.name, true, "claude-opus-5-6", "xhigh", 1000, { new: 281000, written: 80000, again: 14269000, cost: 6.7, least: false }),
              took(1, A.name, true, "claude-haiku-5-5", null, 59, { new: 900, written: 20, again: 0, cost: 0, least: true }), took(2, "chatgpt-b", false, null)];
            T.hide(); const [n, lines, said] = see({ begun: NOW - 3700, ended: NOW - 100, spent: all });
            same(lines, [["", "时间", "写出", "新读", "重读", "价格"], [A.name + "　做的"], ["opus-5-6 · 超高", "16 分钟", "8.0 万", "28 万", "1427 万", "约 $6.7"],
              ["haiku-5-5", "不到 1 分钟", "20", "900", "0", "—"], ["chatgpt-b　审的"], ["没有这一段的记录，算不出"],
              ["合计", "17 分钟", "8.0 万", "28 万", "1427 万", "至少 $6.7"]]);
            same([said.includes("前后 1 小时"), said.includes("到现在"), said.includes("中间三列是 token")], [true, false, true]);
            T.hide(); same([["busy", null], ["wait", null], ["busy", NOW]].map(([mood, ended]) => { const t = see({ mood, begun: NOW - 700, ended, spent: all })[2]; T.hide(); return t.includes("合计") && t.indexOf("正在做的这一步还没算进表里") > t.indexOf("合计"); }), [true, false, false]);
            const one = see({ begun: NOW - 700, ended: null, spent: all.slice(2) });      // nobody knows: no numbers, no total
            same([one[1], one[2].includes("到现在 11 分钟"), one[2].includes("中间三列")], [[["chatgpt-b　审的"], ["没有这一段的记录，算不出"]], true, false]);""")

    def test_what_each_line_took(self):
        self.js("""
            const took = more => ({ time: 5000, written: 171000, part: false, back: 0, cost: 0, ...more }), row = (n, more) => ({ id: n, title: "事" + n, wait: "", kind: "待办", at: NOW, took: null, ...more });
            refresh(data([p({ tasks: [{ ...task, took: took({ back: 2, cost: 71.6 }) }], kept: { 进行中: [row(1, { wait: "claude-a 在做", took: took({ part: true, items: 2, cost: 0.094 }) }), row(1, { task: true, took: took({ time: 0, written: 0, back: 3 }) })],
              Done: [row(3, { took: took({ time: 20, written: 900, items: 1 }) }), row(4, { took: took({ cost: 4.13, least: true, back: 1 }) }), row(5, { task: true, took: took({ time: 0, written: 0, part: true }) })] } })]));
            const at = document.querySelectorAll(".kept")[1].querySelectorAll(".small")[2].textContent, lines = i => document.querySelectorAll(".kept")[i].querySelectorAll(".card").map(c => c.kids.slice(1).flatMap(x => x.kids.length > 1 ? x.kids.map(y => y.textContent) : x.textContent));
            same([lines(0), lines(1)], [[["约 $0.09", "claude-a 在做", "1 小时 23 分，写出 17 万 token，2 条一起做的，没算全"], ["", "打回 3 次", "待办，" + at]], [[at, "不到 1 分钟，写出 900 token"], ["至少 $4.1", at, "打回 1 次", "1 小时 23 分，写出 17 万 token"], ["待办，" + at]]]);
            same(document.querySelectorAll(".often").map(x => x.textContent), ["打回 3 次"]);      // the others are no news
            same(document.querySelectorAll(".map")[0].querySelectorAll(".text").map(x => x.querySelectorAll(".small").map(s => s.textContent)), [["1 小时 23 分 · 写出 17 万 token · 约 $72 · 打回 2 次"]]);
            const rows = () => document.querySelectorAll(".card"), see = n => { rows()[n].click(); settle(); refresh(); return rows().map(b => b.className.includes("shown")).indexOf(true); };
            same([see(0), see(1)], [0, 1]);      // a task and an item may have the same number
            T.hide(); same(document.activeElement === rows()[1], true);      // back on the line it was opened from
            const box = document.querySelectorAll(".job")[0]; box.click(); settle(); T.hide(); same(document.activeElement.dataset.key.startsWith("task/p"), true);
            const after = (...steps) => { steps.forEach(n => { n === "back" ? id("back").click() : n === "a" ? T.show({ project: "/p", agent: A.id }) : rows()[n].click(); settle(); }); T.hide(); return document.activeElement.dataset.key; };
            const [i1, t1, , , t5] = rows().map(b => b.dataset.key); same([after("a", 1, "back"), after(4, 1, "back"), after(0, 1, "back"), after(4, "a", "back")], ["agent" + JSON.stringify(["/p", A.id]), t5, i1, t5]);      // as what is closed says, not what was open before
            rows()[0].click(); settle(); T.hide(); same(document.activeElement === rows()[0], true); T.show({ project: "/p", task: 1 });
            const said = (versions, back, issues, ended = null) => { T.hide(); globalThis.job = { begun: NOW - 700, ended, versions, back, issues: issues.map((block, i) => ({ title: "x" + i, block: !!block, real: block !== null, over: false, kind: "一般" })), spent: [{ agent: 1, who: A.name, provider: "claude", own: true, model: null }] }; T.show({ project: "/p", task: 1 }); settle();
              return id("facts").querySelectorAll(".cost")[0].parent.kids[2].textContent; };
            same([said(3, 2, [true, false, false, null]), said(1, 0, [false]), said(0, 0, [null]), said(0, 0, [], NOW)], ["交付 3 次，打回 2 次，记过 3 个问题，其中 1 个挡住", "交付 1 次，没被打回过，记过 1 个问题", "还没交付过", ""]);""")

    def test_an_answer_shows_on_the_tab(self):
        self.js("""
            refresh(data([p(), proj("q", [agent(1, "claude-c", { said: 9 })]), proj("r", [B])]));
            same(answered(), [["p", false], ["q", true], ["r", false], ["模版", false], ["命令", false], ["模型表", false], ["留言板", false], ["模拟器", false]]);
            go("#/q"); same(answered()[1], ["q", true]);
            open("/q", 1); same(answered()[1], ["q", true]);      // until it was read
            T.hide(); same(answered()[1], ["q", false]);""")

    def test_the_limit_of_one_model_belongs_to_one_chat_in_one_project(self):
        self.js("""
            const w = used => ({ account: "小王", minutes: 10080, used, resets: NOW + 9000, at: NOW, warn: 95, full: 98 });
            const names = () => id("accounts").kids.map(k => k.kids[0].kids[0].textContent);
            refresh(data([proj("p", [agent(1, "小王", { quota: [w(99)] })]), proj("q", [agent(4, "小王", { quota: [w(98)] })])]));
            const used = () => id("accounts").querySelectorAll(".timed").map(r => r.kids[2].textContent);
            same(names(), ["claude", "小王"]); same(used(), ["99%"]);
            go("#/q"); same(used(), ["98%"]);
            id("accounts").querySelectorAll("button")[0].click(); settle(); same(posts.map(x => [x.do, x.to]), [["back", { account: "小王", project: "/q" }]]);""")

    def test_the_user_lets_them_go_on_past_the_line(self):
        self.js("""
            const w = (used, more) => ({ account: "claude", minutes: 300, used, resets: NOW + 9000, at: NOW, warn: 85, full: 95, ...more });
            const team = (used, more) => data([proj("p", [agent(1, "a", { quota: [w(used, more)] }), agent(2, "b", { quota: [w(used)] })]), q]);
            const it = () => id("accounts").querySelectorAll("button").find(b => b.textContent === "到线也继续");
            refresh(team(84)); same(!it(), true); refresh(team(99)); same(!it(), true);      // no need yet, and no use any more
            refresh(team(96)); it().click(); settle(); same(posts.map(x => [x.do, x.to]), [["pass", { project: "/p", agents: [1, 2] }]]);
            refresh(team(96, { pass: true })); it().click(); settle(); same(posts[1].to, { project: "/p", agents: [2] });
            open("/p", 1); same([id("pass").hidden, id("pass").textContent], [false, "取消到线也继续"]); open("/p", 2); same(id("pass").hidden, false);
            click("pass"); same([posts[2].do, posts[2].to], ["pass", { project: "/p", agents: [2] }]);""")


class Words(Case):
    def test_the_skill_is_put_in_place(self):
        """The line for a terminal, as the page fills it in, in both shells."""
        tool = os.path.join(self.tmp, 'my tool')
        shutil.copytree(os.path.join(REPO, 'skill'), os.path.join(tool, 'skill'))
        line = skill(tool)
        for shell in ('/bin/bash', '/bin/zsh'):
            home = self.folder('home' + shell[-4:])
            put = lambda: subprocess.run([shell, '-c', line], env=dict(self.env, HOME=home),
                                         check=True, stdout=subprocess.PIPE).stdout.decode()
            self.assertIn('没找到', put())
            for d in ('.claude', '.gemini/config'):      # only for the apps that are there
                os.makedirs(os.path.join(home, d))
            self.assertIn('装好了', put())
            self.assertFalse(os.path.exists(os.path.join(home, '.codex')))
            for d in ('.claude', '.gemini/config'):
                with open(os.path.join(home, d, 'skills', 'forgeband', 'SKILL.md'), encoding='utf-8') as f:
                    text = f.read()
                self.assertIn("运行 `'%s/band' join`" % tool, text)
                self.assertNotIn('{band}', text)

    def test_the_list_of_commands_is_whole(self):
        """Each command there is, once, and none that is not."""
        def verbs(p, *before):
            sub = [x for x in p._actions if hasattr(x, 'choices') and isinstance(x.choices, dict)]
            return [v for name, q in sub[0].choices.items() for v in verbs(q, *before, name)
                    ] if sub else [' '.join(before)]
        some = [(g, name.replace(' 编号', ''), what) for g in panel.commands()
                for name, what in g['lines']]
        self.assertEqual(sorted(n for _, n, _ in some), sorted(verbs(cli.parser())))
        self.assertTrue(all(what for *_, what in some))
        reads = [' '.join(v) if isinstance(v, tuple) else v for v in cli.READING]
        mine = [n for g, n, _ in some if g is some[0][0]]      # what the user may run without joining
        self.assertEqual(sorted(mine), sorted(reads + ['panel']))

    def test_every_command_is_one(self):
        for g in panel.prompts()['groups']:
            for t in g['texts']:
                self.assertTrue(t['name'] and t['when'] and t['text'], t)
                for part in re.findall(r'\{(?:band|工具)\} (\w+)', t['text']):
                    self.assertIn('usage: band ' + part, self.chat('claude-1').run(part, '--help'))


def skill(tool):
    text = next(t['text'] for g in panel.prompts()['groups'] for t in g['texts'] if t['how'] == 'terminal'
                and 'SKILL.md' in t['text'])
    return text.replace('{folder}', shlex.quote(tool))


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
        to = [{'project': self.other, 'agents': [1]}]
        b.run('leave', '换人', cwd=self.other)      # after the page was drawn
        self.assertEqual(self.click('send', to, '别动数据库'), {
            'error': '没有这样的收件人'})

    def test_the_user_lets_one_go_on_past_the_line(self):
        x, y = self.chat('claude-2').join(), self.chat('claude-3').join()
        told = lambda chat: chat.run('state').strip().split('\n')[-1]      # the line about itself
        x.run('inbox')
        x.run('usage', '5h:80:%d' % (self.t + 3600))
        self.assertIn('没有用', self.click('pass', {'project': self.project, 'agents': [2]})['bad'][0])
        x.run('usage', '5h:96:%d' % (self.t + 3600), '7d:40:%d' % (self.t + 86400))
        x.run('task', 'add', '画图')
        self.assertIn('到停下线', x.run('task', 'claim', 1, code=2))
        x.run('usage', '--stop', '画到一半')
        self.assertEqual(self.click('pass', {'project': self.project, 'agents': [2]})['done'], ['project'])
        self.assertIn('用户放行了', x.run('task', 'claim', 1))
        self.assertIn('画到一半', x.run('inbox'))
        self.assertIn('用户放行了', self.a.run('who'))
        self.assertIn('到停下线', told(y))      # the same account, but nobody spoke of it
        x.run('usage', '5h:97:%d' % (self.t + 3630))      # told a little differently
        self.assertNotIn('到停下线', told(x))
        x.run('usage', '5h:99:%d' % (self.t + 3600))
        self.assertIn('到停下线', told(x))      # it still ends in order
        self.later(3600 + 301)
        self.assertNotIn('放行', told(x))
        x.run('usage', '5h:96:%d' % (self.t + 3600))
        self.assertIn('到停下线', told(x))      # it was for that time only
        self.later(1)
        x.run('usage', '5h:1:%d' % (self.t + 7200), '7d:98:%d' % (self.t + 80000))
        self.assertIn('到停下线', told(x))

    def test_who_came_in_the_last_seconds_is_not_stopped_unnamed(self):
        self.chat('claude-2').join()
        out = self.click('stop', {'project': self.project, 'known': [1]})
        self.assertIn('再点一次', out['bad'][0])
        self.assertEqual([a['paused'] for a in self.project_data()['agents']], [False, False])
        self.click('stop', {'project': self.project, 'known': [1, 2]})
        self.assertEqual([a['paused'] for a in self.project_data()['agents']], [True, True])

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
const sim_ = (name, more) => ({ name, mood: "busy", state: "在用", words: ["甲（一）登记着：量内存"], by: ["甲"], on: true, cpu: 6.6, bytes: 3.5 * 2 ** 30, crash: [], facts: [["编号", [name]], ["系统", ["iOS 27.3"]], ["开着的应用", []]], ...more });
const seen = (devices, more) => ({ ok: true, good: NOW, at: NOW, devices, needs: [], off: [], taken: [], waits: [], all: { cpu: 91, memory: 44, bytes: 64 * 2 ** 30, busy: true, sims: [22.6, 14 * 2 ** 30] }, ...more });
const looked = s => { globalThis.sims = s; T.look(); settle(); };
start(data([q])); go("#sims");
const says = (where, ...parts) => parts.forEach(x => { if (!id(where).textContent.includes(x)) throw new Error("没有「" + x + "」：" + id(where).textContent); });
"""


class Sims(unittest.TestCase):
    """The simulators on the page. What it is told is made up."""
    js = Script.js

    def test_each_and_all_together(self):
        self.js(SIMS + """
            looked(seen([sim_("手机"), sim_("手表", { on: false, mood: "open", state: "登记着，还没开" })], { off: [["", "旧的一"], ["", "旧的二"]] }));
            says("sims", "91%", "共 64 GB，其中模拟器 14.0 GB", "很忙", "其中模拟器 23%", "手机", "在用", "甲（一）登记着：量内存",
                "7%", "3.5 GB", "登记着，还没开", "关着的 2 台", "旧的一", "旧的二", "iOS 27.3");
            same([id("few").textContent, id("answer").textContent], ["模拟器 1", "1 台模拟器开着"]);
            same([id("taken").hidden, id("needs").hidden], [true, true]);
            looked(seen([]));
            same([id("few").textContent, id("answer").textContent], ["模拟器 0", "模拟器都关着"]);""")

    def test_those_that_are_off_stand_by_model(self):
        self.js(SIMS + """
            looked(seen([], { off: [["", "iPad Pro - ForgeBand 01"], ["iPhone 17", "iPhone 17"], ["iPhone 17", "iPhone 17 Pro 测试"], ["iPhone 17 Pro Max", "iPhone 17 Pro Max - Claude"],
                ["iPhone 17 Pro Max", "iPhone 17 Pro Max - ForgeBand 01"], ["iPhone 17 Pro Max", "小明试用"], ["iPhone Air", "iPhone Air：备用"]] }));
            same(id("sims").querySelectorAll(".kind").map(r => [r.kids[0].textContent, r.kids[1].textContent, r.kids[2].kids.map(x => x.textContent)]), [
                ["iPad Pro", "1 台", ["01"]], ["iPhone 17", "2 台", ["没改名", "iPhone 17 Pro 测试"]], ["iPhone 17 Pro Max", "3 台", ["Claude", "01", "小明试用"]], ["iPhone Air", "1 台", ["备用"]]]);
            same(id("sims").querySelectorAll(".role")[4].title, "iPhone 17 Pro Max - ForgeBand 01");""")

    def test_other_things_in_use(self):
        self.js(SIMS + """
            refresh({ ...data([q]), uses: [{ name: "真机", agent: "甲", path: "/q", why: "装包", left: "还有 9 分钟" }] });
            looked(seen([])); says("sims", "别的共用设备", "真机", "甲（q）在装包，还有 9 分钟");""")

    def test_what_the_user_has_to_see_to(self):
        self.js(SIMS + """
            looked(seen([sim_("手机", { crash: ["甲", "乙"] })], { needs: ["手机 上撞车了"] }));
            says("needs", "手机 上撞车了"); same(id("few").textContent, "模拟器 11");      // one is on, one thing to see to
            same([id("answer").textContent, document.title], ["有 1 件事要你管", "(1) ForgeBand"]);
            go("#/q"); same([id("needs").hidden, document.title], [true, "(1) ForgeBand"]);
            looked(seen([sim_("手机")])); same(document.title, "ForgeBand");""")

    def test_who_waits_for_one(self):
        self.js(SIMS + """
            looked(seen([], { waits: ["甲（p）在等 iPhone，16 分钟了，已经请 乙 让出来"] })); says("sims", "在排队的"); says("sims", "已经请 乙 让出来");
            looked(seen([])); same(id("sims").textContent.includes("在排队的"), false);""")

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
            const answering = globalThis.fetch; globalThis.run = "another";
            looked(seen([], { taken: [{ other: "shape" }] }));
            same([reloads, id("taken").hidden, id("sims").textContent.includes("手机")], [1, true, true]);
            refresh(); same([reloads, id("lost").hidden], [2, true]);      // on its way: nothing is wrong
            globalThis.fetch = async () => { throw new Error("cut off by the reload"); };
            refresh(); same([reloads, id("lost").hidden], [2, true]);
            globalThis.fetch = answering;
            id("body").value = "写了一半";
            refresh();
            same([reloads, id("lost").hidden], [2, false]);
            says("lost", "换了新版", "复制下来");
            id("body").value = "";
            refresh();
            same(reloads, 3);""")

    def test_nobody_answers(self):
        self.js(SIMS + """
            looked(seen([sim_("手机", { mood: "lost", state: "不知道有没有人在用" })], { ok: false, all: null }));
            says("answer", "现在查不到模拟器的情况"); says("sims", "上次查到是", "只有登记过的", "不知道有没有人在用");
            const was = id("sims").textContent;
            looked(null);
            same(id("sims").textContent, was);""")

    def test_nobody_looks(self):
        self.js(SIMS + """
            looked(seen([])); const was = globalThis.looks;
            document.hidden = true; T.look(); settle();
            same(globalThis.looks, was);
            document.hidden = false; T.look(); settle();
            same(globalThis.looks, was + 1);
            const away = hidden => { document.hidden = hidden; T.load(true); settle(); return globalThis.away; };
            same([away(true), away(false)], [true, false]);      // nothing is counted for a page behind others""")


if __name__ == '__main__':
    unittest.main()
