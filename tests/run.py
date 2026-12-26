#!/usr/bin/env python3
"""Run every test class at the same time. Names given on the command line limit it to those."""
import concurrent.futures
import glob
import os
import re
import subprocess
import sys
import time

here = os.path.dirname(os.path.realpath(__file__))


def classes():
    for path in sorted(glob.glob(os.path.join(here, 'test_*.py'))):
        with open(path, encoding='utf-8') as f:
            text = f.read()
        for name, body in re.findall(r'^class (\w+)\(.*\):\n((?:(?:    .*)?\n)*)', text, re.M):
            if '    def test_' in body:
                yield '%s.%s' % (os.path.basename(path)[:-3], name)


def run(name):
    r = subprocess.run([sys.executable, '-m', 'unittest', name], cwd=here,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return name, r.returncode, r.stdout.decode()


start = time.time()
names = [n for n in classes() if not sys.argv[1:] or any(a in n for a in sys.argv[1:])]
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    done = list(pool.map(run, names))
count = 0
for name, code, out in done:
    count += int((re.search(r'Ran (\d+) test', out) or [0, 0])[1])
    if code:
        print('%s\n%s' % (name, out))
bad = [n for n, code, _ in done if code]
print('%d 项，%s，%.0f 秒' % (count, '没过：' + '、'.join(bad) if bad else '全部通过',
                         time.time() - start))
sys.exit(bool(bad))
