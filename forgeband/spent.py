"""What a task took: how long each model worked on it, at each strength, and its tokens.

Every step is in the chats' own records, with its time, its model and its tokens. Which task a
chat was at then is known from what it told us: what it began last, until that ended.
"""
import contextlib
import json

from . import base, people, work
from .base import now, one, rows, tx

GAP = 600      # no step takes longer: it waited for the user, or the computer slept

# 1 begins, 0 hands over and waits, -1 is through with it
SEEN = """SELECT at, 1 way, task FROM authors WHERE agent = ?1
UNION SELECT max(claimed, at), CASE owner WHEN ?1 THEN 1 ELSE -1 END, id FROM tasks
  JOIN authors ON task = id AND agent = owner
  WHERE claimed AND id IN (SELECT task FROM authors WHERE agent = ?1)
UNION SELECT read, 1, task FROM letters JOIN messages ON id = message
  WHERE recipient = ?1 AND read AND job IS NOT NULL AND task
UNION SELECT created, 0, task FROM candidates WHERE author = ?1
UNION SELECT r.created, -1, task FROM reviews r JOIN candidates c ON c.id = candidate
  WHERE reviewer = ?1
UNION SELECT created, -1, task FROM says WHERE agent = ?1 AND item IS NULL AND %s
UNION SELECT closed, -1, id FROM tasks WHERE closed ORDER BY 1, 2""" % base.begins(
    '交出来时说：%s（工作目录 %s）')


def spells(db, a, i):
    """[(from, to)]: when this agent was at that task, and not at something it began later."""
    begun, waits, out, since = [], [], [], None
    for at, way, t in db.execute(SEEN, (a['id'],)):
        if way < 1 and t not in begun + waits:
            continue
        for some in (begun, waits):
            if t in some:
                some.remove(t)
        if way >= 0:
            (begun if way else waits).append(t)
        on = (begun or waits or [None])[-1] == i
        if on and since is None:
            since = at
        elif since is not None and not on:
            out, since = out + [(since, at)], None
    out += [(since, now())] if since is not None else []
    left = a['left_at'] or now()
    return [(x, min(y, left)) for x, y in out if x < min(y, left)]


def count(marks, parts):
    """{(model, strength): [seconds, new, written, read again]}. The time until an answer is that
    of the model that gives it. What ran side by side took its time only once."""
    out, times, threads = {}, {}, {}
    for m in marks:
        threads.setdefault(m['thread'], []).append(m)
    for steps in threads.values():
        kinds, kind = [], next((m['kind'] for m in reversed(steps) if m['kind']), None)
        for m in reversed(steps):
            kind = m['kind'] or kind
            kinds.append(kind)
        before = None
        for m, kind in zip(steps, reversed(kinds)):
            if not kind or before and m['at'] < before['at']:      # was written down before it ran
                continue
            if any(x < m['at'] <= y for x, y in parts):
                sums = out.setdefault(kind, [0, 0, 0, 0])
                sums[1:] = [a + b for a, b in zip(sums[1:], m['tokens'])]
            on = before and (before['on'] or before['on'] is None and m['kind'])
            if on and m['at'] - before['at'] <= GAP:
                times.setdefault(kind, []).extend(
                    (max(x, before['at']), min(y, m['at'])) for x, y in parts
                    if max(x, before['at']) < min(y, m['at']))
            before = dict(m, on=True) if m['on'] is None and on else m
    for kind, spans in times.items():
        end = 0
        for x, y in sorted(spans):
            out.setdefault(kind, [0, 0, 0, 0])[0] += max(0, y - max(x, end))
            end = max(end, y)
    return {kind: sums for kind, sums in out.items() if any(sums)}


def reckon(db, i):
    """Who has no record that can be read is in it too, without a model."""
    out = []
    for a in rows(db, """SELECT *, id IN (SELECT agent FROM authors WHERE task = ?1) AS own
            FROM agents WHERE own OR id IN (SELECT recipient FROM letters JOIN messages m ON
            m.id = message WHERE task = ?1 AND read AND job IS NOT NULL) OR id IN (SELECT reviewer
            FROM reviews JOIN candidates c ON c.id = candidate WHERE task = ?1)
            ORDER BY own DESC, id""", i):
        parts = spells(db, a, i)
        marks = parts and a['session'] and people.adapter(a).ask(
            'marks', a['session'].split(':', 1)[1], parts[0][0], parts[-1][1])
        found = count(marks or [], parts)
        out += [dict(zip(('time', 'new', 'written', 'again'), sums), agent=a['id'],
                     own=bool(a['own']), model=kind[0], effort=kind[1]) for kind, sums in sorted(
                         found.items(), key=lambda x: -x[1][0])] or [
            {'agent': a['id'], 'own': bool(a['own']), 'model': None}]
    return out


def of(db, i):
    """As it was put away; until then, as it is now."""
    kept = base.get(db, 'spent-%d' % i)
    return json.loads(kept) if kept else reckon(db, i)


def keep(root):
    """The apps delete old chats: what a task took is put away soon after its end. One each time,
    since some chats have a record of gigabytes."""
    with contextlib.closing(base.open_box(root, wait=3)) as db:
        t = one(db, "SELECT id FROM tasks WHERE claimed AND closed < ? AND 'spent-' || id NOT IN"
                    ' (SELECT key FROM meta) ORDER BY closed DESC', now() - 60)
        if t:
            found = json.dumps(reckon(db, t['id']))
            with tx(db):
                base.put(db, 'spent-%d' % t['id'], found)
