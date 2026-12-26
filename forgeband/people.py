"""Who is who: adapters, names, joining, taking over, signs of life."""
import glob
import hashlib
import importlib
import os
import random
import re

from . import base
from .adapters import generic
from .base import Stop, now, one, rows, tx

IDLE = 600       # nothing moved for this long: the turn has probably died
GONE = 3600      # nothing for this long: work around this agent
LISTEN = 60      # a listener that has not reported for this long is not there


# ---- adapters: one file per vendor, found by looking in the folder

class Adapter:
    def __init__(self, name):
        self.name = name
        self.mod = importlib.import_module('forgeband.adapters.' + name)

    def __getattr__(self, key):
        return getattr(self.mod, key, getattr(generic, key))

    def ask(self, key, *args):
        """A vendor's files are not ours: any surprise in them means 'unknown', not a crash."""
        try:
            return getattr(self, key)(*args)
        except Exception:
            return getattr(generic, key)(*args)


def adapters():
    if not adapters.found:
        here = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'adapters', '*.py')
        names = sorted(os.path.basename(p)[:-3] for p in glob.glob(here))
        adapters.found = {n: Adapter(n) for n in names if not n.startswith('_')}
    return adapters.found


adapters.found = {}


def adapter(agent):
    return adapters().get(agent['adapter']) or adapters()['generic']


def hands():
    """Which vendors' chats this process may wake. A sandbox usually leaves none."""
    return [a.name for a in adapters().values() if a.PUSH and a.ask('can_wake')]


# ---- names

def words():
    return base.read(os.path.join(os.path.dirname(os.path.realpath(__file__)), 'words.txt')).split()


def name_for(provider, seed, attempt):
    w = words()
    n = int(hashlib.sha256(('%s/%d' % (seed, attempt)).encode()).hexdigest(), 16)
    first, second = w[n % len(w)], w[n // len(w) % len(w)]
    return None if first == second else '%s-%s-%s' % (provider, first, second)


def add_agent(db, provider, kind, session, seed, secret, address, cwd):
    for attempt in range(1000):
        name = name_for(provider, seed, attempt)
        if name and not one(db, 'SELECT 1 FROM agents WHERE name = ?', name):
            break
    else:
        raise Stop('名字用完了')
    cur = db.execute(
        'INSERT INTO agents (name, provider, adapter, session, secret, address, cwd, joined, seen)'
        ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (name, provider, kind, session, secret, address, cwd, now(), now()))
    return cur.lastrowid


# ---- who is running this command

def detect(env):
    found = [(a, a.ask('session', env)) for a in adapters().values()]
    found = [(a, s) for a, s in found if s]
    if len(found) > 1:
        raise Stop('环境里同时有几家的会话编号（%s），认不准你是谁。运行 band join --new 你是哪家'
                   % '、'.join(a.PROVIDER for a, _ in found))
    if found and found[0][0].ask('child', env):
        raise Stop('你是子任务，由主聊天代表：可以看 band state，不要登记，也不要改东西。')
    return found[0] if found else (None, None)


def me(db, as_name=None, env=os.environ):
    """The agent behind this command, or None if it has not joined."""
    if as_name:
        m = re.match(r'(.+)-(\d{4})$', as_name)
        row = m and one(db, 'SELECT * FROM agents WHERE name = ? AND secret = ?', *m.groups())
        if not row:
            raise Stop('--as 要写加入时发给你的完整名字，包括末尾 4 位数字。')
        return row
    kind, session = detect(env)
    if not kind:
        return None
    return one(db, 'SELECT * FROM agents WHERE session = ?', '%s:%s' % (kind.name, session))


def must(db, as_name=None, env=os.environ, writing=True):
    row = me(db, as_name, env)
    if row is None:
        raise Stop('你还没加入。运行 band join；工具认不出你就运行 band join --new 你是哪家')
    if row['successor'] and writing:
        raise Stop('你（%s）已经由 %s 接替，这里不再收你的改动。没交接完的话告诉它，然后停下。'
                   % (row['name'], name_of(db, row['successor'])))
    db.execute('UPDATE agents SET seen = ? WHERE id = ?', (now(), row['id']))
    return row


def name_of(db, agent_id):
    row = agent_id and one(db, 'SELECT name FROM agents WHERE id = ?', agent_id)
    return row[0] if row else '用户'


def team(db):
    return rows(db, 'SELECT * FROM agents WHERE successor IS NULL AND left_at IS NULL ORDER BY id')


def find(db, text, left=False):
    """An agent by full name, or by any part that fits only one member of the team."""
    all_of_them = team(db)
    if left:
        all_of_them += rows(db, 'SELECT * FROM agents WHERE successor IS NULL'
                                ' AND left_at IS NOT NULL')
    exact = [a for a in all_of_them if a['name'] == text]
    near = exact or [a for a in all_of_them if text in a['name'].split('-')
                     or a['name'].startswith(text + '-') or a['name'].endswith('-' + text)]
    if len(near) == 1:
        return near[0]
    old = one(db, 'SELECT * FROM agents WHERE name = ?', text)
    if old and old['successor']:
        raise Stop('%s 已经由 %s 接替' % (text, name_of(db, old['successor'])))
    names = '、'.join(a['name'] for a in near or team(db))
    raise Stop(('「%s」不止一个：%s' if near else '没有叫「%s」的。现在有：%s') % (text, names))


def stands_for(db, me_id, other):
    """True if `other` is me, or a chat I took over from."""
    while other and other != me_id:
        row = one(db, 'SELECT successor FROM agents WHERE id = ?', other)
        other = row[0] if row else None
    return other == me_id


# ---- joining

def join(db, env=os.environ, new=None, as_name=None, cwd=None):
    """Returns (agent id, the --as name if one was handed out, first time here)."""
    if as_name:
        return must(db, as_name)['id'], as_name, False
    kind, session = (None, None) if new else detect(env)
    if new:
        if not re.match(r'[a-z][a-z0-9]{1,15}$', new):
            raise Stop('--new 后面写你是哪家的模型，小写英文，例如 --new acme')
        seen_kind, seen_session = detect(env) if not _ambiguous(env) else (None, None)
        if seen_kind and seen_kind.PROVIDER == new:
            raise Stop('工具已经认出这个聊天就是 %s，不用 --new，直接运行 band join' % new)
        secret = '%04d' % random.SystemRandom().randrange(10000)
        seed = '%s%s' % (now(), random.SystemRandom().random())
        with tx(db):
            i = add_agent(db, new, 'generic', None, seed, secret, None, cwd)
            base.note(db, i, '加入')
        return i, '%s-%s' % (name_of(db, i), secret), True
    if not kind:
        raise Stop('认不出你是哪个 AI。运行 band join --new 你是哪家（小写英文）')
    key = '%s:%s' % (kind.name, session)
    with tx(db):
        row = one(db, 'SELECT * FROM agents WHERE session = ?', key)
        if row and row['successor']:
            raise Stop('你（%s）已经由 %s 接替。要重新开始，请用户新开一个聊天。'
                       % (row['name'], name_of(db, row['successor'])))
        if row:
            db.execute('UPDATE agents SET seen = ?, left_at = NULL, cwd = ?, address = ?'
                       ' WHERE id = ?', (now(), cwd, kind.ask('address', env), row['id']))
            return row['id'], None, False
        i = add_agent(db, kind.PROVIDER, kind.name, key, session, None,
                      kind.ask('address', env), cwd)
        base.note(db, i, '加入')
    return i, None, True


def _ambiguous(env):
    return sum(1 for a in adapters().values() if a.ask('session', env)) > 1


def take_over(db, mine, text):
    old = find(db, text, left=True)
    if old['id'] == mine['id']:
        raise Stop('不能接替自己')
    quiet = idle(db, old)
    if quiet < IDLE:
        raise Stop('%s %s前还在动，先不接。请它运行 band leave 交班，或等它停下 10 分钟。'
                   % (old['name'], base.ago(quiet)))
    still_working(db, rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'",
                           old['id']))
    with tx(db):
        fresh = one(db, 'SELECT * FROM agents WHERE id = ?', old['id'])
        if fresh['seen'] != old['seen'] or fresh['successor']:
            raise Stop('%s 刚刚又动了，先不接。' % old['name'])
        _hand_over(db, old['id'], mine['id'])
        base.note(db, mine['id'], '接替 %s' % old['name'])
    return old['name']


def _hand_over(db, old, new):
    db.execute('UPDATE agents SET successor = ? WHERE id = ?', (new, old))
    db.execute("UPDATE tasks SET owner = ? WHERE owner = ? AND state IN ('doing', 'delivered')",
               (new, old))
    db.execute('INSERT OR IGNORE INTO roles SELECT ?, role FROM roles WHERE agent = ?', (new, old))
    # a test letter was only about the old chat's own wake-up path
    waiting = "recipient = ? AND state IN ('stored', 'notified', 'read') AND message IN" \
              " (SELECT id FROM messages WHERE kind IN ('ask', 'user', 'info'))"
    db.execute("INSERT OR IGNORE INTO letters (message, recipient, state)"
               " SELECT message, ?, 'stored' FROM letters WHERE " + waiting, (new, old))
    db.execute("UPDATE letters SET state = 'dropped' WHERE recipient = ?"
               " AND state IN ('stored', 'notified', 'read')", (old,))


# ---- signs of life

def moved(agent):
    """When the chat last did anything we can see."""
    life = 0
    if agent['session']:
        life = adapter(agent).ask('life', agent['session'].split(':', 1)[1]) or 0
    return max(agent['seen'], life)


def idle(db, agent):
    """Seconds since anything moved. Time the computer slept does not count."""
    if agent['left_at']:
        return float('inf')
    return max(0, now() - max(moved(agent), float(base.get(db, 'awake') or 0)))


def expected(agent):
    """It said what it is waiting for, and that time is not over."""
    return bool(agent['waiting_until'] and agent['waiting_until'] > now())


def gone(db, agent):
    return idle(db, agent) >= GONE and not expected(agent)


def still_working(db, tasks, budget=200000):
    """Refuse while files in the owner's folder keep changing: a job may run without the chat."""
    root = db.execute('PRAGMA database_list').fetchone()[2]
    root = os.path.dirname(os.path.dirname(root))
    for t in tasks:
        base_dir = t['workdir'] or ''
        if not os.path.isdir(base_dir):
            continue
        places = [base_dir]
        if os.path.realpath(base_dir) == root and t['files']:    # others work there too
            places = [os.path.join(base_dir, f) for f in t['files'].split('\n')]
        path = _changed(places, now() - IDLE, budget)
        if path:
            raise Stop('任务 %d 的文件最近 10 分钟还在变：%s\n先不接，过一会儿再看。'
                       % (t['id'], path))


def _changed(places, since, budget):
    todo = list(places)
    while todo:
        path = todo.pop()
        try:
            if not os.path.isdir(path) or os.path.islink(path):
                if os.lstat(path).st_mtime > since:
                    return path
                continue
            with os.scandir(path) as entries:
                for e in entries:
                    budget -= 1
                    if budget < 0:
                        return '%s（文件太多，没查完，先当它还在动）' % places[0]
                    if e.name in ('.git', base.BOX):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    elif e.stat(follow_symlinks=False).st_mtime > since:
                        return e.path
        except OSError:
            continue
    return None


# ---- roles

def role_cards():
    out = {}
    folder = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'roles')
    for path in sorted(glob.glob(os.path.join(folder, '*.md'))):
        text = base.read(path)
        out[os.path.basename(path)[:-3]] = (text.split('\n')[0].lstrip('# ').strip(), text)
    return out


def role_key(text):
    for key, (title, _) in role_cards().items():
        if text in (key, title):
            return key
    raise Stop('没有「%s」这个角色。现有：%s'
               % (text, '、'.join(t for t, _ in role_cards().values())))


def roles_of(db, agent_id):
    return [r[0] for r in rows(db, 'SELECT role FROM roles WHERE agent = ? ORDER BY role',
                               agent_id)]
