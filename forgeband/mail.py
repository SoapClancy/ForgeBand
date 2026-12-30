"""Letters and waking: who must be told, who tells them, and when to stop trying."""
import contextlib
import fcntl
import os
import shlex
import sqlite3
import subprocess
import sys
import threading
import time

from . import base, device, people, quota, work
from .base import Stop, now, one, rows, tr, tx

WAKES = "('ask', 'user', 'test')"
CLAIM = 60        # a dispatcher that claimed a wake-up has this long to do it
AGAIN = 600       # still unread after this long: wake again
TRIES = 3         # then leave it to the user


# ---- writing

def post(db, sender, to, kind, body, task=None, candidate=None, job=None, reply_to=None):
    """Store one message for some recipients, or for the user: `to` is None. In a transaction."""
    if to is not None and not to:
        raise Stop(tr('没有收件人'))
    to = sorted(set(to or ()))
    for r in to if kind != 'info' else ():      # the tries that failed were for older letters
        db.execute('UPDATE agents SET wake_count = 0, wake_sent = NULL, wake_error = NULL WHERE'
                   ' id = ? AND (wake_sent <= ? OR NOT EXISTS (SELECT 1 FROM mailbox WHERE'
                   ' recipient = agents.id AND open))', (r, now() - AGAIN))
    cur = db.execute('INSERT INTO messages (sender, kind, job, body, task, candidate, reply_to,'
                     ' created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                     (sender, kind, job, body, task, candidate, reply_to, now()))
    db.executemany("INSERT INTO letters (message, recipient, state) VALUES (?, ?, 'stored')",
                   [(cur.lastrowid, r) for r in to])
    return cur.lastrowid


def recipients(db, me_id, text):
    role = text.startswith(('role:', '角色:')) and people.role_key(text.split(':', 1)[1])
    if role or text in ('all', '全部'):
        return [a['id'] for a in people.team(db) if a['id'] != me_id and (
            role in people.roles_of(db, a['id']) if role else not people.apart(db, a['id']))]
    return [people.find(db, text)['id']]


def handle(db, me_id, ids):
    """Mark my letters handled. Safe to repeat."""
    for i in ids:
        row = one(db, 'SELECT state FROM letters WHERE message = ? AND recipient = ?', i, me_id)
        if not row:
            raise Stop(tr('信 %s 不是给你的') % i)
        if row['state'] in ('stored', 'notified'):
            raise Stop(tr('信 %s 你还没读，先运行 band inbox') % i)
        db.execute("UPDATE letters SET state = 'handled', handled = ?"
                   " WHERE message = ? AND recipient = ? AND state = 'read'", (now(), i, me_id))


def finish_jobs(db, me_id, task, *jobs):
    """The work itself was just recorded, so the letters that asked for it are done too, and what I
    read of the talk about a review."""
    for job in jobs:
        db.execute("UPDATE letters SET state = 'handled', handled = ?1 WHERE recipient = ?2 AND"
                   " state != 'handled' AND message IN (SELECT id FROM mailbox WHERE recipient = ?2"
                   " AND task = ?3 AND (job = ?4 AND open OR ?4 = 'review' AND candidate AND NOT"
                   ' fresh AND coalesce(job, ?4) = ?4))', (now(), me_id, task, job))


def drop_jobs(db, task, only=None):
    """Requests about an older version, or to a former owner, no longer need an answer."""
    db.execute("UPDATE letters SET state = 'dropped' WHERE (message, recipient) IN (SELECT id,"
               ' recipient FROM mailbox WHERE task = ? AND job IS NOT NULL AND open)'
               ' AND (? IS NULL OR recipient = ?)', (task, only, only))


def farewell(db, agent, why):
    """It leaves: whoever waits for an answer from it must hear that none will come."""
    team = [a['id'] for a in people.team(db)]
    for m in rows(db, "SELECT * FROM mailbox WHERE recipient = ? AND open AND kind = 'ask' AND"
                      ' job IS NULL AND sender IS NOT NULL AND sender != recipient', agent['id']):
        if people.heir(db, m['sender']) in team:
            post(db, agent['id'], [people.heir(db, m['sender'])], 'ask',
                 tr('我交班了，信 %d 没做完：%s') % (m['id'], why), reply_to=m['id'])


# ---- reading

def inbox(db, me_id):
    """(what I had read but not finished, what is new). Reading clears the pending wake-up."""
    with tx(db):
        letters = rows(db, 'SELECT * FROM mailbox WHERE recipient = ? AND open ORDER BY id', me_id)
        unfinished = [m for m in letters if not m['fresh']]
        fresh = [m for m in letters if m['fresh']]
        for m in fresh:
            # nothing to do beyond having read it; also when the tool says: go on with your work
            quiet = m['kind'] in ('info', 'test') or m['kind'] == 'ask' and not m['sender']
            db.execute('UPDATE letters SET state = ?, read = ?, handled = ? WHERE message = ? AND'
                       ' recipient = ?', ('handled' if quiet else 'read', now(),
                                          now() if quiet else None, m['id'], me_id))
        rung = float(base.get(db, 'rung-%d' % me_id) or 0)      # later than that the user came
        db.execute("DELETE FROM meta WHERE key = 'rung-%d'" % me_id)
        db.execute('UPDATE agents SET wake_claim = NULL, wake_sent = NULL, wake_count = 0,'
                   ' wake_error = NULL, wake_ok = CASE WHEN ? THEN ? ELSE wake_ok END WHERE id = ?',
                   (bool(fresh) and now() - rung < 300, now(), me_id))
    return unfinished, fresh


def finish(db, me):
    """Its turn ends, unless there is a letter to read. Whoever writes to it at this moment comes
    either before this, and is seen here, or after it, and sees that it has to be woken."""
    with tx(db):
        me = one(db, 'SELECT * FROM agents WHERE id = ?', me['id'])      # stopped just now?
        if unread(db, me['id'], "('ask', 'user')") and not (
                paused(db, me) or quota.until(db, me)):
            return False
        people.says(db, me['id'], 'free')
        return True


def unread(db, me_id, kinds=WAKES):
    return one(db, 'SELECT count(*) FROM mailbox WHERE recipient = ? AND fresh AND kind IN '
                   + kinds, me_id)[0]


def stalled(db, agent):
    """Letters it read but never finished, when the chat itself has gone quiet."""
    left = rows(db, "SELECT * FROM mailbox WHERE recipient = ? AND state = 'read' AND kind IN"
                    " ('ask', 'user') AND nudges < ?", agent['id'], TRIES)
    return left if left and not people.expected(agent) and (
        people.idle(db, agent) >= people.IDLE) else []


def gone(db, agent):
    """May others take its work? Being idle is not enough while it can still be asked."""
    if agent['left_at']:
        return True
    if people.idle(db, agent) < people.GONE or people.expected(agent) or paused(db, agent):
        return False
    return not reachable(db, agent) or bool(quota.until(db, agent)) or bool(one(
        db, "SELECT 1 FROM mailbox WHERE recipient = ? AND open AND kind IN ('ask', 'user') AND"
            ' created <= ?', agent['id'], now() - people.GONE))


def parked(agent):
    """The user stopped it alone, and not just now: nobody waits for its review any more."""
    return 0 < (agent['paused'] or 0) < now() - people.GONE


def left(db, i):
    """What it began and has not finished, in words."""
    return [tr('任务 %d') % r[0] for r in rows(
        db, "SELECT id FROM tasks WHERE owner = ? AND state = 'doing' ORDER BY id", i)] + [
            tr('信 %d') % r[0] for r in rows(
                db, "SELECT message FROM letters WHERE recipient = ? AND state = 'read'", i)]


def cut_off(db, agent):
    """Its quota ran out in the middle of something: a letter waits for it, however and whenever
    the quota comes back."""
    moved = people.moved(agent)
    if not now() - 8 * 86400 < moved < now() - people.IDLE or people.expected(agent) \
            or unread(db, agent['id']) or not left(db, agent['id']):
        return
    low = quota.full(db, agent)      # or else its own record still tells how its last turn ended
    if low and max(r['at'] for r in low) - people.GONE < moved < max(quota.ends(r) for r in low) \
            or agent['session'] and people.adapter(agent).ask(
                'cut', agent['session'].split(':', 1)[1]):
        with tx(db):
            if left(db, agent['id']) and not unread(db, agent['id']):
                post(db, None, [agent['id']], 'ask', tr('额度到过停下线。接着做手上的事。'))


# ---- waking others

def paused(db, agent):
    """Of an agent: when it was stopped alone, 0 if it goes on though everyone was stopped, or
    None if it does what everyone does."""
    return bool(base.get(db, 'paused') if agent['paused'] is None else agent['paused'])


def pause(db, ids=None):
    """The user stops everyone, or only some. Nothing starts again by itself."""
    if ids is None:
        base.put(db, 'paused', base.get(db, 'paused') or str(now()))
        db.execute('UPDATE agents SET paused = NULL WHERE paused = 0')
    for i in ids or ():
        db.execute('UPDATE agents SET paused = ? WHERE id = ?', (now(), i))
    base.note(db, None, tr('叫停') + (tr('全部') if ids is None else tr('、').join(
        people.name_of(db, i) for i in ids)))


def resume(db, ids=None, by=None, alone=True):
    """Go on. Whoever was stopped in the middle of something is told, nobody else is woken. If
    everyone was stopped and only some go on, the others stay stopped. Whoever was stopped alone
    goes on only if alone."""
    going = [a for a in rows(db, 'SELECT * FROM agents') if paused(db, a) and (      # also who
        ids is None or a['id'] in ids) and (      # left: it may come back
            alone or not a['paused'] or a['id'] == by)]
    for a in going:
        db.execute('UPDATE agents SET paused = 0 WHERE id = ?', (a['id'],))
        base.put(db, 'awake-%d' % a['id'], str(now()))      # it was not late while it was stopped
        if a['id'] != by:      # being stopped may have ended its turn
            db.execute("DELETE FROM meta WHERE key = 'turn-%d'" % a['id'])
    if ids is None or all(a['paused'] is not None for a in people.team(db)):      # nobody is left
        db.execute("DELETE FROM meta WHERE key = 'paused'")
    if not base.get(db, 'paused'):
        db.execute('UPDATE agents SET paused = NULL WHERE paused = 0')
    for a in going:
        if a['id'] != by and not a['left_at'] and left(db, a['id']):
            post(db, None, [a['id']], 'ask', tr('用户点了「继续」：接着做手上的事。'))
    base.note(db, None, tr('继续'))


def wake_text(root):
    return tr('运行 {0} inbox ，按里面说的做，最后运行 {0} end 收工。').format(command(root))


def command(root=None, as_name=None):
    out = shlex.quote(os.path.join(base.door(), 'band'))
    if root:
        out += ' -C ' + shlex.quote(base.far(root) or root)
    return out + (' --as ' + as_name if as_name else '')


def due(db, agent):
    """Is there a reason to wake this agent now, and is it time?"""
    if agent['wake_count'] >= TRIES or agent['successor'] or agent['left_at'] or paused(db, agent):
        return False
    if agent['wake_claim'] and 0 <= now() - agent['wake_claim'] < CLAIM \
            or quota.until(db, agent):
        return False
    if people.lying(agent):      # one more would only cost a turn more
        return False
    if unread(db, agent['id']):
        if not agent['wake_sent']:      # not while it works, if somebody can still do it later
            return not people.turn(db, agent)[0] or not reachable(db, agent)
        waited = now() - max(agent['wake_sent'], people.awake(db, agent['id']))
        return waited >= AGAIN and people.idle(db, agent) >= people.IDLE
    if agent['wake_sent'] and 0 <= now() - agent['wake_sent'] < AGAIN:
        return False
    return bool(stalled(db, agent))


def pump(db, root, by):
    """Ask for owed reviews, and wake everyone who can be woken from outside and is due."""
    work.chase(db)
    for agent in people.team(db):
        kind = people.adapter(agent)
        cut_off(db, agent)
        if not kind.PUSH or not agent['session'] or agent['id'] == by or not due(
                db, agent) or not kind.ask('can_wake'):
            continue
        quota.refresh(db)      # waking the one before may have taken long
        if not due(db, agent) or not quota.first(db, agent):
            continue
        session = agent['session'].split(':', 1)[1]
        if claim := _claim(db, agent, by):
            ok, detail = kind.ask('wake', session, wake_text(root))
            _woken(db, agent['id'], None if ok else (detail or tr('没有说明')), claim)
            if not ok:
                quota.give_back(agent)


def _claim(db, agent, by):
    """Only one process gets to wake a given agent; a claim that led nowhere expires."""
    with tx(db):
        fresh, t = one(db, 'SELECT * FROM agents WHERE id = ?', agent['id']), now()
        if any(fresh[k] != agent[k] for k in ('wake_claim', 'wake_sent')) or not due(db, fresh):
            return False
        db.execute('UPDATE agents SET wake_claim = ?, wake_by = ? WHERE id = ?',
                   (t, by, agent['id']))
    return t


def _woken(db, agent_id, error, claim=None):
    with tx(db):
        if not db.execute('UPDATE agents SET wake_claim = NULL WHERE id = ? AND wake_claim = ?',
                          (agent_id, claim)).rowcount:
            return      # it read its letters meanwhile: a later one needs its own wake-up
        db.execute('UPDATE agents SET wake_sent = ?, wake_error = ?, wake_count = wake_count + 1'
                   ' WHERE id = ?', (now(), error, agent_id))
        if error is None:
            mark_notified(db, agent_id)


def mark_notified(db, agent_id):
    if people.turn(db, one(db, 'SELECT * FROM agents WHERE id = ?', agent_id))[0] is False:
        base.put(db, 'rung-%d' % agent_id, str(now()))      # if it reads now, waking it works
    if not db.execute("UPDATE letters SET state = 'notified', notified = ? WHERE recipient = ?"
                      " AND state = 'stored'", (now(), agent_id)).rowcount:
        db.execute("UPDATE letters SET nudges = nudges + 1 WHERE recipient = ? AND"
                   " state = 'read'", (agent_id,))


def reachable(db, agent):
    """It listens itself, or somebody who listens may wake this vendor's chats."""
    push = people.adapter(agent).PUSH and agent['session']
    return any(agent['adapter'] in r['hands'].split() if push else r['agent'] == agent['id']
               for r in rows(db, 'SELECT * FROM listeners WHERE beat > ?', now() - people.LISTEN))


# ---- listening for myself

SHELLS = ('sh', 'bash', 'zsh', 'fish', 'dash', 'env', 'login', 'timeout', 'nohup')


def hosts(pid):
    """Processes above this one, without shells: if one of them ends, so has the chat."""
    try:
        out = subprocess.run(['/bin/ps', '-axo', 'pid=,ppid=,comm='], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    table = {}
    for line in out.decode('utf-8', 'replace').splitlines():
        p = line.split(None, 2)
        if len(p) == 3:
            table[int(p[0])] = (int(p[1]), os.path.basename(p[2]).lstrip('-'))
    found, pid = [], table.get(pid, (0, ''))[0]
    while pid > 1 and pid in table:
        if table[pid][1] not in SHELLS:
            found.append(pid)
        pid = table[pid][0]
    return found


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError as e:      # not allowed to ask: assume it lives
        return not isinstance(e, ProcessLookupError)
    return True


def reason_to_stop(db, agent):
    """Why `watch` should end now, or None. Marks the letters as announced."""
    if agent['successor'] or agent['left_at']:
        return tr('你已经交班或由别人接替，监听结束，什么都不用做。')
    if paused(db, agent) or not (unread(db, agent['id']) or stalled(db, agent)):
        return None
    quota.refresh(db)      # a turn started without quota would only die, and the listener with it
    if quota.until(db, agent) or not quota.first(db, agent):
        return None
    with tx(db):
        new, old = unread(db, agent['id']), len(stalled(db, agent))
        if (new or old) and not paused(db, one(db, 'SELECT * FROM agents WHERE id=?', agent[0])):
            mark_notified(db, agent['id'])
            return tr('有 %d 封新信。') % new if new else tr('有 %d 件读过没做完的事，聊天已经 10 分钟没动。') % old


def beat(db, root, me):
    """What every listener outside a sandbox does all the time. The dashboard is number 0."""
    from . import waiting      # it needs this one first
    os.chdir('/')      # the folder it was started in goes when its task is closed
    old = one(db, 'SELECT beat FROM listeners WHERE agent = ? AND pid = ?', me, os.getpid())
    if old and abs(now() - old[0]) > 120:      # the computer slept: nobody is late
        base.put(db, 'awake', str(now()))
    db.execute('INSERT OR REPLACE INTO listeners VALUES (?, ?, ?, ?, ?)',
               (me, os.getpid(), now(), ' '.join(people.hands()), base.VERSION))
    quota.refresh(db)
    device.serve(db)
    device.beat()
    waiting.beat()
    pump(db, root, me)


jobs = {}


def tend(root, always=True):
    with contextlib.suppress(Exception), contextlib.closing(base.open_box(root, wait=3)) as db:
        if not always and one(db, "SELECT 1 FROM listeners WHERE beat > ? AND hands != ''"
                                  ' AND pid != ?', now() - people.LISTEN, os.getpid()):
            db.execute('DELETE FROM listeners WHERE pid = ?', (os.getpid(),))
        else:
            beat(db, root, 0)


def aside(roots, mine=None):
    """Whatever hangs in some projects goes on by itself: 2 seconds are lost, however many.
    A listener leaves out its own project, and looks for copies of a team before that."""
    end, twice = time.monotonic() + 2, base.twice(roots)
    for root in roots:
        if root != mine and root not in twice and (root not in jobs or not jobs[root].is_alive()):
            jobs[root] = threading.Thread(target=tend, args=(root, mine is None), daemon=True)
            jobs[root].start()
            jobs[root].join(max(0, end - time.monotonic()))


def help_others(root):
    """Projects where nobody listens who may wake others: whoever listens anywhere does it."""
    if people.hands():
        aside(base.projects()[0], root)


def watch(root, agent_id, pid_hint=None, tick=5, say=print):
    """Returns True if the chat now has something to do and must listen again."""
    run = os.path.join(root, base.BOX, 'run')
    os.makedirs(run, exist_ok=True)
    lock = open(os.path.join(run, '%d.lock' % agent_id), 'a+')
    chain, tries = [pid_hint] if pid_hint else hosts(os.getpid()), 0
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:      # the listener of an app that just quit needs a moment to notice
            lock.seek(0)
            tries += 1
            if lock.read() == str(chain) or tries > 14:
                say(tr('已经在听，什么都不用做，也不要再开。'))
                return False
            time.sleep(0.5)
    lock.truncate(0)
    lock.write(str(chain))
    lock.flush()
    db, trouble, last = base.open_box(root), 0, 0
    try:
        while True:
            try:
                t = now()
                if not all(alive(p) for p in chain):
                    return False
                agent = one(db, 'SELECT * FROM agents WHERE id = ?', agent_id)
                if t - last >= 15 or t < last:
                    fresh = base.open_box(root)      # it may have been restored from a copy
                    db.close()
                    db = fresh
                    last = t
                    beat(db, root, agent_id)
                    help_others(root)
                why = reason_to_stop(db, agent)
                if why:
                    say(why)
                    sys.stdout.flush()
                    return not (agent['successor'] or agent['left_at'])
                trouble = 0
            except (sqlite3.Error, Stop) as e:
                trouble += 1
                if trouble >= 5:
                    say(tr('监听停了。请告诉用户：%s') % base.failed(root, e))
                    return False
            sys.stdout.flush()
            time.sleep(tick)
    finally:
        with contextlib.suppress(sqlite3.Error, Stop):
            db.execute('DELETE FROM listeners WHERE agent = ? AND pid = ?', (agent_id, os.getpid()))
            pump(db, root, agent_id)      # nobody may be left to do later what was put off
