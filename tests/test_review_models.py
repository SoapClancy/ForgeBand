import json
import os
import re
import unittest
import test_models
from test_models import MANY, OLD, P1, P2, P3, PHONE, W1, W2, WATCH


class Picked(test_models.Models):
    def change(self, how):
        path = os.path.join(self.tmp, 'sims')
        with open(path) as f:
            d = json.load(f)
        how([s for some in d['devices'].values() for s in some])
        with open(path, 'w') as f:
            json.dump(d, f)

    def test_not_one_whose_system_is_gone(self):
        """simctl lists those too. They cannot be started, and look as if they were off."""
        def gone(some):
            for s in some:
                s['isAvailable'] = s['udid'] != P2
        self.change(gone)
        self.assertNotEqual(self.got(self.a, PHONE), {P2})

    def test_not_the_other_half_of_what_somebody_uses(self):
        """Both watches are off. One belongs to the phone that b has."""
        self.assertEqual(self.got(self.b, P1), {P1})
        self.assertEqual(self.got(self.a, WATCH), {W2})

    def test_not_the_other_half_of_what_the_user_opened(self):
        self.sims(P1)
        self.assertEqual(self.got(self.a, WATCH), {W2})

    def test_a_name_and_a_model_are_two(self):
        self.assertEqual(len(self.got(self.a, P2, PHONE)), 2)

    def test_at_the_same_moment(self):
        """Four phones, six who want one: four get one each, two hear that there is none."""
        chats = [self.chat('acme-%d' % i).join() for i in range(6)]
        some = [c.start('device', 'claim', PHONE, '--for', 'x') for c in chats]
        said = [p.communicate()[0].decode() for p in some]
        got = [set(re.findall(r'[0-9A-F]{8}-1111-[0-9A-F-]+', s.split('\n')[0])) for s in said if '领到了' in s]
        self.assertEqual(sorted(u for g in got for u in g), sorted([P1, P2, P3, OLD]), said)
        self.assertEqual(sum('在用' in s for s in said), 2, said)


class Answer(test_models.Asking):
    def test_only_who_asked_hears_it_and_once(self):
        self.wish()
        n = self.asks()[0]['id']
        first, again = self.rule(n, 'yes'), self.rule(n, 'no')
        self.assertTrue(first.get('done'), first)
        self.assertFalse(again.get('done'), again)
        db = self.db()
        got = [tuple(r) for r in db.execute("SELECT recipient, body FROM mailbox WHERE kind = 'user'")]
        db.close()
        self.assertEqual([r[0] for r in got], [1], got)
        self.assertIn('用户说可以', got[0][1])


for made, given in ((Picked, test_models.Models), (Answer, test_models.Asking)):
    for name in [n for n in dir(given) if n.startswith('test_')]:
        setattr(made, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
