"""Many steps at random, each checked against a much simpler idea of what should be true: who is
stopped, who is woken, and whom a name means. Always the same steps, so a failure can be repeated."""
import os
import random
import sys
import types
import unicodedata
import unittest
from unittest import mock
from unittest.mock import patch

import util
from util import Case
from forgeband import base, mail, panel, people, quota, view

POOL = ['甲', '乙', '丙', 'Hammer', 'hammer', 'ＨＡＭＭＥＲ', 'front-end', 'end', 'Front', '甲-乙', '小锤-2024']


class Stops(Case):
    """Who is stopped: None, 'alone' (named by the user) or 'all' (together with everybody)."""
    STEPS, SEEDS = 60, range(40)

    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        quick = patch.object(base, 'ask', lambda *a: None)      # no waiting for the disk
        quick.start()
        self.addCleanup(quick.stop)
        self.box = self.db()
        self.box.execute('PRAGMA synchronous = OFF')
        self.addCleanup(self.box.close)
        for table in ('letters', 'messages'):
            self.box.execute('DELETE FROM ' + table)
        self.n = 1

    def join(self):
        self.n += 1
        return people.add_agent(self.box, 'acme', 'generic', None, 's%d' % self.n, '1234', None, None)

    def sql(self, text, *args):
        return self.box.execute(text, args).fetchall()

    def click(self, do, ids=None):
        return panel.act(do, {} if ids is None else {'project': self.project, 'agents': ids}, 'x')

    def go(self, seed):
        dice = random.Random(seed)
        for table in ('letters', 'messages', 'tasks', 'meta', 'events', 'agents'):
            if table == 'meta':
                self.box.execute("DELETE FROM meta WHERE key = 'paused' OR key LIKE 'awake%'")
            else:
                self.box.execute('PRAGMA foreign_keys = OFF')
                if table == 'tasks':
                    self.box.execute("UPDATE tasks SET state = 'dropped'")
                self.box.execute('DELETE FROM ' + table)
        state, there, busy, force, log = {}, set(), set(), False, []
        for _ in range(3):
            i = self.join()
            state[i] = None
            there.add(i)
        for _ in range(self.STEPS):
            self.later(dice.choice([1, 30, 700, 4000]))
            do = dice.choice(['one', 'one', 'some', 'all', 'on', 'on', 'on all', 'join',
                              'leave', 'back', 'replace', 'work', 'done'])
            before = {i: s for i, s in state.items()}
            letters = {i: 0 for i in state}
            for r in self.sql('SELECT recipient, count(*) n FROM letters GROUP BY recipient'):
                letters[r['recipient']] = r['n']
            told = set()
            if do in ('one', 'some') and there:
                who = dice.sample(sorted(there), 1 if do == 'one' else dice.randint(1, len(there)))
                self.click('stop', who)
                state.update({i: 'alone' for i in who})
            elif do == 'all' and there:
                who = None
                self.click('stop')
                state.update({i: 'all' for i in state if state[i] is None})
                force = True
            elif do == 'on' and there:
                who = dice.sample(sorted(there), dice.randint(1, 2) if len(there) > 1 else 1)
                self.click('continue', who)
                state.update({i: None for i in who})
                told = {i for i in who if before[i] and i in busy}
                if not any(state[i] == 'all' for i in there):
                    force = False
                    state.update({i: None for i in state if state[i] == 'all'})      # who left
            elif do == 'on all':
                who = None
                self.click('continue')
                new = {i: 'alone' if s == 'alone' else None for i, s in state.items()}
                told = {i for i in there if state[i] and not new[i] and i in busy}
                state, force = new, False
            elif do == 'join':
                who = self.join()
                state[who], letters[who] = 'all' if force else None, 0
                there.add(who)
            elif do == 'leave' and len(there) > 1:
                who = dice.choice(sorted(there))
                self.box.execute('UPDATE agents SET left_at = ? WHERE id = ?', (self.t, who))
                there.discard(who)
            elif do == 'back' and set(state) - there:
                gone = [r[0] for r in self.sql('SELECT id FROM agents WHERE left_at AND successor IS NULL')]
                if not gone:
                    continue
                who = dice.choice(gone)
                self.box.execute('UPDATE agents SET left_at = NULL WHERE id = ?', (who,))
                there.add(who)
            elif do == 'replace' and len(there) > 2:
                who = dice.choice(sorted(there))
                new = self.join()
                state[new], letters[new] = 'all' if force else None, 0
                there.add(new)
                people._hand_over(self.box, who, new)
                there.discard(who)
                if who in busy:
                    busy.discard(who)
                    busy.add(new)
                del state[who]
                who = (who, new)
                letters = None
            elif do == 'work' and there:
                who = dice.choice(sorted(there))
                self.box.execute("INSERT INTO tasks (title, risk, state, owner, created) VALUES"
                                 " ('x', 'low', 'doing', ?, 0)", (who,))
                busy.add(who)
            elif do == 'done' and busy:
                who = dice.choice(sorted(busy))
                self.box.execute("UPDATE tasks SET state = 'closed', closed = 1 WHERE owner = ?", (who,))
                busy.discard(who)
            else:
                continue
            log.append((do, who))
            say = 'seed %d: %s' % (seed, log)
            real = {r['id']: bool(mail.paused(self.box, r)) for r in self.sql(
                'SELECT * FROM agents WHERE successor IS NULL')}
            self.assertEqual(real, {i: bool(s) for i, s in state.items()}, say)
            alone = {r['id'] for r in self.sql('SELECT * FROM agents WHERE paused AND successor IS NULL')}
            self.assertEqual(alone, {i for i, s in state.items() if s == 'alone'}, say)
            self.assertEqual(bool(base.get(self.box, 'paused')), force, say)
            if letters is not None:
                got = {r['recipient'] for r in self.sql(
                    'SELECT recipient, count(*) n FROM letters GROUP BY recipient')
                    if r['n'] > letters[r['recipient']]}
                self.assertEqual(got, told, say)

    def test_as_the_code_says(self):
        for seed in self.SEEDS:
            self.go(seed)


class Wakes(Case):
    """Nobody is woken who was stopped or is out of quota, and a letter that somebody could read never
    waits without either a wake-up or a word to the user."""
    SEEDS, STEPS = range(6), 120

    def setUp(self):
        super().setUp()
        self.chat('claude-1').join()
        self.env['ACME_FILES'] = self.files
        for what in (patch.dict(os.environ, self.env), patch.object(base, 'ask', lambda *a: None)):
            what.start()
            self.addCleanup(what.stop)
        acme = types.ModuleType('forgeband.adapters.acme')
        exec(util.ACME, acme.__dict__)
        acme.wake = self.wake
        acme.can_wake = lambda: True
        acme.cut = lambda s: False
        acme.quota = lambda s: self.reading
        sys.modules['forgeband.adapters.acme'] = acme
        found = dict(people.adapters(), acme=people.Adapter('acme'))
        for what in (patch.object(people.adapters, 'found', found),
                     patch.object(people, 'life', lambda kind, session, slot: 0)):
            what.start()
            self.addCleanup(what.stop)
        self.box = self.db()
        self.addCleanup(self.box.close)
        self.box.execute('PRAGMA synchronous = OFF')
        self.reading, self.calls, self.turns = None, [], 0

    def wake(self, session, text):
        self.calls.append(session)
        return (False, 'archived') if session in self.refuses else (True, 'ok')

    def all(self):
        return self.box.execute('SELECT * FROM agents WHERE session LIKE ?', ('acme:%',)).fetchall()

    def go(self, seed):
        dice, box, log = random.Random(seed), self.box, []
        box.execute('PRAGMA foreign_keys = OFF')
        box.execute("UPDATE tasks SET state = 'dropped'")
        for t in ('letters', 'messages', 'tasks', 'agents', 'readings', 'listeners', 'events'):
            box.execute('DELETE FROM ' + t)
        box.execute("DELETE FROM meta WHERE key = 'paused' OR key LIKE 'awake%'")
        with base.machine() as m:
            m.execute('DELETE FROM readings')
            m.execute('DELETE FROM probes')
        self.reading, self.refuses = None, set()
        for n in range(4):
            people.add_agent(box, 'acme', 'acme', 'acme:s%d' % n, 's%d' % n, None, None, None)
        dead = {'acme:s3'} if seed % 2 else set()
        waits = {}      # since when somebody has something to read and could be woken
        for step in range(self.STEPS):
            self.later(dice.choice([5, 60, 200, 400]))
            do = dice.choice(['send', 'send', 'stop', 'stop all', 'on', 'on all', 'full', 'empty',
                              'turn', 'turn', 'turn', 'nothing', 'nothing', 'nothing', 'task'])
            ids = [a['id'] for a in self.all()]
            who = dice.sample(ids, dice.randint(1, 2))
            log.append((round(self.t - util.START), do, who))
            say = 'seed %d %s' % (seed, log[-25:])
            to = {'project': self.project, 'agents': who}
            if do == 'send':
                panel.act('send', to, 'x')
            elif do == 'stop':
                panel.act('stop', to, '')
            elif do == 'stop all':
                panel.act('stop', {}, '')
            elif do == 'on':
                panel.act('continue', to, '')
            elif do == 'on all':
                panel.act('continue', {}, '')
            elif do == 'full':
                self.reading = {'at': self.t, 'windows': [
                    {'minutes': 300, 'used': 100, 'resets': self.t + dice.choice([600, 3000])}]}
            elif do == 'empty':
                self.reading = {'at': self.t, 'windows': [
                    {'minutes': 300, 'used': 1, 'resets': self.t + 9000}]}
            elif do == 'task':
                box.execute("INSERT INTO tasks (title, risk, state, owner, created) VALUES"
                            " ('x', 'low', 'doing', ?, 0)", (who[0],))
            elif do == 'turn':      # whoever was woken begins, reads, and finishes some of it
                for a in self.all():
                    if a['session'] in dead or a['session'].split(':')[1] not in self.calls:
                        continue
                    box.execute('UPDATE agents SET seen = ? WHERE id = ?', (self.t, a['id']))
                    old, new = mail.inbox(box, a['id'])
                    for m in old + new:
                        if m['kind'] == 'user' and not mail.paused(box, a) and dice.random() < .7:
                            with base.tx(box):
                                mail.handle(box, a['id'], [m['id']])
                                mail.post(box, a['id'], None, 'info', 'da', reply_to=m['id'])
                    waits.pop(a['id'], None)
                    if dice.random() < .5:
                        box.execute("UPDATE tasks SET state = 'closed' WHERE owner = ?", (a['id'],))
                self.calls.clear()
                self.turns += 1
            quota.refresh(box)
            stopped = {a['session'].split(':')[1] for a in self.all() if mail.paused(box, a)}
            held = {a['session'].split(':')[1] for a in self.all() if quota.until(box, a)}
            before = len(self.calls)
            mail.pump(box, self.project, 0)
            fresh = self.calls[before:]
            self.assertFalse(set(fresh) & (stopped | held), say)
            self.assertEqual(len(fresh), len(set(fresh)), say)
            needs = ''.join(view.needs_user(box, [view.agent_view(box, a) for a in self.all()]))
            for a in self.all():
                s = a['session'].split(':')[1]
                if not mail.unread(box, a['id']) or s in stopped | held:
                    waits.pop(a['id'], None)
                elif s in fresh or a['name'] in needs:
                    waits[a['id']] = self.t
                else:
                    waits.setdefault(a['id'], self.t)
                    self.assertLess(self.t - waits[a['id']], 1300 + 700, '%s %s' % (dict(a), say))
            self.assertEqual(box.execute("SELECT count(*) FROM mailbox WHERE body = 'da'").fetchone()[0], 0)
            for a in self.all():
                self.assertEqual(mail.unread(box, a['id'], "('info')"), 0, say)

    def test_at_random(self):
        for seed in self.SEEDS:
            self.go(seed)


class Names(Case):
    def test_every_name_ever_used_means_the_same_chat(self):
        with mock.patch.dict(os.environ, self.env):
            for seed in range(12):
                self.round(seed)

    def round(self, seed):
        r, root = random.Random(seed), self.folder('p%d' % seed)
        db = base.open_box(root, create=True)
        self.addCleanup(db.close)
        ever, tokens, state = {}, {}, {}      # name -> number; number -> first --as; number -> heir/left

        def join():
            i, token, _ = people.join(db, env={}, new='gemini', cwd=root)
            ever[people.name_of(db, i)], tokens[i], state[i] = i, token, 'here'
        for _ in range(3):
            join()
        for step in range(60):
            here = [i for i in state if state[i] == 'here']
            do = r.choice(['name'] * 5 + ['join', 'leave', 'back', 'over'])
            if do == 'join' and len(state) < 9:
                join()
            elif do == 'name' and here:
                i = r.choice(here)
                new = r.choice(POOL + [n for n in ever])
                holder = {k.casefold(): v for k, v in ever.items()}.get(
                    unicodedata.normalize('NFKC', new).casefold())
                a = base.one(db, 'SELECT * FROM agents WHERE id = ?', i)
                try:
                    with base.tx(db):
                        panel.rename(db, a, new)
                    self.assertIn(holder, (None, i), (seed, step, new))
                    ever[people.name_of(db, i)] = i
                except base.Stop:
                    self.assertNotIn(holder, (None, i), (seed, step, new))
            elif do == 'leave' and len(here) > 1:
                i = r.choice(here)
                db.execute('UPDATE agents SET left_at = ? WHERE id = ?', (self.t, i))
                state[i] = 'left'
            elif do == 'back':
                for i in [i for i in state if state[i] == 'left'][:1]:
                    old = r.choice([n for n in ever if ever[n] == i])
                    people.join(db, env={}, as_name=old + tokens[i][-5:])
                    state[i] = 'here'
            elif do == 'over' and len(here) > 1:
                for i in [i for i in state if state[i] == 'left'][:1]:
                    m = r.choice(here)
                    with base.tx(db):
                        mail.post(db, None, [i], 'ask', 'left for %d' % i)
                    people.take_over(db, base.one(db, 'SELECT * FROM agents WHERE id=?', m),
                                     r.choice([n for n in ever if ever[n] == i]))
                    state[i] = m
            self.check(db, ever, tokens, state, (seed, step))

    def check(self, db, ever, tokens, state, where):
        for name, i in ever.items():
            now = people.name_of(db, i)
            for text in {name, name.upper(), name.lower()}:
                if state[i] == 'here':
                    self.assertEqual(mail.recipients(db, 0, text), [i], (where, text))
                else:
                    with self.assertRaises(base.Stop) as e:
                        mail.recipients(db, 0, text)
                    self.assertTrue(str(e.exception).startswith(now + ' 已经'), (where, str(e.exception)))
                self.assertEqual(people.me(db, text + tokens[i][-5:])['id'], i)
            if state[i] == 'left':
                self.assertEqual(people.find(db, name, left=True)['id'], i)


if __name__ == '__main__':
    unittest.main()
