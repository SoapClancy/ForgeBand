"""What a task took: the time and the tokens of each model, at each strength. The records have the
shape that real chats wrote in December 2026."""
import json
import os
import time
import unittest
from unittest import mock

from test_panel import Panel
from util import START, Case, until

from forgeband import base, panel, spent
from forgeband.adapters import chatgpt, generic

OPUS, SONNET = ('claude-opus-5-6', 'xhigh'), ('claude-sonnet-5-6', 'medium')


def iso(at):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(at)) + ('%.3fZ' % (at % 1))[1:]


def said(at, text='x', **more):
    return dict({'type': 'user', 'timestamp': iso(START + at), 'message': {'content': text}}, **more)


def answer(at, new=0, out=0, again=0, on=True, kind=OPUS, mark=None, **more):
    return dict({'type': 'assistant', 'timestamp': iso(START + at), 'effort': kind[1], 'message': {
        'id': mark or 'm%s' % at, 'model': kind[0], 'stop_reason': 'tool_use' if on else 'end_turn',
        'usage': {'input_tokens': 1, 'cache_creation_input_tokens': new - 1,
                  'cache_read_input_tokens': again, 'output_tokens': out}}}, **more)


class Spent(Case):
    def setUp(self):
        super().setUp()
        for x in (mock.patch.dict(os.environ, self.env), mock.patch.dict(spent.live, clear=True),
                  mock.patch.object(chatgpt, 'HOME', os.path.join(self.home, '.codex'))):
            x.start()
            self.addCleanup(x.stop)
        self.a = self.chat('claude-1').join('--role', '开发')
        self.a.run('inbox')

    def write(self, name, *lines, folder='.claude/projects/p', mode='w'):
        path = os.path.join(self.folder(folder), name + '.jsonl')
        with open(path, mode) as f:
            f.write(''.join(json.dumps(x) + '\n' for x in lines))
        os.utime(path, (self.t, self.t))
        return path

    def begin(self, title='活', who=None, at=0):
        self.at(START + at)
        self.a.run('task', 'add', title, '--risk', '低')
        n = self.one('SELECT max(id) FROM tasks')[0]
        (who or self.a).run('task', 'claim', n)
        return n

    def end(self, n, at):
        self.at(START + at)
        if self.one('SELECT state FROM tasks WHERE id = ?', n)[0] == 'doing':
            self.a.run('deliver', n)
        self.a.run('task', 'close', n, '好了')

    def took(self, n=1):
        """[(model, strength, seconds, new, written, read again)], or only a name: nobody knows."""
        with base.open_box(self.project) as db:
            return [(r['model'].replace('claude-', ''), r['effort'], round(r['time']), r['new'],
                     r['written'], r['again']) if r['model'] else r['agent'] for r in spent.of(db, n)]

    def test_time_and_tokens(self):
        self.begin(at=10)
        self.write('claude-1', said(0), answer(5, 100, 10, 1000), said(20), answer(50, 7, 5, 2000),
                   said(60), answer(90, 3, 2, 3000, on=False), said(400), answer(430, 1, 1, 1))
        self.at(START + 440)
        # from its claim on; what it waited for between the turns is no work
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 80 + 30, 11, 8, 5001)])

    def test_each_model_and_strength(self):
        self.begin()
        low = (OPUS[0], 'low')
        self.write('claude-1', said(0), answer(10, 5, 1), said(12), answer(30, 5, 2, kind=low), said(31),
                   answer(100, 5, 3, kind=SONNET), said(101), answer(111, 5, 4))
        self.at(START + 120)
        self.assertEqual(self.took()[0], ('sonnet-5-6', 'medium', 70, 5, 3, 0))      # most time on top
        self.assertEqual({r[:2]: r[2:] for r in self.took()}, {
            ('opus-5-6', 'xhigh'): (10 + 1 + 10, 10, 5, 0), ('opus-5-6', 'low'): (20, 5, 2, 0),
            ('sonnet-5-6', 'medium'): (70, 5, 3, 0)})

    def test_one_answer_over_several_lines(self):
        self.begin()
        self.write('claude-1', said(1), answer(2, 9, 1, 50, mark='x'), answer(3, 9, 8, 50, mark='x'),
                   answer(4, 9, 8, 50, mark='x', on=False))
        self.at(START + 9)
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 3, 9, 8, 50)])

    def test_sub_tasks_count_and_side_by_side_time_only_once(self):
        self.begin()
        self.write('claude-1', said(1), answer(10, 5, 1), said(70), answer(71, 5, 1, on=False))
        self.write('agent-1', said(20), answer(50, 100, 10), folder='.claude/projects/p/claude-1/subagents')
        self.write('agent-2', said(20), answer(60, 100, 10, kind=SONNET), said(61), answer(
            80, 100, 10, kind=SONNET), folder='.claude/projects/p/claude-1/subagents/workflows/w')
        self.at(START + 90)
        self.assertEqual({r[:2]: r[2:] for r in self.took()}, {
            ('opus-5-6', 'xhigh'): (70, 110, 12, 0), ('sonnet-5-6', 'medium'): (60, 200, 20, 0)})

    def test_what_it_began_last_is_what_it_is_at(self):
        one = self.begin('一')
        self.write('claude-1', said(0), *[answer(t, 10, 1) for t in range(10, 200, 10)])
        two = self.begin('二', at=50)      # the answer at that very moment is still for the first
        self.end(two, 95)
        self.end(one, 145)
        self.at(START + 200)
        self.assertEqual(self.took(two), [('opus-5-6', 'xhigh', 45, 40, 4, 0)])
        self.assertEqual(self.took(one), [('opus-5-6', 'xhigh', 100, 100, 10, 0)])

    def test_who_reviews_and_who_mends_it(self):
        b = self.chat('claude-2').join('--role', '审查')
        self.a.run('task', 'add', '活')
        self.a.run('task', 'claim', 1)
        self.at(START + 100)
        self.a.run('deliver', 1, '--commit', self.first, '--to', b.name, '--note', '好了')
        self.at(START + 110)
        b.run('inbox')
        self.at(START + 150)
        b.run('review', 1, '--commit', self.first, '--change', '--issue', '一般：不对')
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(20, 400, 20)])
        self.write('claude-2', said(105), *[answer(t, 1, 1, kind=SONNET) for t in range(115, 400, 10)])
        self.at(START + 400)
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 380, 19, 19, 0),
                                       ('sonnet-5-6', 'medium', 40, 4, 4, 0)])      # until its verdict
        with base.open_box(self.project) as db:
            self.assertEqual([r['own'] for r in spent.of(db, 1)], [True, False])

    def test_what_waits_for_a_review_gives_way(self):
        one = self.begin('一')
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(10, 310, 10)])
        self.at(START + 50)
        self.a.run('deliver', one)
        two = self.begin('二', at=100)
        self.at(START + 150)
        self.a.run('deliver', two)      # both wait: the later one
        self.end(two, 200)
        self.end(one, 250)
        self.assertEqual([self.took(n)[0][2] for n in (one, two)], [150, 100])

    def test_what_is_still_in_hand_comes_before_what_waits(self):
        one = self.begin('一')
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(10, 310, 10)])
        two = self.begin('二', at=100)
        self.at(START + 150)
        self.a.run('deliver', two)
        self.at(START + 250)
        self.assertEqual([self.took(n)[0][2] for n in (one, two)], [200, 50])

    def test_nobody_works_for_hours_without_a_sign(self):
        self.begin()
        self.write('claude-1', said(0), answer(10, 1, 1), said(10 + 601), answer(620, 1, 1), said(1220),
                   answer(1230, 1, 1, on=False))
        self.at(START + 1300)
        self.assertEqual(self.took()[0][2], 10 + 9 + 600 + 10)

    def test_what_was_written_before_it_ran(self):
        """A line that the user wrote while it worked is put down later, with its own time."""
        self.begin()
        self.write('claude-1', said(1), answer(100, 1, 1, on=False), said(50), said(300), answer(310, 1, 1))
        self.at(START + 400)
        self.assertEqual(self.took()[0][2], 99 + 10)

    def test_a_turn_that_the_app_began(self):
        self.begin()
        self.write('claude-1', said(1), answer(10, 1, 1, on=False), said(20, isMeta=True), answer(50, 1, 1),
                   said(55, isMeta=True), said(60), answer(70, 1, 1, on=False),
                   said(80, '<command-name>/x'), said(90, isMeta=True), said(200), answer(210, 1, 1, on=False))
        self.at(START + 400)
        self.assertEqual(self.took()[0][2], 9 + 50 + 10)      # what the user clicks is no work

    def test_who_gave_it_back_or_left(self):
        self.begin()
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(10, 300, 10)])
        self.at(START + 50)
        self.a.run('task', 'release', 1, '不会')
        self.at(START + 300)
        self.assertEqual(self.took()[0][2], 50)
        self.a.run('task', 'claim', 1)
        self.a.run('leave', '到这里')
        self.write('claude-1', *[answer(t, 1, 1) for t in range(300, 400, 10)], mode='a')
        self.at(START + 400)
        self.assertLess(self.took()[0][2], 65)

    def test_who_takes_over(self):
        self.begin()
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(10, 300, 10)])
        self.write('claude-2', said(0), *[answer(t, 1, 1, kind=SONNET) for t in range(10, 300, 10)])
        self.at(START + 50)
        self.a.run('leave', '额度没了')
        self.at(START + 105)
        b = self.chat('claude-2').join('--takeover', self.a.name)
        self.at(START + 205)
        self.assertEqual({r[0]: r[2] for r in self.took()}, {'opus-5-6': 50, 'sonnet-5-6': 100})
        b.run('leave', '不做了')
        c = self.chat('claude-3').join()
        c.run('task', 'claim', 1)
        self.write('claude-3', said(0), *[answer(t, 1, 1, kind=(OPUS[0], 'low')) for t in range(10, 300, 10)])
        self.chat('claude-2').run('join')      # is back, for something else
        self.at(START + 300)
        self.assertEqual({r[:2]: r[2] for r in self.took()}, {
            ('opus-5-6', 'xhigh'): 50, ('sonnet-5-6', 'medium'): 100, ('opus-5-6', 'low'): 95 - 10})

    def test_one_after_the_other_takes_it_without_a_word(self):
        self.begin()
        chats = [self.chat('claude-%d' % n).join() for n in (2, 3)]
        for n in (1, 2, 3):
            self.write('claude-%d' % n, said(0), *[answer(t, 1, 1) for t in range(100, 15000, 100)])
        for k, b in enumerate(chats, 1):
            self.at(START + 5000 * k)
            b.run('task', 'claim', 1)
        self.at(START + 12000)
        with base.open_box(self.project) as db:
            self.assertEqual([[(round(x - START), round(y - START)) for x, y in spent.spells(db, a, 1)]
                              for a in db.execute('SELECT * FROM agents').fetchall()], [
                                  [(0, 5000)], [(5000, 10000)], [(10000, 12000)]])

    def test_who_reviews_goes_on_when_the_task_changes_hands(self):
        self.a.run('task', 'add', '活')
        self.a.run('task', 'claim', 1)
        b, c = self.chat('claude-2').join('--role', '审查'), self.chat('claude-3').join()
        self.a.run('deliver', 1, '--commit', self.first, '--to', b.name, '--note', '好了')
        b.run('inbox')
        self.at(START + 5000)
        c.run('task', 'claim', 1)
        self.at(START + 5010)
        with base.open_box(self.project) as db:
            who = db.execute('SELECT * FROM agents WHERE id = 2').fetchone()
            self.assertEqual([round(y - x) for x, y in spent.spells(db, who, 1)], [5010])

    def test_who_comes_back(self):
        self.begin()
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(10, 500, 10)])
        for do, at in (('leave', 50), ('join', 100), ('leave', 150)):
            self.at(START + at)
            self.a.run(do, *['额度没了'] * (do == 'leave'))
        self.at(START + 200)
        self.assertEqual(self.took()[0][2], 100)
        self.at(START + 300)
        self.a.run('join')
        self.at(START + 320)
        self.a.run('join')      # was there all the time
        self.at(START + 330)
        self.assertEqual(self.took()[0][2], 130)

    def test_it_is_put_away_when_the_task_is_over(self):
        self.begin()
        path = self.write('claude-1', said(0), answer(30, 5, 1))
        self.end(1, 40)
        root = os.path.realpath(self.project)
        self.at(START + 50)
        spent.keep(root)
        self.assertIsNone(self.one("SELECT 1 FROM meta WHERE key = 'spent-1'"))      # still writes
        self.at(START + 101)
        spent.keep(root)
        os.remove(path)
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 30, 5, 1, 0)])
        self.begin('二', at=200)
        self.write('claude-1', said(200), *[answer(t, 1, 1) for t in range(201, 230)])
        self.begin('三', at=201)
        self.begin('四', at=202)
        self.end(3, 210)
        self.end(4, 220)
        self.a.run('task', 'add', '没人接过')
        self.a.run('task', 'drop', 5, '不要了')
        self.at(START + 400)
        for found in ([1, 4], [1, 3, 4], [1, 3, 4]):      # the latest is wanted first
            spent.keep(root)
            self.assertEqual([r[0] for r in self.db().execute(
                "SELECT key FROM meta WHERE key LIKE 'spent-%' ORDER BY key")], [
                    'spent-%d' % n for n in found])

    def test_what_is_not_there_yet_may_come(self):
        kept = lambda: [r[0] for r in self.db().execute(
            "SELECT key FROM meta WHERE key LIKE 'spent-%' ORDER BY key")]
        for title, at in (('一', 0), ('二', 20), ('三', 40)):
            self.end(self.begin(title, at=at), at + 10)
        root = os.path.realpath(self.project)
        self.write('claude-1', said(0), answer(5, 1, 1))
        self.at(START + 200)
        for _ in range(4):      # the unknown ones do not hold up the others
            spent.keep(root)
        self.assertEqual(kept(), ['spent-1'])
        self.write('claude-1', said(20), answer(25, 1, 1))
        spent.keep(root)
        self.assertEqual(kept(), ['spent-1'])      # not every quarter of a minute
        self.assertEqual(self.took(2), [('opus-5-6', 'xhigh', 5, 1, 1, 0)])
        self.at(START + 200 + 3600)
        for _ in range(3):
            spent.keep(root)
        self.assertEqual(kept(), ['spent-1', 'spent-2'])
        self.at(START + 50 + 86400 - 1)
        spent.keep(root)
        self.assertEqual(kept(), ['spent-1', 'spent-2'])
        self.at(START + 50 + 86400 + 3600)
        spent.keep(root)
        self.assertEqual((kept(), self.took(3)), (['spent-1', 'spent-2', 'spent-3'], [1]))

    def test_one_odd_line_is_left_out_and_not_the_rest(self):
        self.begin()
        good, odd = answer(10, 5, 1), answer(20, 7, 1)
        for change in (dict(timestamp=None), dict(timestamp='x'), dict(message=None), dict(message='x'),
                       dict(message=dict(odd['message'], usage={'input_tokens': '7'})), dict(effort={}),
                       dict(message=dict(odd['message'], usage=[1])), dict(message=dict(
                           odd['message'], model=5)), dict(type=5)):
            self.write('claude-1', said(0), [], 'assistant', None, dict(odd, **change), good)
            self.at(START + 60)
            self.assertEqual(self.took()[0][3:], (5, 1, 0), change)

    def test_answers_without_a_number_of_their_own(self):
        self.begin()
        two = [answer(10, 100, 1), answer(20, 20, 1)]
        for x in two:
            del x['message']['id']
        self.write('claude-1', said(0), *two)
        self.at(START + 60)
        self.assertEqual(self.took()[0][3:], (120, 2, 0))

    def test_one_that_cannot_be_counted_does_not_hold_up_the_others(self):
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(1, 50)])
        self.end(self.begin(), 10)
        self.end(self.begin('二', at=20), 30)
        self.at(START + 100)
        root, right = os.path.realpath(self.project), spent.reckon
        with mock.patch.object(spent, 'reckon', lambda db, i: 1 / 0 if i == 2 else right(db, i)):
            self.assertRaises(ZeroDivisionError, spent.keep, root)
            spent.keep(root)
        self.assertEqual(self.one("SELECT count(*), max(key) FROM meta WHERE key LIKE 'spent-%'")[:], (
            1, 'spent-1'))

    def brief(self, n=1):
        with base.open_box(self.project) as db:
            r = spent.brief(db, os.path.realpath(self.project))[n]
            return r['time'], r['written'], r['part'], r['back']

    def test_what_is_under_way_is_counted_while_somebody_looks(self):
        root = os.path.realpath(self.project)
        self.begin()
        self.a.run('task', 'add', '没人接')
        self.write('claude-1', said(0), answer(30, 5, 3), said(31), answer(40, 5, 4))
        self.at(START + 50)
        spent.keep(root)
        self.assertEqual(self.brief(), (0, 0, False, 0))      # nobody looks
        spent.keep(root, True)
        self.assertEqual((self.brief(), list(spent.live)), ((40, 7, False, 0), [(root, 1)]))
        self.write('claude-1', said(0), answer(100, 5, 9))
        self.at(START + 109)
        spent.keep(root, True)
        self.assertEqual(self.brief(), (40, 7, False, 0))      # once a minute
        self.at(START + 111)
        spent.keep(root, True)
        self.assertEqual(self.brief(), (100, 9, False, 0))
        spent.live[root, 1] = START + 9999, []
        spent.keep(root, True)      # the clock was put back
        self.assertEqual(self.brief(), (100, 9, False, 0))
        self.end(1, 112)
        self.assertEqual(self.brief(), (100, 9, False, 0))      # until it is put away
        self.write('claude-1', said(0), answer(100, 5, 9), said(101), answer(110, 5, 1))
        self.at(START + 180)
        spent.keep(root)
        self.assertEqual(self.brief(), (110, 10, False, 0))
        spent.live.clear()
        self.assertEqual(self.brief(), (110, 10, False, 0))

    def test_what_nobody_can_read_makes_it_at_least(self):
        root, b = os.path.realpath(self.project), self.chat('claude-2').join('--role', '审查')
        self.begin()
        self.write('claude-1', said(0), answer(30, 5, 3))
        self.at(START + 50)
        v = self.commit('v1')
        self.a.run('deliver', 1, '--commit', v, '--to', b.name)
        b.run('inbox')
        self.at(START + 60)
        b.run('review', 1, '--commit', v, '--change', '--issue', '一般：门是歪的')
        spent.keep(root, True)
        self.assertEqual(self.brief(), (30, 3, True, 1))
        self.at(START + 70)
        db = self.db()
        db.execute("UPDATE tasks SET state = 'closed', closed = ?", (START + 70,))
        db.commit()
        db.close()
        self.at(START + 200)
        spent.live.clear()      # the page was started again
        spent.keep(root)      # not put away yet: the rest may still come
        self.assertEqual(self.brief(), (30, 3, True, 1))
        self.assertIsNone(self.one("SELECT 1 FROM meta WHERE key = 'spent-1'"))

    def test_one_under_way_that_cannot_be_counted_does_not_hold_up_the_others(self):
        self.begin()
        self.begin('二', at=20)
        self.write('claude-1', said(0), *[answer(t, 1, 1) for t in range(1, 50)])
        self.at(START + 100)
        root, right = os.path.realpath(self.project), spent.reckon
        with mock.patch.object(spent, 'reckon', lambda db, i: 1 / 0 if i == 1 else right(db, i)):
            self.assertRaises(ZeroDivisionError, spent.keep, root, True)
            spent.keep(root, True)
        self.assertEqual([self.brief(n)[1] for n in (1, 2)], [0, 29])

    def test_of_those_under_way_one_is_counted_each_time(self):
        """The same loop wakes the chats, so it is never kept for long."""
        root, seen = os.path.realpath(self.project), []
        for title in ('一', '二', '三'):
            self.begin(title)
        with mock.patch.object(spent, 'reckon', lambda db, i: seen.append(i) or []):
            for at in (100, 101, 102, 103, 165, 230, 231):
                self.at(START + at)
                spent.keep(root, True)
        self.assertEqual(sorted(seen[:3]), [1, 2, 3])
        self.assertEqual(seen[3:], seen[:3])      # the one that waited longest is next

    def test_no_wake_up_waits_for_the_counting(self):
        with mock.patch.object(panel.mail, 'aside', side_effect=[None, StopIteration]) as wake, \
                mock.patch.object(panel, 'clicked'), mock.patch.object(spent, 'keep') as keep:
            self.assertRaises(StopIteration, panel.carry)
        self.assertEqual((wake.call_count, keep.call_count), (2, 0))

    def test_only_a_page_that_somebody_sees_has_it_counted(self):
        asked = mock.Mock()
        with mock.patch.object(panel, 'watched') as watched, mock.patch.object(panel, 'data'):
            for asked.path, n in (('/data?away', 0), ('/data', 1)):
                panel.Page.do_GET(asked)
                self.assertEqual(watched.set.call_count, n)
        self.assertEqual([c[0][0] for c in asked.reply.call_args_list], [200, 200])

    def test_a_chat_that_nobody_can_read(self):
        self.begin()
        self.assertEqual(self.took(), [1])
        self.write('claude-1', {'type': 'assistant', 'timestamp': 'x'})
        self.assertEqual(self.took(), [1])
        self.a.run('task', 'add', '没人接')
        self.assertEqual(self.took(2), [])

    def test_a_long_record_is_not_read_whole(self):
        self.begin()
        fill = 'x' * 1000
        old = [answer(t / 10 - 9000, 1, 1, pad=fill) for t in range(9000)]
        path = self.write('claude-1', *old, said(0), answer(30, 5, 1), said(-5000), answer(40, 5, 1),
                          *[answer(5000 + t, 1, 1, pad=fill) for t in range(3000)])
        self.assertGreater(os.path.getsize(path), 8 * 2 ** 20)
        read = []
        with mock.patch.object(generic, 'stamp', lambda d, stamp=generic.stamp: read.append(1) or stamp(d)):
            found = list(generic.after(path, START, START + 60, 'assistant', 'user'))
        self.assertLess(len(read), 1500)
        self.assertEqual([d['message']['usage']['input_tokens'] for at, d in found
                          if START <= at <= START + 60 and d['type'] == 'assistant'], [1, 1])
        self.at(START + 60)
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 40, 10, 2, 0)])


class ChatGPT(Spent):
    def rollout(self, name, *lines, of=None):
        head = {'timestamp': iso(START - 9), 'type': 'session_meta', 'payload': dict(
            {'id': name}, **{'session_id': of} if of else {})}
        return self.write('rollout-x-' + name, head, *[
            {'timestamp': iso(START + at), 'type': kind, 'payload': p} for at, kind, p in lines],
            folder='.codex/sessions/2026/12/26')

    def test_a_chat_and_its_sub_task(self):
        turn = lambda at, effort: (at, 'turn_context', {'model': 'gpt-6', 'effort': effort})
        event = lambda at, what: (at, 'event_msg', {'type': what})
        self.sums = 0

        def used(at, new, out, again):
            self.sums += new + out + again
            return at, 'event_msg', {'type': 'token_count', 'info': {
                'total_token_usage': {'total_tokens': self.sums}, 'last_token_usage': {
                    'input_tokens': new + again, 'cached_input_tokens': again, 'output_tokens': out}}}
        c = self.chat('chatgpt-1').join()
        self.begin(who=c, at=20)
        again = used(60, 5, 1, 100)
        self.rollout('chatgpt-1', event(1, 'task_started'), turn(1, 'low'), used(10, 99, 9, 9), again,
                     (70, again[1], again[2]), event(80, 'task_complete'), event(200, 'task_started'),
                     turn(201, 'high'), used(230, 7, 2, 0), event(240, 'turn_aborted'),
                     (300, 'event_msg', {'type': 'token_count', 'info': None}), (301, 'x', None))
        self.rollout('kid', turn(30, 'high'), used(50, 1000, 1, 0), of='chatgpt-1')
        self.rollout('other', turn(30, 'high'), used(50, 5000, 1, 0), of='chatgpt-2')
        self.at(START + 400)
        self.assertEqual({r[:2]: r[2:] for r in self.took()}, {
            ('gpt-6', 'low'): (60, 5, 1, 100), ('gpt-6', 'high'): (40 + 20, 1007, 3, 0)})


class Antigravity(Spent):
    def test_a_chat_and_its_sub_task(self):
        def step(at, tokens=None, kind='PLANNER_RESPONSE', calls=(), model='gemini-4-high'):
            d = {'type': kind, 'status': 'DONE', 'created_at': iso(START + at), 'tool_calls': list(calls)}
            return dict(d, model=model, **dict(zip(
                ('input_tokens', 'output_tokens', 'cache_read_tokens'), tokens))) if tokens else d
        logs = '.gemini/antigravity/brain/%s/.system_generated'
        g = self.chat('gemini-1').join()
        self.begin(who=g)
        self.write('transcript', step(1, kind='USER_INPUT'), step(10, (5, 1, 100), calls='x'),
                   step(30, kind='GENERIC'), step(40, (5, 1, 100)), folder=logs % 'gemini-1' + '/logs')
        self.write('transcript', step(12, kind='USER_INPUT'), step(25, (50, 1, 0), model='claude-x-low'),
                   folder=logs % 'kid' + '/logs')
        with open(os.path.join(self.folder(logs % 'gemini-1' + '/subagents'), 'kid.json'), 'w') as f:
            f.write('{}')
        with open(os.path.join(self.folder(logs % 'kid' + '/subagents'), 'grandkid.json'), 'w') as f:
            f.write('{}')
        self.write('transcript', step(13, kind='USER_INPUT'), step(23, (7, 1, 0), model='y-low'), {},
                   dict(step(24, kind='GENERIC'), status='ERROR'), dict(step(90), type='NEW'),
                   folder=logs % 'grandkid' + '/logs')
        self.at(START + 100)
        self.assertEqual(self.took(), [('gemini-4', 'high', 39, 10, 2, 200), ('x', 'low', 13, 50, 1, 0),
                                       ('y', 'low', 10, 7, 1, 0)])


class Shown(Panel, Spent):
    def test_the_page_gets_it_and_puts_it_away(self):
        self.begin()
        self.write('claude-1', said(0), answer(30, 5, 1))
        self.end(1, 50)
        self.begin('二', at=60)
        self.a.run('task', 'add', '没人接')
        db = self.db()
        db.execute("UPDATE agents SET name = '小王'")      # as the user may
        db.close()
        self.at(START + 120)
        self.open()
        until(lambda: self.one("SELECT 1 FROM meta WHERE key = 'spent-1'"))
        self.write('claude-1', said(60), answer(90, 7, 2, on=False))      # the old ones are gone
        one, two, three = (self.look(task=n) for n in (1, 2, 3))
        self.assertEqual([(t['begun'], t['ended']) for t in (one, two, three)], [
            (START, START + 50), (START + 60, None), (None, None)])
        row = {'agent': 1, 'who': '小王', 'provider': 'claude', 'own': True, 'model': OPUS[0],
               'effort': 'xhigh', 'time': 30, 'new': 5, 'written': 1, 'again': 0,
               'cost': 0, 'least': True}      # nobody knows a price here
        self.assertEqual([t['spent'] for t in (one, two, three)], [
            [row], [dict(row, new=7, written=2)], []])
        kept = json.loads(self.ask('/data')[2])['projects'][0]['kept']      # as the lists show it
        self.assertEqual(kept['Done'][0]['took'], {
            'time': 30, 'written': 1, 'part': False, 'back': 0, 'cost': 0, 'least': True})
        until(lambda: json.loads(self.ask('/data')[2])['projects'][0]['tasks'][0]['took']['written'])


for name in dir(Spent):      # only once
    if name.startswith('test_'):
        for other in (ChatGPT, Antigravity, Shown):
            if name not in vars(other):
                setattr(other, name, None)

if __name__ == '__main__':
    unittest.main()
