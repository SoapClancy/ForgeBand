"""Letters and waking: who must be told, who tells them, and when to stop trying."""
import fcntl
import os
import shlex
import sqlite3
import subprocess
import sys
import time

from . import base, people, quota
from .base import Stop, now, one, rows, tx

WAKES = "('ask', 'user', 'test')"
OPEN = "('stored', 'notified')"
CLAIM = 60        # a dispatcher that claimed a wake-up has this long to do it
AGAIN = 600       # still unread after this long: wake again
TRIES = 3         # then leave it to the user


# ---- writing

def post(db, sender, to, kind, body, task=None, candidate=None, job=None, reply_to=None):
    """Store one message for some recipients. Call inside a transaction."""
    to = sorted(set(to))
    if not to:
        raise Stop('没有收件人')
    for r in to if kind != 'info' else ():      # the tries that failed were for older letters
        db.execute('UPDATE agents SET wake_count = 0, wake_sent = NULL, wake_error = NULL WHERE'
                   " id = ? AND (wake_sent <= ? OR NOT EXISTS (SELECT 1 FROM letters WHERE"
                   " recipient = agents.id AND state IN ('stored', 'notified', 'read')))",
                   (r, now() - AGAIN))
    cur = db.execute(
        'INSERT INTO messages (sender, kind, job, body, task, candidate, reply_to, created)'
        ' VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (sender, kind, job, body, task, candidate, reply_to, now()))
    db.executemany("INSERT INTO letters (message, recipient, state) VALUES (?, ?, 'stored')",
                   [(cur.lastrowid, r) for r in to])
    return cur.lastrowid


def recipients(db, me_id, text):
    if text in ('all', '全部'):
        return [a['id'] for a in people.team(db) if a['id'] != me_id]
    if text.startswith(('role:', '角色:')):
        role = people.role_key(text.split(':', 1)[1])
        return [a['id'] for a in people.team(db)
                if a['id'] != me_id and role in people.roles_of(db, a['id'])]
    return [people.find(db, text)['id']]


def handle(db, me_id, ids):
    """Mark my letters handled. Safe to repeat."""
    for i in ids:
        row = one(db, 'SELECT state FROM letters WHERE message = ? AND recipient = ?', i, me_id)
        if not row:
            raise Stop('信 %s 不是给你的' % i)
        if row['state'] in ('stored', 'notified'):
            raise Stop('信 %s 你还没读，先运行 band inbox' % i)
        db.execute("UPDATE letters SET state = 'handled', handled = ?"
                   " WHERE message = ? AND recipient = ? AND state = 'read'", (now(), i, me_id))


def finish_jobs(db, me_id, task, *jobs):
    """The work itself was just recorded, so the letters that asked for it are done too."""
    for job in jobs:
        db.execute("UPDATE letters SET state = 'handled', handled = ? WHERE recipient = ?"
                   " AND state IN ('stored', 'notified', 'read')"
                   ' AND message IN (SELECT id FROM messages WHERE task = ? AND job = ?)',
                   (now(), me_id, task, job))


def drop_jobs(db, task, only=None):
    """Requests about an older version, or to a former owner, no longer need an answer."""
    db.execute("UPDATE letters SET state = 'dropped' WHERE state IN ('stored', 'notified', 'read')"
               ' AND message IN (SELECT id FROM messages WHERE task = ? AND job IS NOT NULL)'
               ' AND (? IS NULL OR recipient = ?)', (task, only, only))


def farewell(db, agent, why):
    """It leaves: whoever waits for an answer from it must hear that none will come."""
    asked = {}
    for m in rows(db, 'SELECT m.* FROM letters l JOIN messages m ON m.id = l.message WHERE'
                      " l.recipient = ? AND l.state IN ('stored', 'notified', 'read') AND"
                      " m.kind = 'ask' AND m.sender IS NOT NULL AND m.sender != l.recipient",
                  agent['id']):
        what = '任务 %d 没审，再请一个：band deliver %d --commit 同一个提交 --to 名字' % (
            m['task'], m['task']) if m['job'] == 'review' else '信 %d 没做完' % m['id']
        asked.setdefault(people.heir(db, m['sender']), []).append(what)
    team = [a['id'] for a in people.team(db)]
    for i, what in asked.items():
        if i in team:
            post(db, agent['id'], [i], 'ask', '我交班了：%s。%s' % (why, '；'.join(what)))


# ---- reading

LETTER = 'SELECT m.*, l.state, l.nudges FROM letters l JOIN messages m ON m.id = l.message' \
         ' WHERE l.recipient = ? AND l.state IN %s ORDER BY m.id'


def inbox(db, me_id):
    """(what I had read but not finished, what is new). Reading clears the pending wake-up."""
    with tx(db):
        unfinished = rows(db, LETTER % "('read')", me_id)
        fresh = rows(db, LETTER % OPEN, me_id)
        for m in fresh:
            quiet = m['kind'] in ('info', 'test')      # nothing to do beyond having read it
            db.execute('UPDATE letters SET state = ?, read = ?, handled = ?'
                       ' WHERE message = ? AND recipient = ?',
                       ('handled' if quiet else 'read', now(), now() if quiet else None,
                        m['id'], me_id))
            if m['kind'] == 'test' and m['state'] == 'notified':
                db.execute('UPDATE agents SET wake_ok = ? WHERE id = ?', (now(), me_id))
        db.execute('UPDATE agents SET wake_claim = NULL, wake_sent = NULL, wake_count = 0,'
                   ' wake_error = NULL WHERE id = ?', (me_id,))
    return unfinished, fresh


def unread(db, me_id, kinds=WAKES):
    return one(db, 'SELECT count(*) FROM letters l JOIN messages m ON m.id = l.message WHERE'
               ' l.recipient = ? AND l.state IN %s AND m.kind IN %s' % (OPEN, kinds), me_id)[0]


def stalled(db, agent):
    """Letters it read but never finished, when the chat itself has gone quiet."""
    left = rows(db, "SELECT l.* FROM letters l JOIN messages m ON m.id = l.message WHERE"
                " l.recipient = ? AND l.state = 'read' AND m.kind IN ('ask', 'user')"
                ' AND l.nudges < ?', agent['id'], TRIES)
    if not left or people.expected(agent) or people.idle(db, agent) < people.IDLE:
        return []
    return left


def gone(db, agent):
    """May others take its work? Being idle is not enough while it can still be asked."""
    if agent['left_at']:
        return True
    if people.idle(db, agent) < people.GONE or people.expected(agent) or paused(db, agent):
        return False
    return not reachable(db, agent) or bool(quota.until(db, agent)) or bool(one(
        db, 'SELECT 1 FROM letters l JOIN messages m ON m.id = l.message WHERE l.recipient = ?'
            " AND l.state IN ('stored', 'notified', 'read') AND m.kind IN ('ask', 'user') AND"
            ' m.created <= ?', agent['id'], now() - people.GONE))


def cut_off(db, agent):
    """Its quota ran out in the middle of a task and is back, but the chat is not."""
    back = quota.back(db, agent)
    return bool(back and people.moved(agent) < back and one(
        db, "SELECT 1 FROM tasks WHERE owner = ? AND state = 'doing'", agent['id']))


# ---- waking others

def paused(db, agent):
    return bool(agent['paused'] or base.get(db, 'paused'))


def pause(db, ids=None):
    """The user stops everyone, or only some. Nothing starts again by itself."""
    if ids is None:
        base.put(db, 'paused', str(now()))
    for i in ids or ():
        db.execute('UPDATE agents SET paused = ? WHERE id = ?', (now(), i))
    base.note(db, None, '叫停' + ('全部' if ids is None else '、'.join(
        people.name_of(db, i) for i in ids)))


def resume(db, ids=None, by=None):
    """Go on. Whoever was in the middle of something is told, the others need no wake-up."""
    if ids is None:
        db.execute("DELETE FROM meta WHERE key = 'paused'")
        ids = [a['id'] for a in people.team(db)]
    for i in ids:
        db.execute('UPDATE agents SET paused = NULL WHERE id = ?', (i,))
        busy = one(db, "SELECT 1 FROM tasks WHERE owner = ? AND state = 'doing' UNION SELECT 1"
                       " FROM letters WHERE recipient = ? AND state = 'read'", i, i)
        if busy and i != by and not base.get(db, 'paused'):
            post(db, None, [i], 'ask', '用户点了「继续」：接着做手上的事。')
    base.put(db, 'awake', str(now()))      # nobody was late while everything stood still
    base.note(db, None, '继续')


def wake_text(root):
    return '运行 %s inbox ，按里面说的做，做完就结束这一轮。' % command(root)


def command(root=None, as_name=None):
    out = shlex.quote(os.path.join(base.CODE, 'band'))
    if root:
        out += ' -C ' + shlex.quote(root)
    return out + (' --as ' + as_name if as_name else '')


def due(db, agent):
    """Is there a reason to wake this agent now, and is it time?"""
    if agent['wake_count'] >= TRIES or paused(db, agent):
        return False
    if agent['wake_claim'] and 0 <= now() - agent['wake_claim'] < CLAIM \
            or quota.until(db, agent):
        return False
    if unread(db, agent['id']):
        if not agent['wake_sent']:
            return True
        waited = now() - max(agent['wake_sent'], float(base.get(db, 'awake') or 0))
        return waited >= AGAIN and people.idle(db, agent) >= people.IDLE
    if agent['wake_sent'] and 0 <= now() - agent['wake_sent'] < AGAIN:
        return False
    return bool(stalled(db, agent)) or cut_off(db, agent)


def pump(db, root, by):
    """Wake everyone who can be woken from outside and is due. Returns what was done."""
    done = []
    for agent in people.team(db):
        kind = people.adapter(agent)
        if not kind.PUSH or not agent['session'] or agent['id'] == by or not due(db, agent):
            continue
        if not kind.ask('can_wake') or not quota.first(db, agent):
            continue
        session = agent['session'].split(':', 1)[1]
        if _claim(db, agent, by):
            ok, detail = kind.ask('wake', session, wake_text(root))
            _woken(db, agent['id'], None if ok else (detail or '没有说明'))
            done.append((agent['name'], ok, detail))
    return done


def _claim(db, agent, by):
    """Only one process gets to wake a given agent; a claim that led nowhere expires."""
    with tx(db):
        fresh = one(db, 'SELECT * FROM agents WHERE id = ?', agent['id'])
        if fresh['wake_claim'] != agent['wake_claim'] or fresh['wake_sent'] != agent['wake_sent'] \
                or not due(db, fresh):
            return False
        db.execute('UPDATE agents SET wake_claim = ?, wake_by = ? WHERE id = ?',
                   (now(), by, agent['id']))
    return True


def _woken(db, agent_id, error):
    with tx(db):
        agent = one(db, 'SELECT * FROM agents WHERE id = ?', agent_id)
        if not (unread(db, agent_id) or cut_off(db, agent) or one(
                db, "SELECT 1 FROM letters WHERE recipient = ? AND state = 'read'", agent_id)):
            db.execute('UPDATE agents SET wake_claim = NULL WHERE id = ?', (agent_id,))
            return      # it finished everything in the meantime
        db.execute('UPDATE agents SET wake_claim = NULL, wake_sent = ?, wake_error = ?,'
                   ' wake_count = wake_count + 1 WHERE id = ?',
                   (now(), error, agent_id))
        if error is None:
            mark_notified(db, agent_id)


def mark_notified(db, agent_id):
    db.execute("UPDATE letters SET state = 'notified', notified = ? WHERE recipient = ?"
               " AND state = 'stored'", (now(), agent_id))
    db.execute("UPDATE letters SET nudges = nudges + 1 WHERE recipient = ? AND state = 'read'",
               (agent_id,))


def helped(db, vendor):
    """Is anyone listening who may wake this vendor's chats?"""
    return any(vendor in r['hands'].split() for r in rows(
        db, 'SELECT hands FROM listeners WHERE beat > ?', now() - people.LISTEN))


def reachable(db, agent):
    if people.adapter(agent).PUSH and agent['session']:
        return helped(db, agent['adapter'])
    return one(db, 'SELECT count(*) FROM listeners WHERE agent = ? AND beat > ?',
               agent['id'], now() - people.LISTEN)[0] > 0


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
    except ProcessLookupError:
        return False
    except OSError:
        return True       # not allowed to ask: assume it lives
    return True


def reason_to_stop(db, agent):
    """Why `watch` should end now, or None. Marks the letters as announced."""
    if agent['successor']:
        return '你已经由 %s 接替，什么都不用做。' % people.name_of(db, agent['successor'])
    if agent['left_at']:
        return '你已经交班，监听结束，什么都不用做。'
    if paused(db, agent) or not (
            unread(db, agent['id']) or stalled(db, agent) or cut_off(db, agent)):
        return None
    quota.refresh(db)      # a turn started without quota would only die, and the listener with it
    if quota.until(db, agent) or not quota.first(db, agent):
        return None
    with tx(db):
        new = unread(db, agent['id'])
        if new:
            mark_notified(db, agent['id'])
            return '有 %d 封新信。' % new
        old = stalled(db, agent)
        if old:
            mark_notified(db, agent['id'])
            return '有 %d 件读过没做完的事，聊天已经 10 分钟没动。' % len(old)
    return '额度恢复了，手上的任务还没做完。'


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
                say('已经在听，什么都不用做，也不要再开。')
                return False
            time.sleep(0.5)
    lock.truncate(0)
    lock.write(str(chain))
    lock.flush()
    db, trouble = base.open_box(root), 0
    can, last, beat = ' '.join(people.hands()), now(), 0
    try:
        while True:
            try:
                t = now()
                if not all(alive(p) for p in chain):
                    return False
                if abs(t - last) > 120:      # the computer slept: nobody is late
                    base.put(db, 'awake', str(t))
                last = t
                agent = one(db, 'SELECT * FROM agents WHERE id = ?', agent_id)
                if t - beat >= 15 or t < beat:
                    fresh = base.open_box(root)      # it may have been restored from a copy
                    db.close()
                    db = fresh
                    db.execute('INSERT OR REPLACE INTO listeners VALUES (?, ?, ?, ?, ?)',
                               (agent_id, os.getpid(), t, can, base.VERSION))
                    beat = t
                    quota.refresh(db)
                    pump(db, root, agent_id)
                    if not base.get(db, 'registered') and base.register(root):
                        base.put(db, 'registered', '1')
                why = reason_to_stop(db, agent)
                if why:
                    say(why)
                    return not (agent['successor'] or agent['left_at'])
                trouble = 0
            except (sqlite3.Error, Stop) as e:
                trouble += 1
                if trouble >= 5:
                    say('监听读不了数据库：%s。请告诉用户。' % e)
                    return False
            sys.stdout.flush()
            time.sleep(tick)
    finally:
        try:
            db.execute('DELETE FROM listeners WHERE agent = ? AND pid = ?',
                       (agent_id, os.getpid()))
        except sqlite3.Error:
            pass
