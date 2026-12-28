"""The default answers, and the list of questions an adapter may answer.

To support another AI, add one file next to this one and define only what is known about it.
Everything left out falls back to the honest "don't know" below. The core never changes.
"""
import calendar
import time

PROVIDER = None    # name prefix, e.g. 'acme'. None: the agent says who it is with `join --new`
ACCOUNT = None     # chats that share one quota share this name. None: every chat has its own
OTHERS = ()        # further quotas, for some of its models: `account` says which chat uses one
PUSH = False       # True: an idle chat can be woken from outside with wake()
SKILLS = '~/.agents/skills'
MOST = None        # bytes a command may print before the app leaves out the middle. None: enough
MANUAL_QUOTA = False       # True: only the chat itself can look its quota up, and has to tell
ICON = None        # a picture in its installed app, shown beside the name. None: a letter

NOTES = """在后台运行 `band watch`（用你的后台命令工具，不要占住当前这一轮）。
它结束时如果你的应用会自动接着跑这个聊天，就能自动收信；不会的话，用户要点一下你。"""


def stamp(d):
    """The time in a record, with the fraction: a turn may die within a second of its start."""
    whole, _, part = d['timestamp'].rstrip('Z').partition('.')
    return calendar.timegm(time.strptime(whole, '%Y-%m-%dT%H:%M:%S')) + float('0.' + part)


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


def quota(session):
    """{'at': time, 'windows': [{'minutes', 'used', 'resets'}]} or None. `used` is a percentage;
    None means only that the window is open again. 'own': a limit of this chat's model alone."""
    return None


def cut(session):
    """Did its last turn die at a limit? Only if its own record says so."""
    return False


def about(session, brief=False):
    """Any of model, effort, context (percent), tokens. Leave out what is unknown. Brief: only
    the model and its strength, and quickly."""
    return {}
