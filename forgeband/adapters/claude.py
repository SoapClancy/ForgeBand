"""Claude Code and the Claude desktop app."""
import glob
import json
import os

PROVIDER = 'claude'
SKILLS = '~/.claude/skills'
SIZE = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')

NOTES = """收信：用 Bash 工具的 run_in_background 运行 `band watch`。有信它就结束，应用会接着跑这个聊天。
别的 Claude 聊天收不到信时：用 SendMessage 发一句「运行 {band} inbox」，收件人编号在 `band who`。"""


def session(env):
    return env.get('CLAUDE_CODE_SESSION_ID')


def address(env):
    return env.get('CLAUDE_CODE_HOST_SESSION_ID')


def client_pid(env):
    pid = env.get('CLAUDE_PID', '')
    return int(pid) if pid.isdigit() else None


def record(session):
    found = glob.glob(os.path.expanduser('~/.claude/projects/*/%s.jsonl' % glob.escape(session)))
    return max(found, key=os.path.getmtime) if found else None


def life(session):
    path = record(session)
    return os.path.getmtime(path) if path else None


def tail(session, size=400000):
    """Newest first."""
    path = record(session)
    if not path:
        return
    with open(path, 'rb') as f:
        f.seek(0, 2)
        start = max(0, f.tell() - size)
        f.seek(start)
        lines = f.read().split(b'\n')
    for line in reversed(lines[1:] if start else lines):
        try:
            yield json.loads(line)
        except ValueError:
            continue


def spoken(session):
    for d in tail(session):
        if d.get('type') == 'assistant' and not d.get('isSidechain'):
            yield d


counted = {}


def tokens(path):
    """All tokens of a chat so far. A long-running reader only reads what was added since."""
    place, total, last, size = counted.get(path, (0, 0, None, 0))
    with open(path, 'rb') as f:
        f.seek(place)
        for line in f:
            if not line.endswith(b'\n'):
                break
            place += len(line)
            if b'"usage"' not in line or b'"assistant"' not in line:
                continue
            message = json.loads(line).get('message') or {}
            use = message.get('usage') or {}
            now = sum(use.get(k) or 0 for k in SIZE + ('output_tokens',))
            total += now - (size if message.get('id') == last else 0)
            last, size = message.get('id'), now      # one answer spans several lines
    counted[path] = place, total, last, size
    return total


def about(session):
    for d in spoken(session):
        if d.get('isApiErrorMessage'):
            continue
        use = d['message'].get('usage') or {}
        return {'model': d['message'].get('model'), 'effort': d.get('effort'),
                'context_tokens': sum(use.get(k) or 0 for k in SIZE),
                'tokens': tokens(record(session))}
    return {}


def limited(session):
    for d in spoken(session):
        return d.get('error') == 'rate_limit'
    return False
