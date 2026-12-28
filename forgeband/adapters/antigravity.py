"""Google's Antigravity, the app and its command line, whatever model runs in it."""
import contextlib
import fcntl
import glob
import json
import os
import subprocess
import sys
import time

from .. import base
from .generic import ODD, mark, stamp

PROVIDER = ACCOUNT = 'gemini'
OTHERS = ('gemini · claude',)      # no chat can have a name with spaces
SKILLS = '~/.gemini/config/skills'
MOST = 8500        # measured: of 14.5 KB it showed 9.9, without the middle
ICON = '/Applications/Gemini.app/Contents/Resources/AppIcon.icns'
STEPS = ('USER_INPUT', 'PLANNER_RESPONSE', 'GENERIC', 'SYSTEM_MESSAGE')      # seen so far
ASK = 600      # look the quota up at most this often
WINDOWS = {'5h': 300, 'weekly': 10080}      # free accounts have only the second
POWERS = ('none', 'low', 'medium', 'high', 'xhigh', 'max')

NOTES = """你的沙盒看不到这个工具，也挡住 .git、上网和别的文件夹。运行 `band`、写 Git、上网时，给 run_command 加上
BypassSandbox，用户点同意就行；别的命令照常在沙盒里跑。
收信：这样在后台运行 `band watch`，NotificationTimeoutSeconds 写 86400（不收就写它肯收的最大值），
不要等它，也不要去查它，直接结束这一轮。有信它就结束，应用会接着跑这个聊天。
查网页用你自带的工具。自己写的代码自己管 Git：开自己的 worktree 和分支、添加、提交，只动自己的。
子任务不用运行 `band`，由你代表它们。额度由工具自己查，你不用登记。"""


def session(env):
    return env.get('ANTIGRAVITY_CONVERSATION_ID')


def child(env):
    """A sub-task has a number of its own, and names the chat it belongs to."""
    root = env.get('ANTIGRAVITY_ROOT_CONVERSATION_ID')
    return bool(root) and root != session(env)


def record(session):
    """The app and the command line each have a folder."""
    found = glob.glob(os.path.expanduser('~/.gemini/antigravity*/brain/%s/.system_generated/logs/'
                                         'transcript.jsonl' % glob.escape(session)))
    return max(found, key=os.path.getmtime) if found else None


def life(session):
    path = record(session)
    return os.path.getmtime(path) if path else None


def steps(session, size=400000):
    """Newest first."""
    with open(record(session), 'rb') as f:
        f.seek(0, 2)
        start = max(0, f.tell() - size)
        f.seek(start)
        lines = f.read().split(b'\n')
    for line in reversed(lines[1:] if start else lines):
        try:
            yield json.loads(line)
        except ValueError:
            continue


def turn(session):
    """An answer that calls no tool ends it. What a command in the background says begins one."""
    for d in steps(session):
        on = goes_on(d)
        return None if on is None else (on, stamp({'timestamp': d['created_at']}))
    return None


def goes_on(d):
    if d['status'] not in ('DONE', 'RUNNING') or d['type'] not in STEPS:      # no guess
        return None
    return d['type'] != 'PLANNER_RESPONSE' or bool(d.get('tool_calls')) or d['status'] == 'RUNNING'


def kind(name):
    """The model and its strength, which it writes as one name."""
    model, _, power = name.rpartition('-')
    return (model, power) if power in POWERS else (name, None)


def marks(session, since, until):
    """What a sub-task did is in a record of its own; the folder of who began it lists it."""
    out, chats = [], [session]
    for one in chats:      # grows on the way
        path = record(one)
        if path:
            below = os.path.join(os.path.dirname(os.path.dirname(path)), 'subagents', '*.json')
            chats += [n for n in (os.path.basename(x)[:-5] for x in sorted(glob.glob(below)))
                      if n not in chats]
            for d in reversed(list(steps(one, 10 ** 9))):
                with contextlib.suppress(*ODD):
                    out.append(mark(one, stamp({'timestamp': d['created_at']}), goes_on(d), kind(
                        d['model']) if d.get('model') else None, [d.get(k) or 0 for k in (
                            'input_tokens', 'output_tokens', 'cache_read_tokens')]))
    return out


def about(session, brief=False):
    for d in steps(session):
        if d.get('model'):
            name, power = kind(d['model'])
            return {'model': name, 'effort': power,
                    'context_tokens': sum(d.get(k, 0) for k in ('input_tokens',
                                                                'cache_read_tokens'))}
    return {}


def binary():
    return os.environ.get('BAND_AGY') or '/Applications/Gemini.app/Contents/Helpers/agy'


def look_up(path):
    """Its command line asks Google, which takes seconds: beside us, for whoever comes next."""
    with open(path + '.asked', 'a') as asked:
        fcntl.flock(asked, fcntl.LOCK_EX | fcntl.LOCK_NB)
        last = os.fstat(asked.fileno())
        if last.st_size and time.time() - last.st_mtime < ASK:      # also where that failed
            return
        asked.truncate(0)
        asked.write('asked')
        subprocess.Popen([sys.executable, '-I', '-c', 'import os, subprocess, sys\n'
                          'agy, new, path = sys.argv[1:]\n'
                          'subprocess.run([agy, "--log-file", "/dev/null", "usage", "--json"],'
                          ' stdout=open(new, "w"), timeout=60, check=True)\n'
                          'os.replace(new, path)', binary(), path + '.new', path],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def account(session):
    """Paid accounts can choose Claude models too, and those count apart from Gemini's."""
    return OTHERS[0] if about(session.split(':')[-1])['model'].startswith('claude') else None


def quota(session):
    """What it said last. It is asked again only after this chat has done something."""
    mine = {'gemini': 'gemini-', 'claude': '3p-'}[about(session)['model'].split('-')[0]]
    path = os.path.join(base.local(), 'gemini-usage.json')
    at = os.path.getmtime(path) if os.path.exists(path) else 0
    if life(session) > at:
        with contextlib.suppress(OSError):      # somebody else asks now, or a sandbox forbids it
            look_up(path)
    with open(path, encoding='utf-8') as f:
        groups = json.load(f)['command']['data']['groups']
    return {'at': at, 'windows': [{
        'minutes': WINDOWS[b['window']], 'used': round(100 - 100 * b['remaining_fraction'], 1),
        'resets': stamp({'timestamp': b['reset_time']}) if b.get('reset_time') else None}
        for g in groups for b in g['buckets']
        if b['id'] in [mine + w for w in WINDOWS] and type(b['remaining_fraction']) in (int, float)
        and 0 <= b['remaining_fraction'] <= 1]}
