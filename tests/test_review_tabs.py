import json
import os
import re
import unittest
import test_page
import test_panel


class Turned(test_page.Script):
    def test_it_never_goes_to_another_project(self):
        """Same number, same words, a project that vanishes, and turning in the middle of it all."""
        self.js("""
            pick("/p", 1); go("#/q"); pick("/q", 1); id("body").value = "给 q"; press(id("body"), "Enter");
            same(posts.map(x => x.to), [[{ project: "/q", agents: [1] }]]);
            go("#/p"); id("body").value = "给 p";
            refresh(data([q])); same([id("body").value], [""]);      // /p cannot be read for a moment
            refresh(data([p(), q])); same([id("body").value], ["给 p"]);
            press(id("body"), "Enter"); same(posts[1].to, [{ project: "/p", agents: [1] }]);
            open("/p", 2); id("line").value = "只给 b"; go("#/q"); same(id("side").hidden, true);
            open("/q", 1); same(id("line").value, ""); go("#/p"); open("/p", 2); same(id("line").value, "只给 b");""")

    def test_two_projects_with_the_same_words(self):
        """Turned while it is sent: what waits in the other project is another letter."""
        self.js("""
            go("#/q"); id("body").value = "继续"; go("#/p"); pick("/p", 1); id("body").value = "继续";
            id("body").fire("keydown", { key: "Enter" });
            location.hash = "#/q"; T.draw(world, true); settle();
            same([posts.length, id("body").value], [1, "继续"]);""")

    def test_a_draft_that_was_deleted_is_no_draft(self):
        self.js("""
            id("body").value = "写了一半"; go("#/q"); go("#/p"); id("body").value = "";
            globalThis.run = "another"; refresh();
            same(reloads, 1);""")


class Stopped(test_panel.Panel):
    def setUp(self):
        super().setUp()
        self.b = self.chat('claude-2').join('--role', '开发')
        self.open()
        self.key = re.search(r'"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)

    def do(self, do, **to):
        return json.loads(self.ask('/do', 'POST', json.dumps({'do': do, 'to': to, 'body': ''}).encode(),
                                   X_Band=self.key)[2])

    def off(self):
        return {a['name']: a['paused'] for a in json.loads(self.ask()[2])['projects'][0]['agents']}

    def test_every_order(self):
        p = self.project
        self.do('stop', project=p)
        self.do('stop')
        self.do('continue')
        self.assertEqual(set(self.off().values()), {True})      # that one was stopped by itself
        self.chat('claude-3').join('--role', '开发')
        self.assertEqual(list(self.off().values()), [True] * 3)
        self.do('continue', project=p)
        self.assertEqual(list(self.off().values()), [False] * 3)
        self.do('stop')
        self.do('continue')
        self.assertEqual(list(self.off().values()), [False] * 3)      # and nothing is left of it

    def test_stopped_from_a_chat_after_that(self):
        """band pause --all in a project the user stopped on the page: still stopped by itself."""
        self.do('stop', project=self.project)
        self.a.run('pause', '--all')
        self.do('continue')
        self.assertEqual(set(self.off().values()), {True})


for made, given in ((Turned, test_page.Script), (Stopped, test_panel.Panel)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
