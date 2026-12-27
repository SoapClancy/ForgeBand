"""One click is for one project: what older versions wrote, and what the page says."""
import json
import unittest

import test_page


class Old(test_page.Clicks):
    def test_what_was_stopped_apart_goes_on(self):
        self.click('stop', {'project': self.project})
        db = self.db()
        db.execute("UPDATE meta SET value = 'apart' WHERE key = 'paused'")
        db.commit()
        db.close()
        self.assertTrue(json.loads(self.ask()[2])['projects'][0]['together'])
        self.assertEqual(self.click('continue', {'project': self.project})['done'], ['project'])
        self.assertEqual([a['paused'] for a in self.project_data()['agents']], [False])

    def test_back_without_a_project(self):
        self.a.run('usage', '5h:96:%d' % (self.t + 3600))
        self.later(1)
        self.assertEqual(self.click('back', {'account': 'claude'})['done'], ['project'])

    def test_known_is_no_way_round(self):
        for to in ({'known': [1]}, {'project': self.project, 'known': 'x'}, {'project': self.project, 'known': 5}):
            self.click('stop', to)
            self.assertEqual([a['paused'] for a in self.project_data()['agents']], [False], to)


class Says(test_page.Script):
    def test_it_does_not_say_that_they_stopped(self):
        """The user went to another project (back in the browser) while the warning was open."""
        self.js("""
            refresh(data([proj("p", [agent(1, "claude-a")]), q]));
            click("stop"); go("#/q"); click("sure");
            same([posts.length, id("said").textContent.includes("已经停了")], [0, false]);""")


for made, given in ((Old, test_page.Clicks), (Says, test_page.Script)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests
del made, given


if __name__ == '__main__':
    unittest.main()
