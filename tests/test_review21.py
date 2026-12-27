"""Reviewer's own: does the state get stuck, or say what is not so?"""
import json
import os
import unittest
from unittest import mock

import test_live_state
from forgeband import base, people
from forgeband.adapters import chatgpt


class Rung(test_live_state.Live):
    def proven(self, chat):
        return self.one('SELECT wake_ok FROM agents WHERE name = ?', chat.name)[0]

    def test_the_user_clicked_hours_later_that_is_no_proof(self):
        """Its app does not run it when the listener ends. In the evening the user writes to it."""
        b = self.chat('claude-2', CLAUDE_PID=str(os.getpid())).join()
        b.run('inbox')
        b.run('end')
        p = b.watch()
        self.a.run('send', '--to', b.name, '看一下')
        test_live_state.ends(p)
        self.later(5 * 3600)
        b.run('inbox')
        self.assertIsNone(self.proven(b))

    def test_control_it_read_at_once(self):
        b = self.chat('claude-2', CLAUDE_PID=str(os.getpid())).join()
        b.run('inbox')
        b.run('end')
        p = b.watch()
        self.a.run('send', '--to', b.name, '看一下')
        test_live_state.ends(p)
        self.later(20)
        b.run('inbox')
        self.assertIsNotNone(self.proven(b))


class Aborted(unittest.TestCase):
    def test_the_user_pressed_stop_in_chatgpt(self):
        lines = [{'timestamp': '2026-12-27T10:00:00.5Z', 'type': 'turn_context', 'payload': {}},
                 {'timestamp': '2026-12-27T10:01:00.5Z', 'type': 'event_msg',
                  'payload': {'type': 'turn_aborted', 'reason': 'interrupted'}}]
        import tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl') as f:
            f.write(''.join(json.dumps(x, separators=(',', ':')) + '\n' for x in lines))
            f.flush()
            with mock.patch.object(chatgpt, 'records', lambda pattern: [(0, f.name)]):
                self.assertIs(chatgpt.turn('s')[0], False)


class Stopped(test_live_state.Live):
    def test_goes_on_by_itself_and_is_at_work(self):
        """The user says in its own window: go on. It runs band resume and works for a while."""
        self.x.run('pause')
        self.x.run('end')
        self.later(60)
        self.x.run('resume')
        self.assertIs(self.state()[0], True)

    def test_end_forgotten_and_the_letter_came_in_the_last_second(self):
        """Its app wrote the end down before its last command of ours was over."""
        self.listen()
        before = len(self.woken())
        self.app(self.x, True)
        self.later(5)
        self.x.run('state')
        self.app(self.x, False)
        self.ask()
        test_live_state.until(lambda: len(self.woken()) > before)



if __name__ == '__main__':
    unittest.main()
