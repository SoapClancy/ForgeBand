import os
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch
from util import Case
import test_antigravity as ag
from forgeband.adapters import antigravity as adapter


class Retry(Case):
    def test_expired_marker(self):
        path = str(Path(self.tmp) / 'gemini-usage.json')
        old = path + '.asked'      # it was `.new`, which two could remove after each other
        Path(old).write_text('asked')
        os.utime(old, (time.time() - 700,) * 2)
        both, started = Barrier(2), Event()
        remove = os.remove
        def delayed(p):
            if p == old and both.wait(2):
                started.wait(2)
            remove(p)
        def ask(_):
            try:
                adapter.look_up(path)
            except OSError:
                pass
        with patch.object(adapter.subprocess, 'Popen', side_effect=lambda *a, **k: started.set()) as launch, \
                patch.object(adapter.os, 'remove', delayed), ThreadPoolExecutor(2) as pool:
            list(pool.map(ask, range(2)))
            self.assertEqual(launch.call_count, 1)


class Reader(ag.Antigravity):
    def test_readonly(self):
        d = Path(self.folder('local'))
        self.looked_up()
        self.record(ag.SAID, ag.DONE)
        d.chmod(0o500)
        try:
            self.assertIsNone(self.known('quota'))
            self.assertEqual(self.times(), 0)
        finally:
            d.chmod(0o700)

    def test_invalid_fraction(self):
        self.folder('local')
        self.record(ag.SAID, ag.DONE)
        for odd in (-1, False, True, 1.5):
            self.looked_up(dict(id='gemini-weekly', reset_time='2027-01-04T12:08:41Z',
                                remaining_fraction=odd))
            (Path(self.tmp)/'local/gemini-usage.json').write_bytes(
                (Path(self.tmp)/'said').read_bytes())
            self.assertFalse((self.known('quota') or {}).get('windows'), odd)


for method in dir(ag.Antigravity):
    if method.startswith('test_'):
        setattr(Reader, method, None)
