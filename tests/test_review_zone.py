"""The zone the user chose is for the page. The page's process also writes letters to AIs."""
import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unittest

import test_waiting
from test_models import P1


class Letters(test_waiting.Waiting):
    def test_a_letter_of_the_dashboard_has_the_clock_of_this_computer(self):
        self.all_taken()
        self.queue()
        local = os.path.join(self.tmp, 'local')
        with contextlib.closing(sqlite3.connect(os.path.join(local, 'machine.db'))) as db, db:
            db.execute("DELETE FROM uses WHERE who = ?", (db.execute(
                "SELECT who FROM uses WHERE thing = ?", (P1,)).fetchone()[0],))      # now it is free
        with open(os.path.join(local, 'settings.json'), 'w') as f:
            json.dump({'zone': 'Pacific/Kiritimati'}, f)      # 14 hours ahead of UTC
        self.later(400)      # the dashboard makes its page, and does the round of every listener
        subprocess.run([sys.executable, '-B', '-c', 'from forgeband import base, panel, waiting;'
                        ' page = panel.data(); waiting.beat();'
                        ' assert base.zone() is None;'
                        ' assert base.zoned()(base.zone)().key == "Pacific/Kiritimati"'],
                       cwd=self.tool, check=True,
                       env=dict(self.env, PYTHONPATH=self.tool))
        letter = self.news(self.b)
        until = re.search(r'领到了，用到 (?:\d\d-\d\d )?(\d\d):(\d\d)', letter)
        self.assertTrue(until, letter)
        with contextlib.closing(sqlite3.connect(os.path.join(local, 'machine.db'))) as db:
            ends = {time.strftime('%H:%M', time.localtime(e)) for e, in db.execute(
                'SELECT until FROM uses')}
        self.assertIn(':'.join(until.groups()), ends)


for name in dir(test_waiting.Waiting):
    if name.startswith('test_'):
        setattr(Letters, name, None)
del test_waiting
if __name__ == '__main__':
    unittest.main()
