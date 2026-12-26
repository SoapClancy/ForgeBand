#!/usr/bin/env python3
"""Run the tests side by side. Names given on the command line limit it to those."""
import concurrent.futures
import glob
import os
import re
import subprocess
import sys
import time

here = os.path.dirname(os.path.realpath(__file__))


def tests():
    for path in sorted(glob.glob(os.path.join(here, 'test_*.py'))):
        with open(path, encoding='utf-8') as f:
            text = f.read()
        for name, body in re.findall(r'^class (\w+)\(.*\):\n((?:(?:    .*)?\n)*)', text, re.M):
            for test in re.findall(r'^    def (test_\w+)', body, re.M):
                yield '%s.%s.%s' % (os.path.basename(path)[:-3], name, test)


def run(name):
    began = time.time()
    r = subprocess.run([sys.executable, '-m', 'unittest', name], cwd=here,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return name, r.returncode, r.stdout.decode(), time.time() - began


start = time.time()
names = [n for n in tests() if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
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
