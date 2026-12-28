"""Google's Antigravity: who is who, whether a turn runs, and what the chat is told. The records
have the shape that a real chat wrote on 2026-12-28 (1.5.31, app)."""
import json
import os
import unittest

import test_team
from util import Case, ends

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
