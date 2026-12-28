from util import Case
import test_antigravity as ag


class Other(Case):
    record = ag.Antigravity.record
    known = ag.Antigravity.known
    ask = ag.Antigravity.ask

    def test_mixed(self):
        for key in ['CODEX_THREAD_ID', 'CLAUDE_CODE_SESSION_ID']:
            x = self.chat('gemini-1', **{key:'other'})
            self.assertIn('认不准', x.run('join', code=2))

    def test_running_answer(self):
        self.record(ag.SAID, dict(ag.DONE, status='RUNNING'))
        result = self.known('turn')
        self.assertTrue(result is None or result[0], result)

    def test_string_counts(self):
        self.record(dict(ag.DONE, input_tokens='15750', cache_read_tokens='0'))
        self.assertIn(self.known('about').get('context_tokens'), (None, 15750))

    def test_mixed_child(self):
        self.chat('gemini-1').join()
        sub = self.chat('gemini-2', ANTIGRAVITY_ROOT_CONVERSATION_ID='gemini-1',
                        CODEX_THREAD_ID='chatgpt-9')
        out = sub.run('join', code=2)
        if '--new' in out:
            sub.run('join', '--new', 'gemini', code=2)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)
