"""Google's Antigravity: who is who, whether a turn runs, and what the chat is told. The records
have the shape that a real chat wrote on 2026-12-28 (1.5.31, app)."""
import json
import os
import time
import unittest

import test_team
from util import Case, ends, until

SAID = {'step_index': 0, 'source': 'USER_EXPLICIT', 'type': 'USER_INPUT', 'status': 'DONE',
        'created_at': '2026-12-28T12:08:40Z', 'content': 'x'}
CALLS = {'step_index': 1, 'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'status': 'DONE',
         'created_at': '2026-12-28T12:08:43Z', 'model': 'gemini-helium-high',
         'input_tokens': 2623, 'cache_read_tokens': 10788, 'output_tokens': 213,
         'tool_calls': [{'name': 'run_command', 'args': {'CommandLine': '"zsh later.sh"'}}]}
RUNS = {'step_index': 2, 'source': 'MODEL', 'type': 'GENERIC', 'status': 'RUNNING',
        'created_at': '2026-12-28T12:08:51Z', 'content': 'x'}
DONE = {'step_index': 3, 'source': 'MODEL', 'type': 'PLANNER_RESPONSE', 'status': 'DONE',
        'created_at': '2026-12-28T12:09:05Z', 'model': 'gemini-helium-high',
        'input_tokens': 15750, 'cache_read_tokens': 0, 'output_tokens': 142, 'content': 'x'}
WAKES = {'step_index': 4, 'source': 'SYSTEM', 'type': 'SYSTEM_MESSAGE', 'status': 'DONE',
         'created_at': '2026-12-28T12:12:00Z', 'content': 'x'}
T0 = 1798459680      # 12:08:00


class Antigravity(Case):
    ask = test_team.Vendors.ask

    def record(self, *steps, chat='gemini-1', folder='antigravity'):
        path = self.folder('.gemini/%s/brain/%s/.system_generated/logs' % (folder, chat))
        with open(os.path.join(path, 'transcript.jsonl'), 'w') as f:
            f.write(''.join(json.dumps(s) + '\n' for s in steps))

    def known(self, question, chat='gemini-1'):
        return self.ask('antigravity', question, chat)

    def test_a_turn_ends_with_an_answer_and_begins_with_whatever_comes_after_it(self):
        self.assertEqual([self.known(q) for q in ('turn', 'life', 'about')], [None, None, {}])
        for folder in ('antigravity', 'antigravity-cli'):
            for steps, runs, at in (((SAID,), True, 40), ((SAID, CALLS), True, 43),
                                    ((SAID, CALLS, RUNS), True, 51),
                                    ((SAID, CALLS, RUNS, DONE), False, 65),
                                    ((SAID, CALLS, RUNS, DONE, WAKES), True, 240)):
                self.record(*steps, chat=folder, folder=folder)
                self.assertEqual(self.known('turn', folder), [runs, T0 + at])

    def test_the_model_and_how_full_it_is(self):
        self.record(SAID, CALLS, RUNS, DONE, WAKES)
        self.assertEqual(self.known('about'), {
            'model': 'gemini-helium', 'effort': 'high', 'context_tokens': 15750})
        self.record(SAID, dict(CALLS, model='claude-opus-5-5'))
        self.assertEqual(self.known('about'), {
            'model': 'claude-opus-5-5', 'effort': None, 'context_tokens': 13411})

    def test_records_of_another_shape_are_no_trouble(self):
        for odd in ({}, {'type': 'PLANNER_RESPONSE'}, [], dict(DONE, created_at=None),
                    dict(RUNS, type='NEW_KIND'), dict(DONE, status='CANCELLED')):
            self.record(SAID, odd)
            self.assertIsNone(self.known('turn'))
        self.record(SAID, dict(DONE, input_tokens=None))
        self.assertEqual(self.known('about'), {})
        self.assertIsNone(self.known('quota'))

    def looked_up(self, *buckets, fails=False):
        """A command line that answers like the real one did on 2026-12-28, and counts the calls."""
        path, self.calls = os.path.join(self.tmp, 'no-agy'), os.path.join(self.tmp, 'calls')
        said = os.path.join(self.tmp, 'said')
        with open(said, 'w') as f:
            json.dump({'status': 'SUCCESS', 'command': {'name': 'usage', 'data': {'groups': [
                {'name': 'Gemini Models', 'buckets': list(buckets)}]}}}, f)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\necho "$@" >> "%s"\n%s\n' % (
                self.calls, 'exit 1' if fails else 'cat "%s"' % said))
        os.chmod(path, 0o755)

    def times(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as f:
            return f.read().count('--log-file /dev/null usage --json')

    def aged(self, name, seconds):
        path = os.path.join(self.tmp, 'local', name)
        os.utime(path, (time.time() - seconds,) * 2)
        return path

    def test_the_quota_is_asked_for_in_the_background(self):
        week = {'id': 'gemini-weekly', 'window': 'weekly', 'reset_time': '2027-01-04T12:08:41Z',
                'remaining_fraction': 0.2083072066307068}
        self.folder('local')
        path = os.path.join(self.tmp, 'local', 'gemini-usage.json')
        self.looked_up(dict(week, id='gemini-other'), week)
        self.record(SAID, DONE)
        self.assertIsNone(self.known('quota'))
        until(lambda: os.path.exists(path))
        q = self.known('quota')
        self.assertEqual(q['windows'], [{'minutes': 10080, 'used': 79.2, 'resets': 1799064521}])
        self.assertAlmostEqual(q['at'], os.path.getmtime(path), 3)
        self.assertEqual(self.times(), 1)
        self.aged('gemini-usage.json', 500)
        self.aged('gemini-usage.json.asked', 500)
        self.record(SAID, DONE, WAKES)      # it works on, but that was just now
        self.assertTrue(self.known('quota'))
        time.sleep(.5)
        self.assertEqual(self.times(), 1)
        self.aged('gemini-usage.json.asked', 700)
        self.assertTrue(self.known('quota'))      # the old one meanwhile
        until(lambda: self.times() == 2 and time.time() - os.path.getmtime(path) < 60)
        self.aged('gemini-usage.json.asked', 7000)
        old = self.aged('gemini-usage.json', 7000)
        for folder, _, names in os.walk(os.path.join(self.home, '.gemini')):
            for n in names:      # nothing done since then
                os.utime(os.path.join(folder, n), (os.path.getmtime(old) - 5,) * 2)
        self.assertTrue(self.known('quota'))
        time.sleep(.5)
        self.assertEqual((self.times(), sorted(os.listdir(os.path.dirname(path)))),
                         (2, ['gemini-usage.json', 'gemini-usage.json.asked']))

    def test_a_paid_account_has_five_hours_too(self):
        """As the real one answered on 2026-12-28. Claude models there have windows of their own,
        without a time while they are full, and now and then they are not told at all."""
        def answer(*more):
            self.looked_up({'id': 'gemini-weekly', 'window': 'weekly', 'remaining_fraction': 1,
                            'reset_time': '2027-01-04T13:27:39Z'},
                           {'id': 'gemini-5h', 'window': '5h', 'remaining_fraction': 0.25,
                            'reset_time': '2026-12-28T18:27:39Z'}, *more)
            os.replace(os.path.join(self.tmp, 'said'),
                       os.path.join(self.folder('local'), 'gemini-usage.json'))
        gemini = [{'minutes': 10080, 'used': 0, 'resets': 1799069259},
                  {'minutes': 300, 'used': 75, 'resets': 1798482459}]
        answer({'id': '3p-weekly', 'window': 'weekly', 'remaining_fraction': 0.9},
               {'id': '3p-5h', 'window': '5h', 'remaining_fraction': 1})
        self.record(SAID, DONE)
        self.assertEqual((self.known('quota')['windows'], self.known('account')), (gemini, None))
        self.record(SAID, dict(DONE, model='claude-opus-5-5-high'))
        self.assertEqual(self.known('account'), 'gemini · claude')
        self.assertEqual(self.known('quota')['windows'], [
            {'minutes': 10080, 'used': 10, 'resets': None},
            {'minutes': 300, 'used': 0, 'resets': None}])
        answer()
        self.assertEqual(self.known('quota')['windows'], [])
        self.record(SAID, dict(DONE, model='another-one'))
        self.assertEqual((self.known('quota'), self.known('account')), (None, None))

    def test_one_that_changes_to_claude_is_not_held_by_the_limit_of_gemini(self):
        """The user picks the model in the chat; from its next step on, the other limit counts."""
        self.record(SAID, DONE)
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1')
        x.run('join', '--role', '开发')
        x.run('usage', '5h:100:%d' % (self.t + 3600))
        self.assertIn('额度用完', x.run('state'))
        self.record(SAID, DONE, WAKES, dict(DONE, model='claude-opus-5-5-high'))
        self.assertIn('额度未知', x.run('state'))
        x.run('usage', '5h:20:%d' % (self.t + 3600))
        self.assertIn('已用 20%', x.run('state'))
        self.record(SAID, DONE)
        self.assertIn('额度用完', x.run('state'))

    def test_a_quota_that_cannot_be_looked_up(self):
        """Not signed in, or no such app: unknown, and not tried again all the time."""
        self.folder('local')
        self.looked_up(fails=True)
        self.record(SAID, DONE)
        for _ in range(3):
            self.assertIsNone(self.known('quota'))
            until(lambda: self.times() == 1)
        self.aged('gemini-usage.json.asked', 700)
        self.assertIsNone(self.known('quota'))
        until(lambda: self.times() == 2)

    def test_answers_that_say_nothing_about_this_chat(self):
        path = os.path.join(self.folder('local'), 'gemini-usage.json')
        self.record(SAID, DONE)
        for odd in ('', 'Error: Please sign in', '{}', '{"command": {"data": {"groups": [{"buckets": '
                    '[{"id": "gemini-weekly", "reset_time": "2027-01-04T12:08:41Z"}]}]}}}'):
            with open(path, 'w') as f:
                f.write(odd)
            self.assertIsNone(self.known('quota'), odd)
        self.record(SAID, dict(DONE, model='another-one'))
        self.looked_up()
        self.assertIsNone(self.known('quota'))
        self.assertEqual(self.times(), 0)

    def test_it_joins_by_itself_and_hears_how_mail_works_there(self):
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1')
        out = x.run('join')
        self.assertRegex(out, '你是 gemini-[a-z]+-[a-z]+')
        self.assertIn('BypassSandbox', out)
        self.assertIsNone(x.join().token)      # its number is known: no password to carry along

    def test_a_sub_task_is_not_the_chat(self):
        """It has a number of its own, and would else join as one more AI."""
        x = self.chat('gemini-1', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1').join()
        sub = self.chat('gemini-2', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1')
        self.assertIn('你是子任务', sub.run('join', code=2))
        self.assertIn(x.name, sub.run('state'))
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)

    def test_its_listener_ends_with_a_letter(self):
        x = self.chat('gemini-1').join('--role', '审查')
        a = self.chat('claude-1').join()
        x.run('inbox')
        x.run('end')
        p = x.watch()
        a.run('send', '--to', x.name, '看一下')
        self.assertIn('看一下', ends(p) + x.run('inbox'))


if __name__ == '__main__':
    unittest.main()
