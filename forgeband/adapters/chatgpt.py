"""ChatGPT in the Codex app and command line."""
import contextlib
import functools
import glob
import json
import os
import sqlite3
import subprocess
import tempfile

from .generic import MONTH, ODD, after, mark, monthly, stamp

PROVIDER = ACCOUNT = 'chatgpt'
PUSH = True
ICON = '/Applications/ChatGPT.app/Contents/Resources/electron.icns'
HOME = os.path.expanduser('~/.codex')
BINARY = '/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex'

NOTES = """收信：不用开监听，处理完就结束这一轮，有信时会有人叫醒你。沙盒会挡住命令里的 .git、上网和
别的文件夹。查网页用你自带的网页搜索，沙盒不管它。自己写的代码自己管 Git：开自己的 worktree 和分支、添加、提交，都可以申请放行，
只动自己的。用户在这个聊天里同意了合并或推送，也照样申请、照样做。审查用 `git archive` 导出到 .forgeband/tmp/，不用申请。`band` 写不进这个项目、用户在这里直接
说过可以申请，才申请这一个文件夹的写入，批了就重试并读回。别的被挡住就写明没做。应用的定时任务要花额度，用户同意才用，醒来先删掉它。"""


def session(env):
    return env.get('CODEX_THREAD_ID')


def child(env):
    return env.get('CODEX_SESSION_ID') not in (None, '', env.get('CODEX_THREAD_ID'))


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


def lying(session):
    """Since when a call lies in the app's queue. For a chat that it put away it takes none out."""
    path = max(glob.glob(os.path.join(HOME, 'queue_*.sqlite')), key=os.path.getmtime)
    with contextlib.closing(sqlite3.connect('file:%s?mode=ro' % path, uri=True, timeout=1)) as db:
        at = db.execute('SELECT min(created_at_ms) FROM queued_items WHERE thread_id = ?',
                        (session,)).fetchone()[0]
    return at / 1000 if at else None


def records(pattern):
    times = []
    for path in glob.glob(os.path.join(HOME, 'sessions', '*', '*', '*', pattern)):
        with contextlib.suppress(OSError):
            times.append((os.path.getmtime(path), path))
    return sorted(times, reverse=True)


def life(session):
    return next((at for at, _ in records('rollout-*%s.jsonl*' % glob.escape(session))), None)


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


def turns(path):
    """(runs, when, died at the limit), newest first, for the beginning and end of its turns."""
    for d in tail(path, b'"turn_context"', b'"task_complete"', b'"turn_aborted"'):
        begins = d['type'] == 'turn_context'
        if begins or d['payload'].get('type') in ('task_complete', 'turn_aborted'):
            yield begins, stamp(d), 'usage_limit_exceeded' in str(d['payload'].get('error'))


def last(session):
    return next((t for _, path in records('rollout-*%s.jsonl' % glob.escape(session))[:1]
                 for t in turns(path)), ())


def turn(session):
    return last(session)[:2] or None


def cut(session):
    """Did its last turn die, and none has begun since?"""
    return last(session)[2:] == (True,)


@functools.lru_cache(maxsize=None)
def whose(path):
    """A sub-task has a record of its own, which names the chat it belongs to."""
    with open(path, encoding='utf-8') as f:
        about = json.loads(f.readline())['payload']
    return about.get('session_id') or about['id']


def marks(session, since, until):
    out = []
    for _, path in [r for r in records('rollout-*.jsonl') if r[0] >= since]:
        if whose(path) != session:
            continue
        kind, on, had = None, False, None
        for at, d in after(path, since, until, 'turn_context'):
            with contextlib.suppress(*ODD):
                what, tokens = d['payload'].get('type'), (0, 0, 0)
                if d['type'] == 'turn_context':
                    kind, on = (d['payload'].get('model'), d['payload'].get('effort')), True
                elif what in ('task_started', 'task_complete', 'turn_aborted'):
                    on = what == 'task_started'
                elif what == 'token_count' and d['payload'].get('info'):
                    info = d['payload']['info']
                    use, sums = info['last_token_usage'], info['total_token_usage']['total_tokens']
                    if not sums or sums != had:      # said twice when only the limits changed
                        again = use.get('cached_input_tokens') or 0
                        tokens = use['input_tokens'] - again, use['output_tokens'], again
                    had = sums
                out.append(mark(path, at, on, kind, tokens))
    return out


def quota(session):
    return newest(tuple(records('rollout-*.jsonl')))


@functools.lru_cache(maxsize=1)      # until one of the files changes
def newest(found):
    """The newest reading over all chats: they share one account, and one chat may be stale."""
    best, deaths = None, set()
    for changed, path in found:
        if best and changed < best['at']:
            break
        deaths.update(at for _, at, died in turns(path) if died)
        for d in tail(path, b'"token_count"'):
            limits = d['payload'].get('rate_limits') or {}
            if limits.get('limit_id') == 'codex' and limits.get('primary'):
                windows = [dict(minutes=w['window_minutes'], used=w['used_percent'], resets=w[
                    'resets_at']) for w in (limits['primary'], limits.get('secondary')) if w]
            elif limits.get('individual_limit') and not limits.get('primary'):
                windows = [monthly(**limits['individual_limit'])]      # the account of a company
            else:
                continue
            at = stamp(d)
            if best and at < best['at']:
                break
            old = best['windows'] if best and at == best['at'] else []
            best = {'at': at, 'windows': list({w['minutes']: w for w in sorted(      # of two at
                windows + old, key=lambda w: (w['minutes'], w['used']))}.values())}  # once: more
    blamed = False
    for at in sorted(at for at in deaths if best and at >= best['at']):
        # Nothing says which window: first the short one, maybe unseen; if it dies again, the next.
        left = sorted((w for w in best['windows'] if w['resets'] > at), key=lambda w: w['resets'])
        if not left or 300 < left[0]['minutes'] < MONTH and not blamed:
            left.insert(0, {'minutes': 300, 'resets': at + 18000})
        best, blamed = {'at': at, 'windows': [dict(left[0], used=100)] + left[1:]}, True
    return best


def about(session, brief=False):
    out = {}
    for _, path in records('rollout-*%s.jsonl' % glob.escape(session))[:1]:
        for d in tail(path, b'"turn_context"'):
            out.update(model=d['payload'].get('model'), effort=d['payload'].get('effort'))
            break
        for d in tail(path, b'"token_count"'):
            info = d['payload'].get('info') or {}
            if info.get('model_context_window'):
                used = info['last_token_usage']['total_tokens']
                out['context'] = round(100.0 * used / info['model_context_window'])
                out['tokens'] = info['total_token_usage']['total_tokens']
                break
    return out
