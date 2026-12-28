import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
from unittest.mock import patch
from util import Case
from forgeband import base


class SharedEdges(Case):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        base.machine().close()
        self.folder, self.what = base.shelf()

    def copies(self):
        return base.backups(self.folder, self.what)

    def test_after_clock_rollback(self):
        base.backup_shared()
        t = time.time() + 30 * 3600
        os.utime(os.path.join(self.folder, self.copies()[0]), (t, t))
        time.sleep(.02)
        base.backup_shared()
        self.assertEqual(len(self.copies()), 2)
        time.sleep(.02)
        base.backup_shared()
        self.assertEqual(len(self.copies()), 2)

    def test_only_backup_folder_readonly(self):
        os.mkdir(self.folder, 0o500)
        self.addCleanup(os.chmod, self.folder, 0o700)
        self.assertIsNone(base.backup_shared())

    def test_two_closures(self):
        start = Barrier(2)
        original = base.backups
        def read(*args):
            files = original(*args)
            if not files:
                try:
                    if start.wait(1):
                        time.sleep(.04)
                except BrokenBarrierError:
                    pass
            return files
        def close(i):
            return base.backup_shared()
        with patch.object(base, 'backups', read), ThreadPoolExecutor(2) as pool:
            list(pool.map(close, range(2)))
        self.assertEqual(len(self.copies()), 1)
