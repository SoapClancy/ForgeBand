import json
import os
import time
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from util import Case
from forgeband import mail, quota
from forgeband.adapters import chatgpt as cg


class ReviewQuota(Case):
    def probe(self, mode):
        self.chat('chatgpt-1').join()
        home = Path(self.home) / '.codex'
        path = home / 'sessions/2026/12/26/rollout-x-chatgpt-1.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)

        def add(ts, died=False):
            payload = dict(type='token_count', rate_limits=dict(limit_id='codex',
                           primary=dict(window_minutes=300, used_percent=20,
                                        resets_at=int(self.t)+3600)))
            if died:
                payload = dict(type='task_complete', error=dict(
                    codex_error_info='usage_limit_exceeded'))
            with path.open('a') as f:
                print(json.dumps(dict(timestamp='2026-12-26T12:00:'+ts+'Z',
                                      type='event_msg', payload=payload)), file=f)

        cg.newest.cache_clear()
        self.addCleanup(cg.newest.cache_clear)
        with patch.dict(os.environ, self.env), patch.object(cg, 'HOME', str(home)), \
                patch.object(cg, 'can_wake', return_value=True), \
                patch.object(cg, 'wake', return_value=(True, 'ok')) as wake, \
                patch.object(time, 'monotonic', return_value=10), closing(self.db()) as db:
            add('00.100')
            quota.refresh(db)
            add('00.900' if mode == 'same' else '01.000', True)
            if mode != 'cache':
                cg.newest.cache_clear()
            self.assertTrue(cg.cut('chatgpt-1'))
            quota.refresh(db)
            mail.pump(db, self.project, 0)
            wake.assert_not_called()

    def test_same_second(self):
        self.probe('same')

    def test_cached(self):
        self.probe('cache')

    def test_control(self):
        self.probe('later')

