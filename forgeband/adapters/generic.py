"""The default answers, and the list of questions an adapter may answer.

To support another AI, add one file next to this one and define only what is known about it.
Everything left out falls back to the honest "don't know" below. The core never changes.
"""
import calendar
import contextlib
import json
import os
import time

PROVIDER = None    # name prefix, e.g. 'acme'. None: the agent says who it is with `join --new`
ACCOUNT = None     # chats that share one quota share this name. None: every chat has its own
OTHERS = ()        # further quotas, for some of its models: `account` says which chat uses one
PUSH = False       # True: an idle chat can be woken from outside with wake()
SKILLS = '~/.agents/skills'
MOST = None        # bytes a command may print before the app leaves out the middle. None: enough
MANUAL_QUOTA = False       # True: only the chat itself can look its quota up, and has to tell
ICON = None        # a picture in its installed app, shown beside the name. None: a letter

MONTH = 44640      # minutes
ODD = LookupError, TypeError, ValueError, AttributeError      # a record of another shape
NOTES = """在后台运行 `band watch`（用你的后台命令工具，不要占住当前这一轮）。
它结束时如果你的应用会自动接着跑这个聊天，就能自动收信；不会的话，用户要点一下你。"""


def stamp(d):
    """The time in a record, with the fraction: a turn may die within a second of its start."""
    whole, _, part = d['timestamp'].rstrip('Z').partition('.')
    return calendar.timegm(time.strptime(whole, '%Y-%m-%dT%H:%M:%S')) + float('0.' + part)


def after(path, since, until, sure, *only):
    """(time, record) from a little before that time to a little after it. Records of the type
    `sure` are in order: a long file, and some have gigabytes, is halved by them until the place
    is near. Then come those and `only` these types, or all of them; not what is no record."""
    def found(types):
        for line in f:
            if line.endswith(b'\n') and (not types or any(b'"%s"' % t.encode() in line
                                                          for t in types)):
                with contextlib.suppress(*ODD):
                    d = json.loads(line)
                    if not types or d.get('type') in types:
                        yield stamp(d), d
    with open(path, 'rb') as f:
        low, high = 0, os.path.getsize(path)
        while high - low > 2 ** 20:
            middle = (low + high) // 2
            f.seek(middle)
            f.readline()
            late = next(found([sure]), (until,))[0] >= since
            low, high = (low, middle) if late else (middle, high)
        f.seek(low)
        if low:
            f.readline()
        for at, d in found(only and (sure,) + only):
            yield at, d
            if at > until and d.get('type') == sure:
                return


def mark(thread, at, on, kind=None, tokens=(0, 0, 0)):
    """A step for `marks`. One with something else than names and numbers in it is refused: the
    adapter leaves out that one, and not the whole chat."""
    if kind and not (isinstance(kind[0], str) and isinstance(kind[1], (str, type(None)))) or any(
            type(n) is not int for n in tokens):
        raise ValueError(kind, tokens)
    return {'thread': thread, 'at': at, 'on': on, 'kind': kind, 'tokens': tokens}


def session(env):
    """This chat's own stable id from its environment, or None."""
    return None


def child(env):
    """True inside a sub-task, which the main chat speaks for."""
    return False


def address(env):
    """What another chat needs to message this one with its app's own tool, or None."""
    return None


def client_pid(env):
    """Process that lives exactly as long as this chat does, or None."""
    return None


def can_wake():
    """May this process wake others? A sandbox usually forbids it."""
    return False


def wake(session, text):
    """Wake an idle chat. Returns (stored, detail)."""
    return False, ''


def wake_command(session, text):
    """The same as a command line the agent can ask permission for, or None."""
    return None


def life(session):
    """Time of the last sign of work in the chat's own record, or None."""
    return None


def turn(session):
    """(does a turn run, since when) as the app itself wrote it down, or None."""
    return None


def account(session):
    """One of OTHERS while this chat uses such a model. None: the usual one."""
    return None


def monthly(used, limit, resets_at, unit=None, **_):
    """The window of an account that has none, only so much money a month, or not even that."""
    spent, most = float(used), None if limit == 'unlimited' else float(limit)
    return {'minutes': MONTH, 'resets': resets_at, 'money': (spent, most, unit or 'credit'),
            'used': 0 if most is None else round(100 * spent / most, 2) if most else 100}


def quota(session):
    """{'at': time, 'windows': [{'minutes', 'used', 'resets'}]} or None. `used` is a percentage;
    None means only that the window is open again. 'own': a limit of this chat's model alone."""
    return None


def lying(session):
    """Since when a call lies with its app that did not hand it on, or None."""
    return None


def cut(session):
    """Did its last turn die at a limit? Only if its own record says so."""
    return False


def about(session, brief=False):
    """Any of model, effort, context (percent), tokens. Leave out what is unknown. Brief: only
    the model and its strength, and quickly."""
    return {}


def marks(session, since, until):
    """Every step of a chat and its sub-tasks in that time, or more, as dicts: `thread` tells them
    apart, `at` when it ended, `on` whether the turn goes on after it (None: only if an answer
    follows), `kind` (model, strength) or None, `tokens` (new, written, read again).
    None: unknown."""
    return None
