"""The words to copy: any folder, whoever has just handed over, and what was chosen elsewhere."""
import os
import shutil
import subprocess
import unittest

import test_page
from util import REPO, Case


class Skill(Case):
    def put(self, name):
        tool = os.path.join(self.tmp, name)
        shutil.copytree(os.path.join(REPO, 'skill'), os.path.join(tool, 'skill'))
        home = self.folder('home')
        os.makedirs(os.path.join(home, '.claude'))      # it is only put where there is an app
        subprocess.run(['/bin/zsh', '-c', test_page.skill(tool)], env=dict(self.env, HOME=home),
                       cwd=home, stderr=subprocess.DEVNULL)
        with open(os.path.join(home, '.claude/skills/forgeband/SKILL.md'), encoding='utf-8') as f:
            return tool, home, f.read()

    def test_nothing_in_the_folder_is_run(self):
        tool, home, text = self.put('a$(touch ran)b')
        self.assertFalse(os.path.exists(os.path.join(home, 'ran')))

    def test_the_folder_is_named_as_it_is(self):
        for name in ('R&D', 'a#b', 'cost $HOME', "it's"):
            with self.subTest(name):
                tool, home, text = self.put(name)
                self.assertIn(test_page.shlex.quote(tool + '/band') + ' join`', text)
                shutil.rmtree(home)


class Left(test_page.Clicks):
    def test_who_has_just_handed_over_can_be_chosen(self):
        """准备换人 ends with band leave. Then 接替另一个聊天 has to name that one."""
        b = self.chat('claude-2').join()
        b.run('leave', '做到一半')
        d = self.project_data()
        self.assertIn(b.name, str(d['agents']) + str(d.get('gone', '')))


class Chosen(test_page.Script):
    def test_what_was_chosen_in_another_project_stays(self):
        self.js("""
            go("#/q"); pick("/q", 1); go("#prompts"); id("where").value = "/p"; id("where").fire("change"); settle();
            const card = id("texts").querySelectorAll(".words").find(c => c.querySelector("b").textContent === "问进度");
            card.querySelectorAll("button").find(b => b.textContent === "发给一个…").click(); settle();
            same(location.hash, "#/p"); go("#/q"); same(id("choose").textContent, "选了 1 个");""")

    def test_a_project_that_cannot_be_opened(self):
        """What the server sends of it has no list of who has left. The words are still there."""
        self.js("""
            const bad = { name: "b", path: "/b", agents: [], needs: ["打不开"], broken: "x" };
            refresh(data([bad, p()])); go("#prompts"); settle(); id("where").value = "/b"; id("where").fire("change"); settle();
            same(id("texts").querySelectorAll("pre")[0].textContent.includes("-C /b join"), true);""")

    def test_it_starts_with_the_project_the_user_came_from(self):
        self.js("""go("#/q"); go("#prompts"); same(id("where").value, "/q");""")


for made, given in ((Left, test_page.Clicks), (Chosen, test_page.Script)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests
del made, given


if __name__ == '__main__':
    unittest.main()
