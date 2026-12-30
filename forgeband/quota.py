"""Who is out of quota, until when, and who is woken first when it is back.

Readings come from vendors' own files and from `band usage`. They belong to an account, not to
a chat, and each window counts on its own: the newest reading of a window is the one that holds.
"""
import datetime
import re
import sqlite3
from contextlib import closing, suppress

from . import base, people
from .adapters import generic
from .adapters.generic import MONTH
from .base import Stop, now, one, rows, tr, tx

WARN, FULL = (85, 95), (95, 98)      # percent used: windows under a day, longer ones
LAST = 99                            # what the user can let one go on to: it still ends in order
AFTER = 300                          # wait this long after the published reset
TURN = 600                           # the first chat after a reset has this long to prove it works
ASK = 900                            # where only a chat can look it up: how old it may get


def account(agent):
    a = people.adapter(agent)
    return a.ask('account', agent['session']) or a.ACCOUNT or agent['name']


def line(levels, minutes):
    return levels[minutes >= 1440]


def keep(db, found):
    """Store (account, minutes, used, resets, at) where it is newer than what is there. Of two at
    the same moment the fuller one came last."""
    have = {(r['account'], r['minutes']): (r['at'], r['used'] or 0)
            for r in rows(db, 'SELECT * FROM readings')}
    new = [r for r in found if (r[4], r[2] or 0) > have.get(r[:2], (0, 0))]
    if new:
        with tx(db):
            db.executemany(
                'INSERT INTO readings VALUES (?, ?, ?, ?, ?) ON CONFLICT (account, minutes) DO'
                ' UPDATE SET used = excluded.used, resets = excluded.resets, at = excluded.at'
                ' WHERE (excluded.at, excluded.used) > (readings.at, readings.used)', new)


def refresh(db, extra=()):
    """Bring together what this project, the other projects and the vendors' files know."""
    found, bills = [f[:5] for f in extra], {f[0]: (*f[5], f[4]) for f in extra if f[5:]}
    for a in people.team(db):
        q = a['session'] and people.adapter(a).ask('quota', a['session'].split(':', 1)[1])
        for w in q['windows'] if q else ():
            size = [w[k] for k in ('minutes', 'used', 'resets')]
            if w['minutes'] and all(isinstance(x or 0, (int, float)) for x in size):
                found.append((a['name'] if w.get('own') else account(a), *size, q['at']))
                if w.get('money'):
                    bills.setdefault(account(a), (*w['money'], q['at']))
    with suppress(OSError, sqlite3.Error), closing(base.machine()) as shared:
        root = base.get(db, 'root')      # it may have been moved, or the list lost
        base.register(shared, root)
        if base.get(db, 'registered') != root:
            base.put(db, 'registered', root)
        for p in rows(shared, "SELECT * FROM probes WHERE who != ''"):
            seen = one(db, 'SELECT max(seen) FROM agents WHERE ? IN (session, name)', p['who'])[0]
            if (seen or 0) > p['at']:      # it ran a command since: the account is open for all
                shared.execute("UPDATE probes SET who = '', at = ? WHERE account = ? AND who = ?",
                               (seen, p['account'], p['who']))
        # not those under the name of one chat: another project may have one that is called the same
        common = {n for a in people.adapters().values() for n in (a.ACCOUNT, *a.OTHERS)}
        for name in common & set(bills):
            shared.execute(
                'INSERT INTO bills VALUES (?, ?, ?, ?, ?) ON CONFLICT (account) DO UPDATE SET'
                ' used = excluded.used, most = excluded.most, unit = excluded.unit,'
                ' at = excluded.at WHERE excluded.at >= bills.at', (name, *bills[name]))
        found += [tuple(r) for r in rows(shared, 'SELECT * FROM readings') if r[0] in common]
        keep(shared, [r for r in found + [tuple(r) for r in rows(
            db, 'SELECT * FROM readings')] if r[0] in common])
    keep(db, found)


def known(db, agent):
    """Of the account, and of this chat alone where its model has a limit of its own."""
    return rows(db, 'SELECT * FROM readings WHERE account IN (?, ?) AND used IS NOT NULL'
                    ' ORDER BY minutes', account(agent), agent['name'])


def bill(r):
    """[spent this month, the most, its unit] behind a reading, or None. It is the account's: the
    projects share it."""
    with suppress(OSError, sqlite3.Error):
        if r['minutes'] == MONTH:
            with closing(base.machine()) as shared:
                b = one(shared, 'SELECT * FROM bills WHERE account = ? AND at >= ?',
                        r['account'], r['at'])
            return b and [b['used'], b['most'], b['unit']]


def full(db, agent):
    return [r for r in known(db, agent) if r['used'] >= line(FULL, r['minutes'])
            and not (r['used'] < LAST and passed(db, agent, r))]


def slot(agent, r):
    return 'pass-%d-%s%d' % (agent['id'], 'own-' * (r['account'] == agent['name']), r['minutes'])


def passed(db, agent, r):
    """Did the user let it go on in this very window? Not in the next one, nor in another."""
    last = float(base.get(db, slot(agent, r)) or 0)
    return now() < last and ends(r) <= last + TURN      # told a little differently each time


def let_pass(db, agent):
    """The user lets it go on until those windows start anew that are nearly used up now."""
    some = tight(db, agent)
    if not some or max(r['used'] for r in some) >= LAST:
        return False
    for r in some:
        base.put(db, slot(agent, r), str(ends(r)))
        base.note(db, None, tr('到停下线也让 %s 继续：%s，到 %s') % (
            agent['name'], span(r['minutes']), base.clock(ends(r))))
    return True


def revoke(db, agent, account=None):
    """Cancel this chat's permissions. Repeating a cancellation does not grant anything."""
    keys = [slot(agent, r) for r in known(db, agent) if r['account'] == account] if account else [
        r[0] for r in rows(db, "SELECT key FROM meta WHERE key LIKE ?", 'pass-%d-%%' % agent['id'])]
    if sum(db.execute('DELETE FROM meta WHERE key = ?', (key,)).rowcount for key in keys):
        base.note(db, None, tr('取消让 %s 到线也继续，恢复额度限制') % agent['name'])

def going(db, agent):
    """It is near the line, and the user has let it go on wherever it is."""
    some = tight(db, agent)
    return bool(some) and all(passed(db, agent, r) for r in some)


def tight(db, agent):
    return [r for r in known(db, agent) if r['used'] >= line(WARN, r['minutes'])
            and (r['resets'] or 0) > now()]


def ends(r):
    """When it may be used again. A window never lasts longer than its own length."""
    return (r['resets'] or r['at'] + r['minutes'] * 60) + AFTER


def until(db, agent):
    """When this agent may be used again, or None if it may be used now."""
    last = max([ends(r) for r in full(db, agent)] or [0])
    return last if last > now() else None


def back(db, agent):
    """Since when it has quota again, or 0. It may still take a while until its turn comes."""
    since = max([ends(r) for r in full(db, agent)] or [0])
    return since if since <= now() else 0


def first(db, agent):
    """After a reset one chat of the account goes first; the others follow once it worked."""
    since = back(db, agent)
    if not since:
        return True
    me, mine = agent['session'] or agent['name'], True
    with suppress(OSError, sqlite3.Error), closing(base.machine()) as shared, \
            tx(shared):
        row = one(shared, 'SELECT * FROM probes WHERE account = ? AND at BETWEEN ? AND ?',
                  account(agent), since, now())
        ours = row and row['who'] in (me, '')      # nobody: one has proved that it works
        mine = bool(not row or ours or now() >= row['at'] + TURN)
        if mine and not ours:
            shared.execute('INSERT OR REPLACE INTO probes VALUES (?, ?, ?)',
                           (account(agent), me, now()))
    return mine


def give_back(agent):
    """It could not even be woken: the next one goes first, at once."""
    with suppress(OSError, sqlite3.Error), closing(base.machine()) as shared:
        shared.execute('DELETE FROM probes WHERE who = ?', (agent['session'] or agent['name'],))


def recovered(db, name):
    """The user says this account works again."""
    refresh(db, [(name, r['minutes'], 0, r['resets'], now()) for r in rows(
        db, 'SELECT * FROM readings WHERE account = ?', name)])


# ---- words

def span(minutes):
    if minutes == MONTH:
        return tr('每月')
    return tr('每周') if minutes == 10080 else tr('%d 天') % (minutes // 1440) if minutes >= 1440 \
        else tr('%d 小时') % (minutes // 60) if minutes >= 60 else tr('%d 分钟') % minutes


def money(r):
    """What was spent, to put behind a reading, or nothing."""
    b = bill(r)
    said = ['' if x is None else ('$%.2f' if b[2] == 'usd' else '%.0f') % x for x in (b or ())[:2]]
    return ' (%s)' % ' / '.join(filter(None, said)) if b else ''


def old(r):
    """How old a reading is, in words to put behind it, or nothing if it is fresh."""
    return tr('（%s 的数）') % base.clock(r['at']) if now() - r['at'] > 1800 else ''


def advice(db, agent, remind=True):
    """What the agent should do about its own quota, or nothing."""
    stop = until(db, agent)
    if stop:
        return tr('额度到停下线了，预计 %s 恢复。你读得到额度就先登记最新的；还在线上就 band usage' \
               ' --stop "在做什么、下一步、没提交的在哪"，再 band end') % base.clock(stop)
    readings, hint = known(db, agent), ''
    at = max([r['at'] for r in readings] or [0])
    if remind and people.adapter(agent).MANUAL_QUOTA and now() - at > ASK:
        with suppress(sqlite3.Error):      # in a sandbox it may not write: then not this time
            if at or db.execute('INSERT OR IGNORE INTO meta VALUES (?, 1)', (
                    'quota-hint-%d' % agent['id'],)).rowcount:
                hint = tr('额度%s，先用 band usage 登记。') % (
                    tr('是 %s 登记的') % base.clock(at) if at else tr('还没登记'))
    high = tight(db, agent)
    return (hint + (tr('额度快用完（%s 已用 %d%%），%s') % (
        span(high[-1]['minutes']), high[-1]['used'], tr('用户放行了：照常干，到 %d%% 再停') % LAST
        if going(db, agent) else tr('别接大任务')) if high else '')).strip()


def parse(agent, text):
    """`5h:72:19:30` or `7d:41:2026-12-27T05:00:00Z`: length, percent used, when it is back.
    With 模型 in front it is a limit of this chat's model alone, not of the account.
    `月:984.65/1000` is money: spent this month and the most, `-` for none. It starts anew on the
    first, in UTC, as the vendors count."""
    m = re.match(r'(?:月|month):\$?(\d+(?:\.\d+)?)/\$?(\d+(?:\.\d+)?|-)(点|credits)?(?::(.+))?$',
                 text)
    if m:
        t = datetime.datetime.fromtimestamp(now(), datetime.timezone.utc)
        first = datetime.datetime(t.year + t.month // 12, t.month % 12 + 1, 1, tzinfo=t.tzinfo)
        w = generic.monthly(m[1], 'unlimited' if m[2] == '-' else m[2], moment(
            m[4].strip()) if m[4] else first.timestamp(), '' if m[3] else 'usd')
        return account(agent), MONTH, w['used'], w['resets'], now(), w['money']
    m = re.match(r'(模型|model )?(\d+)([mhd]):(\d+(?:\.\d+)?)%?:(.+)$', text)
    if not m:
        raise Stop(tr('额度写成「多长:已用百分比:恢复时间」，例如 5h:72:19:30 或'
                   ' 7d:41:2026-12-27T05:00:00Z；只有每月花费的写 月:已花/上限，例如 月:98.5/1000。收到的是：%s') % text)
    own, size, unit, used, when = m.groups()
    size, at = int(size) * {'m': 1, 'h': 60, 'd': 1440}[unit], moment(when.strip())
    if at and at > now() + size * 60 + 60:
        at -= 86400      # a clock time that has just passed
        if at > now():
            raise Stop(tr('恢复时间比这个窗口还远：%s') % text)
    return agent['name'] if own else account(agent), size, float(used), at, now()


def moment(text):
    """Epoch seconds, HH:MM (the next one), or ISO time, in UTC when it ends in Z."""
    if text in ('未知', 'unknown', '?'):
        return None
    if re.match(r'\d{9,}$', text):
        return float(text)
    today = datetime.datetime.fromtimestamp(now())
    try:
        if re.match(r'\d\d?:\d\d$', text):
            at = datetime.datetime.combine(today, datetime.time(*map(int, text.split(':'))))
            return (at if at > today else at + datetime.timedelta(1)).timestamp()
        return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except ValueError:
        raise Stop(tr('看不懂恢复时间「%s」') % text)
