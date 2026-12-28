import os
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from util import Case
from forgeband import base, mail, waiting, panel, device, people, quota, work


class Switch(Case):
    def test_user_quote(self):
        self.chat('claude-1').join()
        with closing(self.db()) as db:
            a = people.team(db)[0]
            prefix = base.english()[waiting.ASKING]
            with base.tx(db):
                user = mail.post(db, None, [a['id']], 'user', prefix + 'please explain this message')
                tool = mail.post(db, None, [a['id']], 'ask', prefix + 'test')
            waiting.answered(db, a)
            state = lambda i: base.one(db, 'SELECT state FROM letters WHERE message=?', i)[0]
            self.assertEqual(state(tool), 'handled')
            self.assertEqual(state(user), 'stored')

    def test_bad_settings(self):
        local = Path(self.env['BAND_LOCAL'])
        local.mkdir(exist_ok=True)
        with patch.dict(os.environ, self.env, clear=True), patch.object(base, 'zoned', True):
            for data in ('{"language":', '{"language":"en","zone":42}'):
                (local / 'settings.json').write_text(data)
                panel.mood(dict(paused=False, held=self.t))

    def test_switch(self):
        self.assertEqual(device.key('real:ABC'), device.key('真机:ABC'))
        self.assertEqual(device.key('app:ABC.app'), device.key('应用:ABC'))
        self.assertEqual(people.role_key('Review'), people.role_key('审查'))
        self.assertEqual(work.key(work.RISK,'high',''),work.key(work.RISK,'高',''))
        self.assertEqual(quota.parse({'name':'a'},'model 5h:72:?')[:4],
                         quota.parse({'name':'a'},'模型5h:72:未知')[:4])

    def test_readonly(self):
        a = self.chat('claude-1').join()
        d = Path(self.env['BAND_LOCAL'])
        (d / 'settings.json').write_text('{"language":"en"}')
        with patch.dict(os.environ, self.env, clear=True):
            d.chmod(0o500)
            try:
                with self.assertRaises(OSError):
                    base.choose('language', 'zh')
                self.assertEqual(base.language(), 'en')
                self.assertIn('en', panel.run())
                self.assertIn('inbox', a.run('state').lower() + a.run('rules').lower())
            finally:
                d.chmod(0o700)
