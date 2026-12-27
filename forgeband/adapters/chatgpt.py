"""ChatGPT in the Codex app and command line."""
import calendar
import contextlib
import functools
import glob
import json
import os
import subprocess
import tempfile
import time

PROVIDER = 'chatgpt'
ACCOUNT = 'chatgpt'
PUSH = True
HOME = os.path.expanduser('~/.codex')
BINARY = '/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex'

NOTES = """收信：不用开监听。处理完就结束这一轮，有信时会有人叫醒你。
沙盒会挡住 .git、上网和别的文件夹：审查用 `git archive` 导出到 .forgeband/tmp/，不要建 worktree；
被挡住就写明没做，默认不申请放行。只有 `band` 写不进这个项目、用户又在这个聊天里直接说过可以申请，才申请这一个文件夹的写入，批了就重试并读回。
应用自带的定时任务每次都要花额度，用户同意了才用，醒来先删掉它。"""


def session(env):
    return env.get('CODEX_THREAD_ID')


def child(env):
    top = env.get('CODEX_SESSION_ID')
    return bool(top) and top != env.get('CODEX_THREAD_ID')


def binary():
    return os.environ.get('BAND_CODEX') or BINARY


def can_wake():
    try:
        with tempfile.TemporaryFile(dir=HOME):
            return os.path.exists(binary())
    except OSError:
        return False


def wake_command(session, text):
    return [binary(), 'queue', '--thread', session, '--message', text]


def wake(session, text):
    try:
        r = subprocess.run(wake_command(session, text), stdin=subprocess.DEVNULL, timeout=30,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[:200]
    return r.returncode == 0, r.stdout.decode('utf-8', 'replace').strip()[-200:]


def records(pattern):
    times = []
    for path in glob.glob(os.path.join(HOME, 'sessions', '*', '*', '*', pattern)):
        with contextlib.suppress(OSError):
            times.append((os.path.getmtime(path), path))
    return sorted(times, reverse=True)


def life(session):
    found = records('rollout-*%s.jsonl*' % glob.escape(session))
    return found[0][0] if found else None


def tail(path, *keys):
    """Records containing one of the keys, newest first."""
    with open(path, 'rb') as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 3000000))
        lines = f.read().split(b'\n')
    for line in reversed(lines):
        if any(key in line for key in keys):
            with contextlib.suppress(ValueError):
                yield json.loads(line)


def stamp(d):      # with the fraction: a turn may die within a second of its last numbers
    whole, _, part = d['timestamp'].rstrip('Z').partition('.')
    return calendar.timegm(time.strptime(whole, '%Y-%m-%dT%H:%M:%S')) + float('0.' + part)


def turns(path):
    """(when, died at the limit), newest first, for the beginning and the end of its turns."""
    for d in tail(path, b'"turn_context"', b'"task_complete"'):
        if d['type'] == 'turn_context' or d['payload'].get('type') == 'task_complete':
            yield stamp(d), (d['payload'].get('error') or {}).get(
                'codex_error_info') == 'usage_limit_exceeded'


def turn(session):
    found = records('rollout-*%s.jsonl' % glob.escape(session))
    for d in tail(found[0][1], b'"task_started"', b'"task_complete"') if found else ():
        if d['type'] == 'event_msg' and d['payload']['type'] in ('task_started', 'task_complete'):
            return d['payload']['type'] == 'task_started', stamp(d)
    return None


def cut(session):
    """Did its last turn die, and none has begun since?"""
    found = records('rollout-*%s.jsonl' % glob.escape(session))
    return bool(found) and next(turns(found[0][1]), (0, False))[1]


def quota(session):
    return newest(tuple(records('rollout-*.jsonl')))


@functools.lru_cache(maxsize=1)      # until one of the files changes
def newest(found):
    """The newest reading over all chats: they share one account, and one chat may be stale."""
    best, deaths = None, set()
    for changed, path in found:
        if best and changed < best['at']:
            break
        deaths.update(at for at, died in turns(path) if died)
        for d in tail(path, b'"token_count"'):
            limits = d['payload'].get('rate_limits') or {}
            if limits.get('limit_id') != 'codex' or not limits.get('primary'):
                continue
            at, windows = stamp(d), [{'minutes': w['window_minutes'], 'used': w['used_percent'],
                                      'resets': w['resets_at']} for w in (
                                          limits.get('primary'), limits.get('secondary')) if w]
            if best and at < best['at']:
                break
            old = best['windows'] if best and at == best['at'] else []
            best = {'at': at, 'windows': list({w['minutes']: w for w in sorted(      # of two at
                windows + old, key=lambda w: (w['minutes'], w['used']))}.values())}  # once: more
    blamed = False
    for at in sorted(at for at in deaths if best and at >= best['at']):
        # Nothing says which window: first the short one, maybe unseen; if it dies again, the next.
        left = sorted((w for w in best['windows'] if w['resets'] > at), key=lambda w: w['resets'])
        if not left or left[0]['minutes'] > 300 and not blamed:
            left.insert(0, {'minutes': 300, 'resets': at + 18000})
        best, blamed = {'at': at, 'windows': [dict(left[0], used=100)] + left[1:]}, True
    return best


def about(session, brief=False):
    found = records('rollout-*%s.jsonl' % glob.escape(session))
    out = {}
    if found:
        for d in tail(found[0][1], b'"turn_context"'):
            out.update(model=d['payload'].get('model'), effort=d['payload'].get('effort'))
            break
        for d in tail(found[0][1], b'"token_count"'):
            info = d['payload'].get('info') or {}
            if info.get('model_context_window'):
                used = info['last_token_usage']['total_tokens']
                out['context'] = round(100.0 * used / info['model_context_window'])
                out['tokens'] = info['total_token_usage']['total_tokens']
                break
    return out
