"""Who is out of quota, until when, and who is woken first when it is back.

Readings come from vendors' own files and from `band usage`. They belong to an account, not to
a chat, and each window counts on its own: the newest reading of a window is the one that holds.
"""
import calendar
import re
import time

from . import base, people
from .base import Stop, now, one, rows, tx

WARN, FULL = (80, 90), (90, 97)      # percent used: windows under a day, longer ones
AFTER = 300                          # wait this long after the published reset
TURN = 600                           # the first chat after a reset has this long to prove it works


def account(agent):
    return people.adapter(agent).ACCOUNT or agent['name']


def line(levels, minutes):
    return levels[minutes >= 1440]


def keep(db, found):
    """Store (account, minutes, used, resets, at) where it is newer than what is there."""
    have = {(r['account'], r['minutes']): r['at'] for r in rows(db, 'SELECT * FROM readings')}
    new = [r for r in found if r[4] > have.get(r[:2], 0)]
    if new:
        with tx(db):
            db.executemany(
                'INSERT INTO readings VALUES (?, ?, ?, ?, ?) ON CONFLICT (account, minutes) DO'
                ' UPDATE SET used = excluded.used, resets = excluded.resets, at = excluded.at'
                ' WHERE excluded.at > readings.at', new)


def refresh(db, extra=()):
    """Bring together what this project, the other projects and the vendors' files know."""
    found = list(extra)
    for a in people.team(db):
        q = a['session'] and people.adapter(a).ask('quota', a['session'].split(':', 1)[1])
        for w in q['windows'] if q else ():
            found.append((account(a), w['minutes'], w['used'], w['resets'], q['at']))
    shared = base.machine()
    if shared:
        found += [tuple(r) for r in rows(shared, 'SELECT * FROM readings')]
        keep(shared, found + [tuple(r) for r in rows(db, 'SELECT * FROM readings')])
        shared.close()
    keep(db, found)


def known(db, agent):
    return rows(db, 'SELECT * FROM readings WHERE account = ? AND used IS NOT NULL'
                    ' ORDER BY minutes', account(agent))


def full(db, agent):
    """Windows at the stop line whose return time is known. Unknown times are not guessed."""
    return [r for r in known(db, agent) if r['resets'] and r['used'] >= line(FULL, r['minutes'])]


def until(db, agent):
    """When this agent may be used again, or None if it may be used now."""
    last = max([r['resets'] + AFTER for r in full(db, agent)] or [0])
    return last if last > now() else None


def back(db, agent):
    """The time its quota came back, while nobody on the account has shown that yet."""
    times = [r['resets'] + AFTER for r in full(db, agent)]
    return max(times) if times and max(times) <= now() else None


def first(db, agent):
    """After a reset one chat of the account goes first; the others follow once it worked."""
    since = back(db, agent)
    shared = since and base.machine()
    if not shared:
        return True
    me = agent['session'] or agent['name']
    with tx(shared):
        row = one(shared, 'SELECT * FROM probes WHERE account = ?', account(agent))
        mine = not row or row['who'] == me or not since <= row['at'] <= now() < row['at'] + TURN
        if mine and not (row and row['who'] == me and row['at'] >= since):
            shared.execute('INSERT OR REPLACE INTO probes VALUES (?, ?, ?)',
                           (account(agent), me, now()))
    shared.close()
    return mine


def recovered(db, name):
    """The user says this account works again."""
    refresh(db, [(name, r['minutes'], 0, r['resets'], now()) for r in rows(
        db, 'SELECT * FROM readings WHERE account = ?', name)])


# ---- words

def span(minutes):
    return '每周' if minutes == 10080 else '%d 天' % (minutes // 1440) if minutes >= 1440 \
        else '%d 小时' % (minutes // 60) if minutes >= 60 else '%d 分钟' % minutes


def advice(db, agent):
    """What the agent should do about its own quota, or nothing."""
    stop = until(db, agent)
    if stop:
        return '额度到停下线了，预计 %s 恢复：band usage --stop "在做什么、下一步、没提交的在哪"，' \
               '然后结束这一轮' % base.clock(stop)
    high = [r for r in known(db, agent) if r['used'] >= line(WARN, r['minutes'])
            and (r['resets'] or 0) > now()]
    return '额度快用完（%s 已用 %d%%），别接大任务' % (
        span(high[-1]['minutes']), high[-1]['used']) if high else ''


def parse(text):
    """`5h:72:19:30` or `7d:41:2026-12-27T05:00:00Z`: length, percent used, when it is back."""
    m = re.match(r'(\d+)([mhd]):(\d+(?:\.\d+)?)%?:(.+)$', text)
    if not m:
        raise Stop('额度写成「多长:已用百分比:恢复时间」，例如 5h:72:19:30 或'
                   ' 7d:41:2026-12-27T05:00:00Z，收到的是：%s' % text)
    size, unit, used, when = m.groups()
    return int(size) * {'m': 1, 'h': 60, 'd': 1440}[unit], float(used), moment(when.strip())


def moment(text):
    """Epoch seconds, HH:MM (the next one), or ISO time, in UTC when it ends in Z."""
    if text in ('未知', '?'):
        return None
    if re.match(r'\d{9,}(\.\d+)?$', text):
        return float(text)
    m = re.match(r'(\d\d?):(\d\d)$', text)
    if m:
        t = list(time.localtime(now()))
        t[3:6] = int(m.group(1)), int(m.group(2)), 0
        found = time.mktime(tuple(t[:8]) + (-1,))
        return found if found > now() else found + 86400
    m = re.match(r'(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(Z?)$', text)
    if not m:
        raise Stop('看不懂恢复时间「%s」' % text)
    t = time.strptime(m.group(1) + ' ' + m.group(2), '%Y-%m-%d %H:%M')
    return calendar.timegm(t) if m.group(3) else time.mktime(t)
