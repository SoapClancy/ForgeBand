"""What the user let go on is this time only, and six are six."""
import unittest

import test_models
import test_page
from test_models import OLD, P1, P2, P3, PAD, W1, W2


DAY = 86400


class Pass(test_page.Clicks):
    def let(self):
        return self.click('pass', {'project': self.project, 'agents': [2]})

    def told(self, chat):
        return chat.run('state').strip().split('\n')[-1]

    def test_not_the_next_five_hours_too(self):
        """The week is nearly used up as well when the user lets it go on."""
        x = self.chat('claude-2').join()
        x.run('inbox')
        x.run('usage', '5h:96:%d' % (self.t + 3600), '7d:95:%d' % (self.t + 5 * DAY))
        self.assertEqual(self.let()['done'], ['project'])
        self.assertNotIn('到停下线', self.told(x))
        self.later(3600 + 301)
        x.run('usage', '5h:96:%d' % (self.t + 5 * 3600), '7d:96:%d' % (self.t + 5 * DAY - 3901))
        self.assertIn('到停下线', self.told(x))

    def test_what_it_says_is_true(self):
        """Only the five hours were let go: the week still stops it at 98."""
        x = self.chat('claude-2').join()
        x.run('inbox')
        x.run('usage', '5h:96:%d' % (self.t + 3600), '7d:40:%d' % (self.t + 5 * DAY))
        self.let()
        self.later(1)
        x.run('usage', '5h:20:%d' % (self.t + 3600), '7d:96:%d' % (self.t + 5 * DAY))
        self.assertNotIn('用户放行了', self.told(x))


class Button(test_page.Script):
    def test_the_week_ends_too_after_the_five_hours_were_let_go(self):
        """It has stopped again, for another reason: the user must be able to say yes again."""
        self.js("""
            const w = (minutes, used, more) => ({ account: "claude", minutes, used, resets: NOW + minutes * 30, at: NOW, warn: minutes < 1440 ? 85 : 95, full: minutes < 1440 ? 95 : 98, ...more });
            refresh(data([proj("p", [agent(1, "a", { quota: [w(300, 96), w(10080, 98)], pass: NOW + 9300, held: NOW + 302700 })]), q]));
            open("/p", 1); same(id("pass").hidden, false);""")


class Six(test_models.Models):
    def test_not_more_by_letting_the_time_pass(self):
        some = [P1, P2, P3, OLD, W1, W2]
        self.assertEqual(self.got(self.a, *some), set(some))
        self.later(1201)      # nobody else may have them yet, and it has not let them go
        self.claim(self.b, P1, code=2)
        self.claim(self.a, PAD, code=2)


for made, given in ((Pass, test_page.Clicks), (Button, test_page.Script), (Six, test_models.Models)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests
del made, given      # or its tests run here after all


if __name__ == '__main__':
    unittest.main()
