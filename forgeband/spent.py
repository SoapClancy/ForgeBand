"""What a task took: how long each model worked on it, at each strength, and its tokens.

Every step is in the chats' own records, with its time, its model and its tokens. Which task a
chat was at then is known from what it told us: what it began last, until that ended.
"""
import contextlib
import json

from . import base, people, work
from .adapters import _prices
from .base import now, rows, tx

GAP = 600      # no step takes longer: it waited for the user, or the computer slept
CLAIM = '接了任务 %d'
later = {}      # {(project, task): when to look again for a record that was not there}
live = {}      # {(project, task): (when, what `reckon` found)}, until it is put away

# 1 begins, 0 hands over and waits, -1 is through with it; 2 went away, -2 is back
SEEN = """WITH mine AS (SELECT task FROM authors WHERE agent = ?1), claims AS (SELECT * FROM authors
  UNION SELECT CAST(ltrim(body, '%s') AS INTEGER), agent, at FROM events WHERE %s)
SELECT at, CASE agent WHEN ?1 THEN 1 ELSE -1 END way, task FROM claims WHERE task IN mine
UNION SELECT at, CASE WHEN %s THEN 2 ELSE -2 END, NULL FROM events WHERE agent = ?1 AND %s
UNION SELECT read, 1, task FROM letters JOIN messages ON id = message
  WHERE recipient = ?1 AND read AND job IS NOT NULL AND task
UNION SELECT created, 0, task FROM candidates WHERE author = ?1
UNION SELECT r.created, -1, task FROM reviews r JOIN candidates c ON c.id = candidate
  WHERE reviewer = ?1
UNION SELECT created, -1, task FROM says WHERE agent = ?1 AND item IS NULL AND %s
UNION SELECT closed, -1, id FROM tasks WHERE closed ORDER BY 1, 2""" % (
    CLAIM + base.english().get(CLAIM, ''), base.begins(CLAIM), base.begins('交班：%s'),
    base.begins('交班：%s', '加入'), base.begins('交出来时说：%s（工作目录 %s）'))


def spells(db, a, i):
    """[(from, to)]: when this agent was at that task, and not at something it began later."""
    begun, waits, out, since, away = [], [], [], None, False
    for at, way, t in db.execute(SEEN, (a['id'],)):
        if t is None:
            away = way > 0
        elif way > 0 or t in begun + waits:
            away = away and way < 0
            for some in (begun, waits):
                if t in some:
                    some.remove(t)
            if way >= 0:
                (begun if way else waits).append(t)
        on = not away and (begun or waits or [None])[-1] == i
        if on and since is None:
            since = at
        elif since is not None and not on:
            out, since = out + [(since, at)], None
    return out + ([(since, now())] if since is not None else [])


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


def priced(r):
    known = _prices.cost(r) if r['model'] else None
    return dict(r, cost=known or 0, least=bool(r['model']) and known is None)


def of(db, i):
    """As it was put away; until then, as it is now."""
    kept = base.get(db, 'spent-%d' % i)
    return json.loads(kept) if kept else reckon(db, i)


def brief(db, root):
    """What each task took, in short, as counted last: nothing is read for it."""
    found = {i: known for (at, i), (_, known) in list(live.items()) if at == root}
    found.update((i, json.loads(text)) for i, text in rows(
        db, "SELECT substr(key, 7) + 0, value FROM meta WHERE key LIKE 'spent-%'"))
    back, out = work.sent_back(db), {}
    for i, in rows(db, "SELECT id FROM tasks WHERE state IN ('doing', 'delivered', 'closed')"):
        known = [priced(r) for r in found.get(i, ()) if r['model']]
        out[i] = {'time': sum(r['time'] for r in known), 'back': back.get(i, 0),
                  'written': sum(r['written'] for r in known),
                  'cost': sum(r['cost'] for r in known), 'least': any(r['least'] for r in known),
                  'part': len(known) < len(found.get(i, ()))}
    return out


def keep(root, seen=False):
    """The apps delete old chats: what a task took is put away soon after its end. One each time,
    since some chats have a record of gigabytes. Until a day has passed what is unknown may come.
    While somebody looks, what is under way is counted too, one each time and once a minute."""
    with contextlib.closing(base.open_box(root, wait=3)) as db:
        old = {t['id']: abs(now() - live.get((root, t['id']), (0,))[0]) for t in rows(
            db, 'SELECT id FROM tasks WHERE claimed AND closed IS NULL') if seen}
        i = max(old, key=old.get, default=None)      # `abs`: the clock may have been put back
        if i and old[i] >= 60:
            live[root, i] = now(), live.get((root, i), (0, []))[1]      # if it fails, others go on
            live[root, i] = now(), reckon(db, i)
        for t in rows(db, "SELECT id, closed FROM tasks WHERE claimed AND closed < ? AND 'spent-'"
                          ' || id NOT IN (SELECT key FROM meta) ORDER BY closed DESC', now() - 60):
            if later.get((root, t['id']), 0) <= now():
                later[root, t['id']] = now() + 3600
                found = reckon(db, t['id'])
                live[root, t['id']] = now(), found
                if all(r['model'] for r in found) or t['closed'] < now() - 86400:
                    with tx(db):
                        base.put(db, 'spent-%d' % t['id'], json.dumps(found))
                return
