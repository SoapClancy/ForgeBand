import os
import json
from contextlib import closing
from unittest.mock import patch
from util import Case
from forgeband import base


class Agate31(Case):
    def test_late_answer(self):
        self.env['BAND_LOCAL'] = os.path.join(self.project, '.local')
        a = self.chat('claude-1').join()
        b = self.chat('claude-2').join()
        a.run('board', 'say', '希望保留操作记录')
        self.later(10)
        b.run('board', 'answer', 1, '先到')
        self.assertIn('先到', a.run('inbox'))
        # A queued answer carries its original timestamp even when served later.
        with closing(self.db()) as db:
            base.put(db, 'device-%.3f-2' % (self.t - 5),
                     json.dumps(['answer', [1, '后到', False]]))
        self.later(10)
        b.run('board', 'answer', 1, '最新')
        self.assertIn('后到', a.run('board', 'list'))
        self.assertIn('后到', a.run('inbox'))
        self.assertNotIn('后到', a.run('inbox'))

    def test_wrong_door(self):
        code = self.folder('maker/.local/versions/abc')
        other = self.folder('unrelated')
        os.symlink(other, os.path.join(self.tmp, 'maker/.local/current'))
        with open(os.path.join(other, 'band'), 'w') as f:
            f.write('unrelated')
        with patch.object(base, 'CODE', code):
            self.assertEqual(base.door(), code)
