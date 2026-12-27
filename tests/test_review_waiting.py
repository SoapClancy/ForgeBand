"""Waiting for a simulator: a night's sleep, a project that is busy, and who may stop waiting."""
import contextlib
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
import unittest

import test_waiting
from test_models import OLD, P1, P2, P3, PHONE
from test_waiting import GOT


class Queue(test_waiting.Waiting):
    def rows(self):
        with contextlib.closing(sqlite3.connect(os.path.join(self.tmp, 'local', 'machine.db'))) as db:
            return db.execute('SELECT * FROM waiting').fetchall()

    def test_the_next_morning_it_can_wait_again(self):
        """Nobody listened all night. The old entry is dead, but still there."""
        self.all_taken()
        self.queue()
        self.later(10 * 3600)
        self.claim(self.a, P1, P2, more=['--minutes', '240'])
        self.claim(self.c, P3, OLD, more=['--minutes', '240'])
        self.assertIn('替你排上队了', self.queue())
        self.a.run('device', 'release', P1, '--leave-on')
        self.assertIn(GOT, self.news(self.b))

    def test_a_busy_project_keeps_its_place(self):
        """Something holds the project of who waits for a few seconds."""
        self.all_taken()
        self.queue()
        hold = os.open(os.path.join(self.other, '.forgeband'), os.O_RDONLY)
        fcntl.flock(hold, fcntl.LOCK_EX)
        self.beat(301)
        os.close(hold)
        self.assertEqual(len(self.rows()), 1)

    def test_it_ends_while_somebody_tries_for_it(self):
        """It stops waiting (or got it from another process) while this one asks simctl."""
        self.all_taken()
        self.queue()
        self.later(1000)
        out = subprocess.run([sys.executable, '-B', '-c', '''
from contextlib import closing
from forgeband import device, waiting
real = device.claim
def claim(*args, **more):
    try:
        return real(*args, **more)
    finally:
        with closing(waiting.shared()) as db:
            db.execute('DELETE FROM waiting')
device.claim = claim
waiting.beat()
'''], cwd=self.tool, env=dict(self.env, PYTHONPATH=self.tool), stderr=subprocess.PIPE)
        self.assertEqual(out.returncode, 0, out.stderr.decode()[-300:])

    def test_whoever_took_over_can_stop_waiting(self):
        self.all_taken()
        self.queue()
        self.later(700)
        d = self.chat('claude-9')
        d.run('join', '--takeover', self.b.name, cwd=self.other)
        d.run('device', 'release', cwd=self.other)
        self.assertEqual(self.rows(), [])

    def test_builds_wait_as_well(self):
        for chat in (self.a, self.c, self.chat('claude-5').join()):
            self.claim(chat, '编译')
        self.assertIn('替你排上队了', self.queue(self.b, '编译'))

    def test_an_older_listener_serves_a_plain_claim(self):
        """What a sandbox asks for without --wait has to stay what older tools understand."""
        x = self.chat('acme-1').join()
        x.run('inbox')
        self.sandboxed()
        self.claim(x, PHONE)
        db = self.db()
        value = db.execute("SELECT value FROM meta WHERE key LIKE 'device-%'").fetchone()[0]
        db.close()
        self.assertEqual(len(json.loads(value)[1]), 4)      # words, why, minutes, allowed


for name in [n for n in dir(test_waiting.Waiting) if n.startswith('test_')]:
    setattr(Queue, name, None)      # only what it prepares, not its tests


if __name__ == '__main__':
    unittest.main()
