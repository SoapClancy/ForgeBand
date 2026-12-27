"""Any simulator that is off and unclaimed is for everybody, whatever its name says. Whoever needs
something else asks the user, and the page says who that is."""
import json
import os
import re
import unittest

import test_device
from test_page import SIMS, Script
from test_panel import Panel

P1, P2, P3, W1, W2, OLD, PAD = (
    '%s%07X-1111-4000-8000-000000000000' % (n, os.getpid()) for n in 'ABCDEF1')
PHONE, WATCH = 'iPhone 17 Pro Max', 'Apple Watch Ultra 4 (49mm)'
MANY = [(P1, PHONE, 'iOS-27-3', 'ForgeBand 01'), (P2, PHONE, 'iOS-27-3', 'ForgeBand 02'),
        (P3, PHONE, 'iOS-27-3', 'ForgeBand 03'), (OLD, PHONE, 'iOS-26-10', 'ForgeBand 00'),
        (W1, WATCH, 'watchOS-27-3', 'ForgeBand 01'), (W2, WATCH, 'watchOS-27-3', 'ForgeBand 02'),
        (PAD, 'iPad Pro', 'iOS-27-3', 'ChatGPT')]


def called(who):
    return '%s %d' % (who, os.getpid())      # no program of this computer may have it


def write(folder, on=(), pairs=((P1, W1), (P3, W2))):
    out = {'devicetypes': [{'identifier': k, 'name': k} for k in (PHONE, WATCH, 'iPad Pro')],
           'devices': {}, 'pairs': {str(i): {'phone': {'udid': p}, 'watch': {'udid': w}}
                                    for i, (p, w) in enumerate(pairs)}}
    for u, kind, system, who in MANY:
        out['devices'].setdefault('com.apple.CoreSimulator.SimRuntime.' + system, []).append({
            'udid': u, 'name': '%s - %s' % (kind, called(who)), 'deviceTypeIdentifier': kind,
            'state': 'Booted' if u in on else 'Shutdown'})
    with open(os.path.join(folder, 'sims'), 'w') as f:
        json.dump(out, f)


class Models(test_device.Shared):
    def sims(self, *on, **more):
        super().sims(*on)
        write(self.tmp, on, **more)

    def got(self, *args, **k):
        return set(re.findall(r'[0-9A-F]{8}-1111-[0-9A-F-]+', self.claim(*args, **k).split('\n')[0]))

    def test_whose_name_it_has_does_not_matter(self):
        for name in ('iPhone 17 Pro Max - ForgeBand 02', 'iPad Pro - ChatGPT'):
            self.assertIn('领到了', self.claim(self.a, called(name)), name)

    def test_by_its_model(self):
        self.assertEqual(self.got(self.a, PHONE, WATCH), {P1, W1})      # they belong together
        self.assertEqual(self.got(self.b, WATCH, 'iphone 17 pro max'), {P3, W2})
        c, d = self.chat('acme-1').join(), self.chat('acme-2').join()
        self.assertEqual(self.got(c, PHONE), {P2})
        self.assertEqual(self.got(c, PHONE), {P2})      # it has that one: not one more each time
        self.assertEqual(self.got(d, PHONE), {OLD})      # better than none
        out = self.claim(self.chat('acme-3').join(), PHONE, code=2)
        for who in (self.a, c, d):
            self.assertIn(who.name + ' 在用', out)
        self.assertIn('（other，', out)

    def test_a_pair_comes_with_what_makes_it_talk(self):
        self.assertIn('没占着成对的', self.a.run('device', 'link'))
        said = self.claim(self.a, PHONE)
        self.assertNotIn('sim-watch-link', said)      # one of them alone
        said = self.claim(self.a, WATCH, PHONE)
        self.assertIn('forgeband/sim-watch-link.sh %s %s\n' % (P1, W1), said)
        self.assertNotIn('sim-watch-link', self.claim(self.a, 'iPad Pro'))      # said before
        out = self.a.run('device', 'link')
        self.assertIn('sim-watch-link.sh %s %s\n' % (P1, W1), out)
        self.assertIn('transferFile', out)

    def test_six_at_most(self):
        some = [P1, P2, P3, OLD, W1]
        self.assertEqual(self.got(self.a, *some), set(some))
        out = self.claim(self.a, W2, 'iPad Pro', code=2)
        self.assertIn('最多同时占 6 台', out)
        self.assertIn(called('ForgeBand 01'), out)      # what it could let go
        self.assertEqual(self.got(self.a, PAD), {PAD})
        self.assertIn('领到了', self.claim(self.a, P1, PAD))      # its own again is not one more
        self.claim(self.a, WATCH, W2, code=2)      # a seventh, together with one it has
        self.assertIn('领到了', self.claim(self.a, '编译'))      # only simulators count
        self.a.run('device', 'release', PAD)
        self.assertEqual(self.got(self.a, W2), {W2})
        self.assertIn('领到了', self.claim(self.b, PAD))

    def test_the_watch_of_the_phone_it_has(self):
        self.assertEqual(self.got(self.a, P3), {P3})
        self.assertEqual(self.got(self.a, WATCH), {W2})

    def test_the_system_it_wants(self):
        self.assertEqual(self.got(self.a, PHONE + ' iOS 26.10'), {OLD})
        out = self.claim(self.a, PHONE + ' iOS 25.0', code=2)
        self.assertIn('iPhone 17 Pro Max iOS 26.10、iPhone 17 Pro Max iOS 27.3', out)
        self.assertIn('band device ask', out)

    def test_a_pair_is_kept_for_who_needs_both(self):
        self.assertEqual(self.got(self.a, PHONE), {P2})
        self.assertEqual(self.got(self.a, PHONE), {P2})
        self.assertEqual(self.got(self.b, PHONE, WATCH), {P1, W1})

    def test_two_of_a_model(self):
        self.assertEqual(self.got(self.a, PHONE, PHONE), {P1, P2})
        self.assertIn('没有这么多台', self.claim(self.a, 'iPad Pro', 'iPad Pro', code=2))

    def test_what_is_open_is_left_alone(self):
        self.sims(P1, PAD)
        self.assertEqual(self.got(self.a, PHONE, WATCH), {P3, W2})
        out = self.claim(self.a, 'iPad Pro', code=2)
        self.assertIn('没人登记', out)
        self.assertIn('band device ask', out)
        self.assertEqual(self.got(self.a, 'iPad Pro', more=('--user-ok',)), {PAD})

    def test_what_somebody_forgot_comes_last(self):
        self.assertEqual(self.got(self.b, P2), {P2})
        self.later(3000)
        self.b.run('end', cwd=self.other)
        c = self.chat('acme-1').join()
        self.assertEqual(self.got(c, PHONE), {P1})
        self.assertEqual(self.got(c, PHONE, PHONE, PHONE), {P1, P3, OLD})
        self.assertEqual(self.got(c, *[PHONE] * 4), {P1, P2, P3, OLD})


class Asking(Panel):
    def setUp(self):
        super().setUp()
        self.env['BAND_XCRUN'] = '/usr/bin/false'
        self.open()
        self.key = re.search(r'"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)

    def asks(self):
        return json.loads(self.ask()[2])['asks']

    def rule(self, n, state):
        return json.loads(self.ask('/do', 'POST', json.dumps({'do': 'ask', 'to': {
            'ask': n, 'state': state}}).encode(), X_Band=self.key)[2])

    def wish(self, what='iPhone SE iOS 26.0', **k):
        return self.a.run('device', 'ask', what, '--for', '用户说小屏上字会挤', **k)

    def test_the_user_sees_who_wants_what_and_why(self):
        self.assertIn('没点头之前不用', self.wish())
        self.assertIn('申请过了', self.wish(code=2))
        self.assertEqual(self.asks(), [{'id': 1, 'by': self.a.name + '（project）', 'what': 'iPhone SE iOS 26.0',
                                       'why': '用户说小屏上字会挤'}])
        self.assertEqual(self.rule(1, 'yes'), {'done': [self.a.name], 'bad': []})
        self.assertEqual(self.asks(), [])
        self.assertIn('用户说可以', self.a.run('inbox'))
        self.assertIn('定过了', self.rule(1, 'no')['error'])
        self.wish()      # and again, some other day
        self.rule(2, 'no')
        self.assertIn('用户说不行', self.a.run('inbox'))

    def test_who_goes_on_for_it_hears_the_answer(self):
        self.wish()
        self.a.run('leave', '做到一半')
        b = self.chat('claude-2').join('--takeover', self.a.name)
        self.assertEqual(self.rule(1, 'yes')['done'], [b.name])
        self.assertIn('用户说可以', b.run('inbox'))

    def test_nobody_is_left_to_hear_it(self):
        self.wish()
        self.a.run('leave', '不做了')
        self.assertIn('没人收到', self.rule(1, 'no')['done'][0])

    def test_nobody_waits_for_it_any_more(self):
        self.wish()
        self.later(90000)
        self.assertEqual(self.asks(), [])
        self.assertIn('申请了', self.wish())

    def test_nonsense(self):
        self.assertIn('写清楚', self.a.run('device', 'ask', ' ', '--for', 'x', code=2))
        self.assertIn('error', self.rule(9, 'yes'))
        self.wish()
        self.assertIn('error', self.rule(1, 'maybe'))
        self.assertEqual(len(self.asks()), 1)


class Shown(unittest.TestCase):
    js = Script.js

    def test_on_every_page_until_it_is_decided(self):
        self.js(SIMS + """
            const wish = { id: 4, by: "甲（一）", what: "iPhone SE", why: "字会挤" };
            looked(seen([]));
            refresh({ ...data([q]), asks: [wish] });
            for (const where of ["#sims", "#/q", "#board"]) {
              go(where); same(id("asks").hidden, false);
              says("wishes", "甲（一）申请用「iPhone SE」", "为什么：字会挤");
            }
            same(document.title, "(1) ForgeBand");
            says("few", "1");
            answer = () => ({ error: "没记下来" });
            id("wishes").querySelectorAll("button")[1].click(); settle();
            same(posts.map(x => [x.do, x.to]), [["ask", { ask: 4, state: "no" }]]);
            says("granted", "没记下来"); same(id("asks").hidden, false);
            answer = () => ({ done: ["甲"], bad: [] });
            globalThis.world = { ...data([q]), asks: [] };
            id("wishes").querySelectorAll("button")[0].click(); settle();
            same(posts[1].to, { ask: 4, state: "yes" });
            same([id("asks").hidden, document.title], [true, "ForgeBand"]);""")


if __name__ == '__main__':
    unittest.main()
