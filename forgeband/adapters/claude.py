"""Claude Code and the Claude desktop app."""
import contextlib
import glob
import json
import os

from .generic import ODD, after, mark, stamp

PROVIDER = 'claude'
ACCOUNT = 'claude'
SKILLS = '~/.claude/skills'
ICON = '/Applications/Claude.app/Contents/Resources/electron.icns'
MANUAL_QUOTA = True
SIZE = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')

NOTES = """收信：用 Bash 工具的 run_in_background 运行 `band watch`。有信它就结束，应用会接着跑这个聊天。
额度：别处读不到，网页上的数全靠你们登记。认领任务前、交付后、状态行提醒时，用 get_usage 工具读一次再登记：`band usage 5h:已用:恢复时间 7d:已用:恢复时间`。
你用的模型在每周里另有一条的，再加一条 `模型7d:已用:恢复时间`。
5 小时和每周都没有的（多半是公司账号）：extraUsage 里有 spent 就登记 `band usage 月:spent/monthlyLimit`，
没有上限写 `月:spent/-`，单位是 credits 的在最后加「点」。连它也没有就不登记。
别的 Claude 聊天收不到信时：用 SendMessage 发一句「运行 {band} inbox」，收件人编号在 `band who`。
派子任务时写明：只许看 `band state`，不要运行别的 band 命令。工具分不清子任务和你。"""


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


def goes_on(d):
    """Does the turn go on after this record? An answer without another tool call ends it, unless
    something was said to it after that. None: it has nothing to do with that."""
    said = (d.get('message') or {}).get('content')
    if d.get('isMeta') or d.get('isCompactSummary') or isinstance(said, str) and said.startswith(
            ('<command-', '<local-command-')):
        return None      # what the user did to the chat itself begins no turn
    if d.get('type') == 'assistant':
        return d['message'].get('stop_reason') in ('tool_use', None)
    if d.get('type') == 'user':
        stop = ('[Request interrupted by user]', '[Request interrupted by user for tool use]')
        texts = [said] if isinstance(said, str) else [
            x.get('text') for x in said or [] if isinstance(x, dict) and x.get('type') == 'text']
        return not any(isinstance(t, str) and t.startswith(stop) for t in texts)
    return None


def turn(session):
    for d in tail(session):
        on = None if d.get('isSidechain') else goes_on(d)
        if on is not None:
            return on, stamp(d)
    return None


def marks(session, since, until):
    path, out = record(session), []
    below = glob.glob(glob.escape(path[:-6]) + '/subagents/**/agent-*.jsonl', recursive=True)
    for part in [path] + [p for p in below if os.path.getmtime(p) >= since]:
        last, had = None, (0, 0, 0)
        for at, d in after(part, since, until, 'assistant', 'user'):
            with contextlib.suppress(*ODD):
                kind, tokens = None, (0, 0, 0)
                if d['type'] == 'assistant' and not d.get('isApiErrorMessage'):
                    message, use = d['message'], d['message'].get('usage') or {}
                    sums = [use.get(k) or 0 for k in SIZE + ('output_tokens',)]
                    all_ = sums[0] + sums[2], sums[3], sums[1]
                    if not last or message.get('id') != last:      # one spans several lines
                        had = 0, 0, 0
                    kind, tokens = (message.get('model'), d.get('effort')), [
                        a - b for a, b in zip(all_, had)]
                    last, had = message.get('id'), all_
                out.append(mark(part, at, goes_on(d), kind, tokens))
    return out


def spoken(session):
    for d in tail(session):
        if d.get('type') == 'assistant' and not d.get('isSidechain'):
            yield d


counted, STEP = {}, 2 ** 24


def tokens(path):
    """All tokens of a chat so far. A long-running reader only reads what was added since, and of a
    long record one STEP at a time: until it is through, nobody knows."""
    place, total, last, size = counted.get(path, (0, 0, None, 0))
    most = place + STEP
    with open(path, 'rb') as f:
        f.seek(place)
        for line in f:
            if not line.endswith(b'\n') or place > most:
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
    return total if place <= most else None


def about(session, brief=False):
    for d in spoken(session):
        if d.get('isApiErrorMessage'):
            continue
        use = d['message'].get('usage') or {}
        return {'model': d['message'].get('model'), 'effort': d.get('effort'),
                'context_tokens': sum(use.get(k) or 0 for k in SIZE),
                'tokens': None if brief else tokens(record(session))}
    return {}


def cut(session):
    return any(d.get('error') == 'rate_limit' for d in list(spoken(session))[:1])


def quota(session):
    """The app writes down when a turn died at a limit, and when that limit ends."""
    works = None
    for d in spoken(session):
        at = stamp(d)
        limit = d.get('quotaLimits') or {}
        if d.get('error') != 'rate_limit' or not limit.get('resetsAt'):
            works = works if d.get('isApiErrorMessage') else at      # the first answer after it
            continue
        kind = limit.get('rateLimitType')
        return {'at': works or at, 'windows': [
            {'minutes': 300 if kind == 'five_hour' else 10080, 'used': None if works else 100,
             'own': str(kind).startswith('seven_day_'), 'resets': limit['resetsAt']}]}
    return None
