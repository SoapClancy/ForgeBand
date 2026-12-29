"""Who is who: adapters, names, joining, taking over, signs of life."""
import functools
import glob
import hashlib
import importlib
import itertools
import os
import random
import re
import time

from . import base
from .adapters import generic
from .base import Stop, note, now, one, rows, tr, tx

IDLE = 600       # nothing moved for this long: the turn has probably died
LIES = 180       # a call that its app has not handed on for this long needs the user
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


def called(db):
    """Everybody by name, and by those before the user changed it: others still remember them."""
    return {n: int(i) for i, n in rows(db, "SELECT id, name FROM agents UNION ALL SELECT value,"
                                           " substr(key, 5) FROM meta WHERE key LIKE 'was-%'")}


def taken(db, name):
    """Whose name this is or was. Upper and lower case make no difference."""
    return {n.casefold(): i for n, i in called(db).items()}.get(name.casefold())


def add_agent(db, provider, kind, session, seed, secret, address, cwd):
    name = next(n for n in (name_for(provider, seed, k) for k in itertools.count())
                if n and not taken(db, n))
    cur = db.execute('INSERT INTO agents (name, provider, adapter, session, secret, address, cwd,'
                     ' joined, seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                     (name, provider, kind, session, secret, address, cwd, now(), now()))
    return cur.lastrowid


# ---- who is running this command

def detect(env, new=None):
    """`new` is what the chat calls itself. A sub-task is nobody, whatever else it inherited."""
    found = [(a, s) for a, s in ((a, a.ask('session', env)) for a in adapters().values()) if s]
    if any(a.ask('child', env) for a, _ in found):
        raise Stop(tr('你是子任务，由主聊天代表：可以看 band state，不要登记，也不要改东西。'))
    if new and [a.PROVIDER for a, _ in found] == [new]:
        raise Stop(tr('工具已经认出这个聊天就是 %s，不用 --new，直接运行 band join') % new)
    if len(found) > 1 and not new:
        raise Stop(tr('环境里同时有几家的会话编号（%s），认不准你是谁。运行 band join --new 你是哪家')
                   % tr('、').join(a.PROVIDER for a, _ in found))
    return found[0] if found and not new else (None, None)


def me(db, as_name=None, env=os.environ):
    """The agent behind this command, or None if it has not joined."""
    if as_name:
        m = re.match(r'(.+)-(\d{4})$', as_name)
        i = m and taken(db, m[1])
        row = i and one(db, 'SELECT * FROM agents WHERE id = ? AND secret = ?', i, m[2])
        if not row:
            raise Stop(tr('--as 要写加入时发给你的完整名字，包括末尾 4 位数字。'))
        return row
    kind, session = detect(env)
    return kind and one(db, 'SELECT * FROM agents WHERE session = ?', kind.name + ':' + session)


def must(db, as_name=None, env=os.environ, writing=True):
    row = me(db, as_name, env)
    if row is None:
        raise Stop(tr('你还没加入。运行 band join；工具认不出你就运行 band join --new 你是哪家'))
    if row['successor'] and writing:
        raise Stop(tr('你（%s）已经由 %s 接替，这里不再收你的改动。没交接完的话告诉它，然后停下。')
                   % (row['name'], name_of(db, row['successor'])))
    if row['left_at'] and writing:      # not silently back: its last listener ends in one more turn
        raise Stop(tr('你（%s）已经交班，什么都不用做。用户要你接着干，就先运行 band join 回来。') % row['name'])
    db.execute('UPDATE agents SET seen = ? WHERE id = ?', (now(), row['id']))
    return row


def name_of(db, agent_id):
    row = agent_id and one(db, 'SELECT name FROM agents WHERE id = ?', agent_id)
    return row[0] if row else tr('用户')


def team(db):
    return rows(db, 'SELECT * FROM agents WHERE successor IS NULL AND left_at IS NULL ORDER BY id')


def find(db, text, left=False):
    """An agent by full name, or by any part that fits only one member of the team."""
    a = one(db, 'SELECT * FROM agents WHERE id = ?', taken(db, text))
    if a and a['successor']:      # never somebody else whose name only looks like it
        raise Stop(tr('%s 已经由 %s 接替') % (a['name'], name_of(db, heir(db, a['id']))))
    if a and a['left_at'] and not left:
        raise Stop(tr('%s 已经交班，收不到信。') % a['name'])
    if a:
        return a
    fits = [i for n, i in called(db).items() if '-%s-' % text in '-%s-' % n]
    near = [a for a in rows(db, 'SELECT * FROM agents WHERE successor IS NULL AND (? OR left_at IS'
                                ' NULL) ORDER BY id', left) if a['id'] in fits]
    if len(near) == 1:
        return near[0]
    names = tr('、').join(a['name'] for a in near or team(db))
    raise Stop((tr('「%s」不止一个：%s') if near else tr('没有叫「%s」的。现在有：%s')) % (text, names))


def heir(db, i):
    """Who speaks for this agent now: itself, or the last one in the chain that replaced it."""
    while True:
        row = one(db, 'SELECT successor FROM agents WHERE id = ?', i)
        if not row or not row[0]:
            return i
        i = row[0]


# ---- joining

def join(db, env=os.environ, new=None, as_name=None, cwd=None):
    """Returns (agent id, the --as name if one was handed out, first time here)."""
    if as_name:
        row = must(db, as_name, writing=False)
        db.execute('UPDATE agents SET left_at = NULL WHERE id = ? AND successor IS NULL',
                   (row['id'],))
        return must(db, as_name)['id'], as_name, False
    kind, session = detect(env, new)
    if new:
        if not re.match(r'[a-z][a-z0-9]{1,15}$', new):
            raise Stop(tr('--new 后面写你是哪家的模型，小写英文，例如 --new acme'))
        secret = '%04d' % random.SystemRandom().randrange(10000)
        seed = '%s%s' % (now(), random.SystemRandom().random())
        with tx(db):
            i = add_agent(db, new, 'generic', None, seed, secret, None, cwd)
            note(db, i, tr('加入'))
        return i, '%s-%s' % (name_of(db, i), secret), True
    if not kind:
        raise Stop(tr('认不出你是哪个 AI。运行 band join --new 你是哪家（小写英文）'))
    key = '%s:%s' % (kind.name, session)
    with tx(db):
        row = one(db, 'SELECT * FROM agents WHERE session = ?', key)
        if row and row['successor']:
            raise Stop(tr('你（%s）已经由 %s 接替。要重新开始，请用户新开一个聊天。')
                       % (row['name'], name_of(db, row['successor'])))
        if row:
            if row['left_at']:
                note(db, row['id'], tr('加入'))      # again
            db.execute('UPDATE agents SET seen = ?, left_at = NULL, cwd = ?, address = ?'
                       ' WHERE id = ?', (now(), cwd, kind.ask('address', env), row['id']))
            return row['id'], None, False
        i = add_agent(db, kind.PROVIDER, kind.name, key, session, None,
                      kind.ask('address', env), cwd)
        note(db, i, tr('加入'))
    return i, None, True


def replaceable(db, text):
    """The agent called `text`, if it handed over or has gone silent without a reason."""
    old = find(db, text, left=True)
    if old['left_at']:
        return old
    quiet = idle(db, old)
    if quiet < IDLE or expected(old):
        raise Stop(tr('%s %s，先不接。请它运行 band leave 交班，或等它停下 10 分钟。') % (
            old['name'], tr('在等「%s」，到 %s') % (old['waiting'], base.clock(old['waiting_until']))
            if expected(old) else tr('%s前还在动') % base.ago(quiet)))
    still_working(db, rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'",
                           old['id']))
    return old


def take_over(db, mine, text):
    """Returns the old name and what it left behind in words."""
    old = replaceable(db, text)
    if old['id'] == mine['id']:
        raise Stop(tr('不能接替自己'))
    with tx(db):
        fresh = one(db, 'SELECT * FROM agents WHERE id = ?', old['id'])
        if fresh['seen'] != old['seen'] or fresh['successor']:
            raise Stop(tr('%s 刚刚又动了，先不接。') % old['name'])
        _hand_over(db, old['id'], mine['id'])
        note(db, mine['id'], tr('接替 %s') % old['name'])
    last = one(db, 'SELECT body FROM events WHERE agent = ? AND %s ORDER BY id DESC'
                   % base.begins('交班：%s'), old['id'])
    return old['name'], last[0] if last and old['left_at'] else ''


def _hand_over(db, old, new):
    db.execute('UPDATE agents SET successor = ? WHERE id = ?', (new, old))
    db.execute("INSERT OR IGNORE INTO authors SELECT id, ?, ? FROM tasks WHERE owner = ?"
               " AND state IN ('doing', 'delivered')", (new, now(), old))
    db.execute("UPDATE tasks SET owner = ? WHERE owner = ? AND state IN ('doing', 'delivered')",
               (new, old))
    db.execute('INSERT OR IGNORE INTO roles SELECT ?, role FROM roles WHERE agent = ?', (new, old))
    # A test letter was only about the old chat's own wake-up path. `read` stays: work has begun.
    # Who did its own share of the same, or whose copy was taken back, has the rest to do now.
    db.execute("INSERT INTO letters (message, recipient, state, read) SELECT id, ?, 'stored', read"
               " FROM letters JOIN messages ON id = message WHERE recipient = ? AND kind != 'test'"
               " AND state NOT IN ('handled', 'dropped') ON CONFLICT DO UPDATE SET state = CASE"
               " WHEN state = 'dropped' AND handled OR state = 'handled' AND excluded.read AND"
               " message IN (SELECT id FROM messages WHERE job IS NULL) THEN 'stored' ELSE state"
               ' END, read = coalesce(read, excluded.read)', (new, old))
    db.execute("UPDATE letters SET state = 'dropped', handled = NULL WHERE recipient = ?"
               " AND state NOT IN ('handled', 'dropped')", (old,))


# ---- signs of life

@functools.lru_cache(maxsize=300)
def life(kind, session, slot):
    """Looked up once per slot of 2 seconds: one page asks hundreds of times."""
    return adapter({'adapter': kind}).ask('life', session.split(':', 1)[1]) or 0


def moved(agent):
    """When the chat last did anything we can see."""
    return max(agent['seen'], agent['session'] and life(
        agent['adapter'], agent['session'], time.monotonic() // 2) or 0)


def awake(db, i):
    """Since when it had a chance to do something: the last wake-up of the computer, or the end of
    a stop by the user."""
    return max(t for t in (0, base.woke(), *(float(base.get(db, k) or 0) for k in (
        'awake', 'awake-%d' % i))) if t <= now() + 60)


def idle(db, agent):
    """Seconds since anything moved. Time the computer slept does not count."""
    if agent['left_at']:
        return float('inf')
    life = moved(agent)
    return max(0, now() - max(life if life <= now() + 60 else 0, awake(db, agent['id'])))


@functools.lru_cache(maxsize=300)
def mark(kind, session, slot):
    return adapter({'adapter': kind}).ask('turn', session.split(':', 1)[1])


def says(db, i, word):
    """It says itself that it is working ('busy') or that its turn is over ('free')."""
    base.put(db, 'turn-%d' % i, '%s %r' % (word, now()))


def turn(db, agent):
    """Does its turn run, and since when? True, False, or None: nobody can tell. The one answer
    for everyone who asks. What it said itself counts, or what its app wrote down after that."""
    word, at = (base.get(db, 'turn-%d' % agent['id']) or ' 0').split(' ')
    busy, at = word == 'busy' if word else None, float(at)
    app = agent['session'] and mark(agent['adapter'], agent['session'], time.monotonic() // 2)
    if app and (app[1] >= at or app[0] and moved(agent) > at + 30):      # it went on after all
        busy, at = app
    if busy and idle(db, agent) >= IDLE and not expected(agent):
        busy = None
    return busy, at if busy is not None else moved(agent)


def lying(agent):
    """Since when a call to it lies with its app, or None."""
    return agent['session'] and adapter(agent).ask('lying', agent['session'].split(':', 1)[1])


def changed(db, me):
    """The user can give a chat another model or strength at any time. Keep when that was."""
    d = me['session'] and adapter(me).ask('about', me['session'].split(':', 1)[1], True) or {}
    runs, key = ' · '.join(d[k] for k in ('model', 'effort') if d.get(k)), 'runs-%d' % me['id']
    before = base.get(db, key)
    if runs and runs != before:
        with tx(db):
            base.put(db, key, runs)
            if before:
                base.note(db, me['id'], tr('换成 %s（原来 %s）') % (runs, before))


def expected(agent):
    """It said what it is waiting for, and that time is not over."""
    return bool(agent['waiting_until'] and agent['waiting_until'] > now())


def still_working(db, tasks, budget=200000):
    """Refuse while files in the owner's folder keep changing: a job may run without the chat.

    In the shared project folder only the task's own files can tell anything about its owner."""
    root = os.path.dirname(os.path.dirname(db.execute('PRAGMA database_list').fetchone()[2]))
    for t in tasks:
        base_dir = t['workdir'] or ''
        if not os.path.isdir(base_dir):
            continue
        places = [base_dir]
        if os.path.realpath(base_dir) == root:
            places = [os.path.join(base_dir, f) for f in (t['files'] or '').split('\n') if f]
        path = _changed(places, now() - IDLE, budget)
        if path:
            raise Stop(tr('任务 %d 的文件最近 10 分钟还在变：%s\n先不接，过一会儿再看。') % (t['id'], path))


def _changed(places, since, budget):
    for place in places:
        for folder, inside, files in os.walk(place) if os.path.isdir(place) else [
                (os.path.dirname(place), [], [os.path.basename(place)])]:
            inside[:] = [d for d in inside if d not in ('.git', base.BOX) and not os.path.exists(
                os.path.join(folder, d, '.git'))]      # that would be somebody's own checkout
            for path in (os.path.join(folder, f) for f in files):
                budget -= 1
                if budget < 0:      # too many to look at: the silence has to be enough
                    return None
                if os.path.lexists(path) and os.lstat(path).st_mtime > since:
                    return path
    return None


# ---- roles

def role_cards(tongue=None):
    out = {}
    for path in sorted(glob.glob(os.path.join(base.HERE, 'roles', '*.md'))):
        name = os.path.basename(path)
        text = base.page(os.path.join('roles', name), tongue)
        out[name[:-3]] = (text.split('\n')[0].lstrip('# ').strip(), text)
    return out


def role_key(text):
    """However it is called: its key, or its name in any of the languages."""
    for key in role_cards():
        if text.strip().lower() in [key] + [role_cards(x)[key][0] for x in base.LANGUAGES]:
            return key
    raise Stop(tr('没有「%s」这个角色。现有：%s') % (
        text, tr('、').join(t for t, _ in role_cards().values())))


def roles_of(db, agent_id):
    return [r[0] for r in rows(db, 'SELECT role FROM roles WHERE agent = ? ORDER BY role',
                               agent_id)]


def apart(db, agent_id):
    """It only shares the simulators: no work, no reviews and no talk of the others."""
    return roles_of(db, agent_id) == ['sims']
