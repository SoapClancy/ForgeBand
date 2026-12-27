#!/usr/bin/env python3
"""Run the tests side by side. Names given on the command line limit it to those."""
import ast
import concurrent.futures
import fcntl
import glob
import os
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.realpath(__file__))


def tests():
    for path in sorted(glob.glob(os.path.join(here, 'test_*.py'))):
        with open(path, encoding='utf-8') as f:
            classes = [c for c in ast.parse(f.read()).body if isinstance(c, ast.ClassDef)]
        for c in classes:
            for name in (getattr(part, 'name', '') for part in c.body):
                if name.startswith('test_'):
                    yield '%s.%s.%s' % (os.path.basename(path)[:-3], c.name, name)


def run(name):
    began = time.time()
    r = subprocess.run([sys.executable, '-m', 'unittest', name], cwd=here,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return name, r.returncode, r.stdout.decode(), time.time() - began


names = [n for n in tests() if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
assert len(names) == len(set(names)), '有两个同名的测试，前一个不会跑'
if len(names) > 20:      # several chats test at the same time, and then everything times out
    turn = open(os.path.join(tempfile.gettempdir(), 'forgeband-tests.lock'), 'a')
    try:
        fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('别的聊天正在跑整套测试，排队等它', flush=True)
        fcntl.flock(turn, fcntl.LOCK_EX)
start = time.time()
with concurrent.futures.ThreadPoolExecutor(max(4, (os.cpu_count() or 4) - 4)) as pool:
    done = list(pool.map(run, names))
bad = [d for d in done if d[1] or 'Ran 1 test' not in d[2]]
for name, _, out, _ in bad:
    print('%s\n%s' % (name, out))
slow = max(done, key=lambda d: d[3], default=None)
skipped = sum('skipped=1' in d[2] for d in done)
print('%d 项，%s，%.0f 秒%s' % (
    len(done), ('没过：' + '、'.join(d[0] for d in bad) if bad else '全部通过') + (
        '（其中 %d 项这里跑不了，跳过）' % skipped if skipped else ''), time.time() - start,
    '（最慢 %s %.0f 秒）' % (slow[0], slow[3]) if slow else ''))
sys.exit(bool(bad) or not done)
