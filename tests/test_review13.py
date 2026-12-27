"""What macOS is really asked to do when a write is committed. The setting alone proves nothing:
the SQLite that comes with macOS answers `fullfsync = ON` with F_BARRIERFSYNC, which keeps the order
of writes but does not wait for the disk (man 2 fcntl: "no assumption should be made on what has
been persisted or not when this call returns"). Only F_FULLFSYNC does."""
import os
import subprocess
import sys
import unittest

from util import Case

SPY = r'''
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static void say(const char *what) {
  const char *log = getenv("SPY_LOG");
  if (!log) return;
  int out = open(log, O_WRONLY | O_CREAT | O_APPEND, 0644);
  write(out, what, strlen(what));
  close(out);
}
static int my_fcntl(int fd, int cmd, ...) {
  va_list ap; va_start(ap, cmd); void *arg = va_arg(ap, void *); va_end(ap);
  if (cmd == F_FULLFSYNC) say("F_FULLFSYNC\n");
  if (cmd == F_BARRIERFSYNC) say("F_BARRIERFSYNC\n");
  return fcntl(fd, cmd, arg);
}
static int my_fsync(int fd) { say("fsync\n"); return fsync(fd); }
__attribute__((used, section("__DATA,__interpose"))) static struct { const void *a, *b; } t[] = {
  {(void *)my_fcntl, (void *)fcntl}, {(void *)my_fsync, (void *)fsync}};
'''

CHILD = '''
import os, sys
sys.path.insert(0, sys.argv[1])
from forgeband import base
db = base.open_box(sys.argv[2]) if sys.argv[3] == 'project' else base.machine()
db.execute('CREATE TABLE IF NOT EXISTS probe (x)')
os.putenv('SPY_LOG', sys.argv[4])
with base.tx(db):
    db.execute('INSERT INTO probe VALUES (1)')
os.unsetenv('SPY_LOG')
'''


class Flush(Case):
    def asked(self, which):
        """The calls of one commit, in order. python3 itself is only a launcher that drops
        DYLD_INSERT_LIBRARIES, so the real program is started."""
        lib = os.path.join(self.tmp, 'spy.dylib')
        python = os.path.join(sys.base_prefix, 'Resources/Python.app/Contents/MacOS/Python')
        try:
            made = subprocess.run(['clang', '-dynamiclib', '-o', lib, '-x', 'c', '-'],
                                  input=SPY.encode(), stderr=subprocess.PIPE)
        except OSError:
            self.skipTest('no clang')
        if made.returncode or not os.path.exists(python):
            self.skipTest('cannot look at system calls here')
        log = os.path.join(self.tmp, which + '.log')
        subprocess.run([python, '-c', CHILD, self.tool, self.project, which, log], check=True,
                       env=dict(self.env, DYLD_INSERT_LIBRARIES=lib))
        self.assertTrue(os.path.exists(log), 'the spy saw nothing: this test proves nothing')
        with open(log) as f:
            return f.read().split()

    def test_the_project(self):
        self.chat('claude-1').join()
        self.assertIn('F_FULLFSYNC', self.asked('project'))

    def test_what_all_projects_share(self):
        self.chat('claude-1').join()
        self.assertIn('F_FULLFSYNC', self.asked('machine'))


if __name__ == '__main__':
    unittest.main()
