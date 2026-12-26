import json
from pathlib import Path
from unittest.mock import patch

from util import Case
from forgeband import base, mail
from forgeband.adapters import chatgpt as cg


class Review05(Case):
    def merged(self, files):
        found = []
        for n, values in enumerate(files):
            path = Path(self.tmp) / ('rollout-%d.jsonl' % n)
            with path.open('w') as f:
                for short, week in values:
                    limits = dict(limit_id='codex')
                    for k, m, u in [('primary', 300, short), ('secondary', 10080, week)]:
                        if u is not None:
                            limits[k] = dict(window_minutes=m, used_percent=u,
                                             resets_at=self.t + m * 60)
                    payload = dict(type='token_count', rate_limits=limits)
                    print(json.dumps(dict(timestamp='2026-12-26T12:00:00.123Z',
                                          type='event_msg', payload=payload)), file=f)
            found.append((self.t, str(path)))
        for order in (found, found[::-1]):
            result = cg.newest(tuple(order))
            self.assertEqual({w['minutes']: w['used'] for w in result['windows']},
                             {300: 90, 10080: 97})

    def test_crossed(self):
        self.merged([[(90, 96)], [(89, 97)], [(87, None)]])

    def test_same_file(self):
        self.merged([[(90, 97), (89, 96)]])

    def test_unrelated_team(self):
        roots = [self.folder('p%d' % n) for n in range(4)]
        for root, team in zip(roots, ['a', 'b', 'a', 'a']):
            box = Path(root) / base.BOX
            box.mkdir()
            (box / 'id').write_text(team)
        with patch.object(mail, 'jobs', {}), patch.object(mail, 'tend') as tend:
            mail.aside(roots, roots[0])
            tend.assert_called_once_with(roots[1], False)
            tend.reset_mock()
            mail.aside(roots)
            tend.assert_called_once_with(roots[1], True)
