import json
import os
import shutil
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from util import Case
from forgeband import base, mail, quota
from forgeband.adapters import chatgpt as cg


class Review04(Case):
    def setUp(self):
        super().setUp()
        self.chat('chatgpt-1').join()
        for p in (patch.dict(os.environ, self.env), patch.object(cg, 'HOME', self.home),
                  patch.object(cg, 'can_wake', return_value=True),
                  patch.object(base, 'known', {}), patch.object(mail, 'jobs', {})):
            p.start()
            self.addCleanup(p.stop)
        w = patch.object(cg, 'wake', return_value=(True, 'ok'))
        self.wake = w.start()
        self.addCleanup(w.stop)
        self.addCleanup(cg.newest.cache_clear)

    def test_copy_listener(self):
        copy = self.project + '-copy'
        shutil.copytree(self.project, copy)
        away = self.project + '-away'
        os.rename(self.project, away)
        try:
            with closing(base.open_box(copy)) as db:
                self.assertEqual(base.get(db, 'root'), copy)
        finally:
            os.rename(away, self.project)
        with closing(base.machine()) as db:
            for root in (self.project, copy):
                base.register(db, root)
        self.assertIn('同一个团队', base.projects()[1])
        mail.help_others(self.project)
        for thread in mail.jobs.values():
            thread.join()
        self.wake.assert_not_called()

    def check_limits(self, ms):
        folder = Path(self.home) / 'sessions/2026/12/26'
        folder.mkdir(parents=True)
        for i, used in enumerate((100, 20)):
            path = folder / ('rollout-%d.jsonl' % i)
            window = dict(window_minutes=300, used_percent=used, resets_at=self.t+3600)
            payload = dict(type='token_count', rate_limits=dict(limit_id='codex', primary=window))
            stamp = '2026-12-26T12:00:00.%sZ' % (ms if i else '500')
            path.write_text(json.dumps(dict(timestamp=stamp, type='event_msg', payload=payload)))
            os.utime(path, (self.t+i, self.t+i))
        with closing(self.db()) as db:
            quota.refresh(db)
            mail.pump(db, self.project, 0)
        self.wake.assert_not_called()

    def test_equal(self):
        self.check_limits('500')

    def test_older(self):
        self.check_limits('499')
