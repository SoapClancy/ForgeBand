"""What several projects on this computer share: simulators, real devices, apps, heavy builds.
Whoever wants one writes it down first, where all can see it. Nothing here ever touches a device."""
import fcntl
import itertools
import json
import os
import re
import shlex
import sqlite3
import time
import unicodedata
from contextlib import closing, suppress

from . import base, mail, people, quota, sims
from .base import Stop, now, one, rows, tr, tx

WAIT = 600       # after its time is up, a use is respected this much longer
HOLD = 1200      # whatever moves on a simulator keeps it this long, so for half an hour in all
EVERY = 240      # how often somebody looks if anything moved
BUILDS = 3       # heavy builds at the same time
SIMS = 6         # simulators one agent may have at the same time, says the user
LONGEST = 240    # minutes for one claim, or a forgotten one keeps everybody away
# Nobody can look these up: they go by their name, a real device never by its number
OTHER = re.compile('(真机:(?![0-9A-F-]{24,}$)|应用:).|编译$')
OTHERS = {'real': '真机', 'app': '应用'}      # the same in English, and 'build'
SIM = re.compile('[0-9A-F-]{36}$')
# its own programs, and its window: no work
IDLE = 'CoreSimulator/Devices/', 'device claim', ' notifyutil ', ' -CurrentDeviceUDID '
TABLE = ('CREATE TABLE IF NOT EXISTS uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT, agent TEXT,'
         ' root TEXT, why TEXT, until REAL, since REAL)')
# what somebody got because another let its time pass
TAKEN = ('CREATE TABLE IF NOT EXISTS taken (at REAL, name TEXT, was TEXT, was_root TEXT,'
         ' agent TEXT, root TEXT, late REAL)')
# what an AI wants the user to allow. `state`: nothing yet, 'yes' or 'no'
ASKED = ('CREATE TABLE IF NOT EXISTS asked (id INTEGER PRIMARY KEY, at REAL, who TEXT, agent TEXT,'
         ' root TEXT, what TEXT, why TEXT, state TEXT)')


class Busy(Stop):
    """Somebody else has it: `by` are their claims."""
    def __init__(self, said, by):
        super().__init__(said)
        self.by = by


def simulators():
    found = sims.listed()
    if not found:
        raise Busy(tr('问不到模拟器的情况（xcrun simctl list 没有结果）。先别动它们，请用户看看。'), [])
    return found


def working():
    return '\n'.join(p for p in sims.output('ps', '-axww', '-o', 'args=').split('\n')
                     if not any(x in p for x in IDLE))


def shared():
    db = base.machine()
    db.execute(TABLE)
    db.execute(TAKEN)
    db.execute(ASKED)
    with suppress(sqlite3.OperationalError):      # it has it, unless an older version made it
        db.execute('ALTER TABLE uses ADD since REAL DEFAULT 0')
    return db


def seen(text, *args, of='uses'):
    """Reading is also allowed in a sandbox."""
    with closing(base.raw(os.path.join(base.local(), 'machine.db'), 3)) as db:
        there = one(db, 'SELECT 1 FROM sqlite_master WHERE name = ?', of)
        return rows(db, text, *args) if there else []      # nobody ever claimed anything


def me_as(db, agent):
    return agent['session'] or '%s %d' % (base.get(db, 'root'), agent['id'])


def key(word):
    """One thing has one name, however it is typed."""
    word = re.sub('[\\s"\'`‘’“”「」『』=]', '', unicodedata.normalize('NFKC', word))      # ：（） too
    kind, _, name = word.partition(':')
    kind = OTHERS.get(kind.lower(), kind) if name else re.sub(
        '^build(?=\\d?$)', '编译', kind, flags=re.I)
    if kind == '应用':
        name = re.sub(r'\.app$', '', os.path.basename(name.rstrip('/')), flags=re.I)
    return (kind + (':' + name if name else '')).upper()


def find(word, there):
    """(thing, name), or (None, all of that model). Whose it is a name does not tell. An unknown
    one is refused: a typing mistake would look as if it was free."""
    if OTHER.match(key(word)):
        return key(word), word
    some = [u for u, d in there.items() if d.get('kind') and key(word) in (
        key(d['kind']), key(d['kind'] + d['system']))]
    if some:
        return None, some
    fits = [d for d in there.values() if word.upper() == d['udid'].upper() or word == d['name']]
    if len(fits) != 1:
        raise Stop((tr('叫「%s」的模拟器不止一个，写编号：') if fits else tr('没有叫「%s」的模拟器，也没有这个型号。有的型号：'))
                   % word + tr('、').join([d['udid'] for d in fits] or sorted(
                       {'%(kind)s %(system)s' % d for d in there.values()})) + (
            '' if fits else tr('。真要测别的机型或系统，先向用户申请：band device ask "型号 系统" --for "为什么"。'
                            '别的写成：真机:名字、应用:名字、编译')))
    return fits[0]['udid'], fits[0]['name']


def linked(there, pairs, mine, new=None):
    """How the apps on a phone and its watch get to talk, for each pair in `mine`."""
    script = shlex.quote(os.path.join(base.door(), 'forgeband', 'sim-watch-link.sh'))
    return ''.join(tr('\n%s 这一对，每次开机后（先手机，再手表，各自等 bootstatus 完成）跑一次，不然两边的应用连不上：\n%s %s\n'
                   '再把两边的应用退出重开。还连不上，或要传文件：band device link') % ((
                       there[u[0]]['name'], script, ' '.join(u))) for u in (sorted(
                           p, key=lambda u: 'watch' in there[u]['system'].lower())
                               for p in pairs if p <= mine & set(there) and (not new or p & new)))


def link(db, agent):
    there, pairs = simulators()
    return base.page('watch-link.md').strip() + '\n' + (
        linked(there, pairs, {u['thing'] for u in held(db, agent)}) or tr('\n你现在没占着成对的手机和手表。'))


def pick(models, there, pairs, near, free):
    """One of each model. First a phone and a watch that belong together, also with what it has or
    wants already (`near`); then as `free` ranks them; then none whose other half somebody
    uses, the newer system, and no half of a pair somebody may need as a whole."""
    some = [c for c in itertools.product(*[[u for u in m if free(u) is not None] for m in models])
            if len(set(c)) == len(c)]
    if some:
        return min(some, key=lambda c: (
            -sum(p <= near | set(c) and bool(p & set(c)) for p in pairs), sum(map(free, c)), sum(
                free(u) is None for p in pairs if p & set(c) for u in p & set(there) - set(c)), [
                [-int(n) for n in re.findall(r'\d+', there[u]['system'])] + [0] for u in c],
            sum(bool(p & set(c)) for p in pairs), [there[u]['name'] for u in c]))
    busy = [u for m in models for u in m if free(u) is None]      # and by whom comes next
    if not busy:
        raise Stop(tr('没有这么多台'))
    return busy


def runs(use, running, phones=None):
    kind, _, name = key(use['thing']).partition(':')      # a build has no name to look for
    if kind == '真机':      # a number alone is ambiguous when others are claimed
        mine = '\n'.join(p for p in re.split(r'\n|\s(?=--?[A-Za-z])', running)
                         if 'Simulator' not in p)      # one command may test on both
        for value in re.findall(r'(?:^|[,\s])(?:name=|--device[ =])([^,\n]+)', mine, re.M):
            tail = r'\s+(?:(?:clean|test|build|archive|analyze|install)\b|\S*[./=])'
            if name in (key(value), key(re.split(tail, value, 1)[0])):
                return True
        option = r'(?im)(?:^|[,\s])(?:id=|(?:--(?:device(?:-id)?|udid|id)|-[dui])[ =])'
        return not phones and bool(re.search(option + r'["\x27]?(?:00008|[a-f0-9]{40}\b)', mine) or
            re.search(r'(?i)\bdevicectl\b.*\s(?:--device|-d)[ =]["\x27]?[a-f0-9]{8}-'
                      r'(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\b', running))
    target = '/%s.APP/' % name if kind == '应用' else name or kind
    return target in key(running) or bool(SIM.match(kind) and key(use['name']) in key(running))


def end(use):
    """From when on others may have it. Time asleep does not count."""
    return max(use['until'], base.woke() + HOLD * bool(SIM.match(use['thing']))) + WAIT


def stand(use, running=None, dark=()):
    """'theirs', or 'free'. Between that, what still keeps it from others after its time: a program
    'runs', it is 'unknown' if one does, or whoever had a simulator still 'works'."""
    if now() < end(use):
        return 'theirs'
    running = working() if running is None else running
    if running == '' or runs(use, running):
        return 'runs' if running else 'unknown'
    if running == ' ' or not SIM.match(use['thing']):      # ' ': the user knows better
        return 'free'
    return 'unknown' if use['thing'] in dark else 'works' if at_work(use) else 'free'


def over(use, running):
    return stand(use, running) == 'free'


def at_work(use, by=float('inf')):
    """Whoever claimed it is in the middle of a turn that began by then, or nobody can tell."""
    if not os.path.isdir(os.path.join(use['root'], base.BOX)):
        return False      # the whole project is gone
    try:
        with closing(base.open_box(use['root'], wait=3)) as db:
            old = people.taken(db, use['agent'])
            a = old and one(db, 'SELECT * FROM agents WHERE id = ?', people.heir(db, old))
            busy, since = people.turn(db, a) if a and not a['left_at'] else (False, 0)
            app = busy and a['session'] and people.mark(
                a['adapter'], a['session'], time.monotonic() // 2)
            # what it says itself is as new as its last command
            return bool(busy) and min(since, app[1] if app and app[0] else since) <= by
    except (OSError, sqlite3.Error, Stop):
        return True


def tell(use, said, kind='info'):
    """Whoever claimed it hears about it, but not twice before it read that."""
    with suppress(OSError, sqlite3.Error, Stop), closing(base.open_box(use['root'], wait=3)) as db:
        old = people.taken(db, use['agent'])
        with tx(db):
            to = old and people.heir(db, old)
            if to and not one(db, 'SELECT 1 FROM mailbox WHERE recipient = ? AND open AND body = ?',
                              to, said):
                mail.post(db, None, [to], kind, said)


def renew(all_, found, running):
    """Whatever moves on a simulator keeps it for whoever claimed it. Not what the AI is busy with:
    that may be something else by now."""
    moved, opened = sims.moved(found, running), sims.opened(found, running)
    for u in rows(all_, 'SELECT * FROM uses'):
        me, at = (u['thing'], u['who'], u['until']), opened.get(u['thing'], 0)
        if at > u['until'] + WAIT and not at_work(u, at):
            # the user may have opened it, or an AI without this tool: nobody has claimed that
            all_.execute('DELETE FROM uses WHERE (thing, who, until) = (?, ?, ?)', me)
            tell(u, tr('%s 到点没续，后来又被别人打开了，可能是用户自己：它不再归你，别用也别关') % u['name'])
        elif u['until'] < moved.get(u['thing'], 0) + HOLD:
            all_.execute('UPDATE uses SET until = ? WHERE (thing, who, until) = (?, ?, ?)', (
                moved[u['thing']] + HOLD,) + me)


def beat():
    """Every listener and the dashboard come here all the time: one of them does it for all."""
    path = os.path.join(base.local(), 'renewed')
    with suppress(OSError, sqlite3.Error):
        if any(SIM.match(u['thing']) for u in seen('SELECT thing FROM uses')) and not (
                os.path.exists(path) and 0 <= now() - os.path.getmtime(path) < EVERY):
            open(path, 'w').close()
            os.utime(path, (now(), now()))
            with closing(shared()) as all_:
                renew(all_, sims.listed(10), sims.programs())


def claim(db, agent, words, why, minutes=None, allowed=False, at=None, quiet=False):
    """All of them or none. Raises Stop with the reason, or returns what to tell the agent."""
    if minutes is not None and not 0 < minutes <= LONGEST:
        raise Stop(tr('一次最多 %d 分钟，不够到时再领') % LONGEST)
    who, root = me_as(db, agent), base.get(db, 'root')
    with closing(shared()) as all_:      # first: a sandbox may not ask about simulators either
        there, pairs = simulators() if any(not OTHER.match(key(w)) for w in words) else ({}, [])
        got = [find(w, there) for w in words]
        want, models = {t: n for t, n in got if t}, [some for t, some in got if not t]
        # ' ': the user knows that it is no work
        look_ = lambda: ' ' if allowed else working() if any(':' in t for t in want) or one(
            all_, 'SELECT 1 FROM uses WHERE until < ?', now()) else ''
        running = look_()
        a = one(db, 'SELECT * FROM agents WHERE id = ?', agent['id'])      # as it is after all that
        if a['left_at'] or a['successor'] or mail.paused(db, a) or quota.until(db, a):
            raise Stop(tr('用户叫停了，额度到线了，或你已经交班：没领。能接着做了，要用再领。'))
        with tx(all_):
            every, dark = rows(all_, 'SELECT * FROM uses'), ()      # old versions wrote some twice
            maybe = set(want).union(*models)
            if not allowed and any(SIM.match(u['thing']) and u['thing'] in maybe
                                 and now() >= u['until'] + WAIT for u in every):
                seen_ = sims.listed(5), sims.programs()      # now that nobody can change anything
                renew(all_, *seen_)
                dark, running = sims.unsure(*seen_, maybe), look_()
                every = rows(all_, 'SELECT * FROM uses')
            uses = {key(u['thing']): u for u in every}
            if '编译' in want:      # its own place again, or an unused one, or an old one
                free = sorted((uses[n]['who'] != who if n in uses else .5, n) for n in (
                    '编译%d' % i for i in range(1, BUILDS + 1)) if n not in uses
                              or uses[n]['who'] == who or over(uses[n], running))
                if not free:
                    raise Busy(tr('已经有 %d 个大型编译在跑，等一个完了再来。') % BUILDS, [
                        u for n, u in uses.items() if n[:2] == '编译' and u['who'] != who])
                want[free[0][1]] = want.pop('编译')
            if models:      # what it has, what is off, what somebody forgot, or only the user knows
                free = lambda u: (0 if uses[u]['who'] == who else 2 if stand(
                    uses[u], running, dark) == 'free' else None) if u in uses else (
                        1 if not there[u]['on'] else 3 if allowed else None)
                models = [[u for u in m if u not in want] for m in models]
                want.update((u, there[u]['name']) for u in pick(models, there, pairs, set(want) | {
                    t for t in uses if uses[t]['who'] == who}, free))
            mine = {t: u['name'] for t, u in uses.items() if SIM.match(t) and u['who'] == who
                    and stand(u, running, dark) != 'free'}      # nobody else could have it yet
            if len(set(mine).union(filter(SIM.match, want))) > max(SIMS, len(mine)):
                raise Stop(tr('一个 AI 最多同时占 %d 台模拟器，手机、手表、iPad 加起来算。你占着：%s。先放掉'
                           '不用的：band device release "名字"') % (SIMS, tr('、').join(
                               mine.values()) or tr('还没有')))
            lost = [dict(u, next=stand(u, running, dark)) for u in every
                    if key(u['thing']) in want and u['who'] != who]
            why_not = {'theirs': tr('。用户同意也还不行：请用户叫它放掉') * allowed,
                       'works': tr('。到点了，但它还在干活：已经写信问它')}
            busy = [tr('%s：%s 在用（%s，%s）%s') % (
                u['name'], u['agent'], os.path.basename(u['root']), left(u), why_not.get(
                    u['next'], tr('。像是还有程序在用：用户说可以再加 --user-ok')))
                    for u in lost if u['next'] != 'free']
            phones = [u for u in every if u['thing'][:3] == '真机:' and key(u['thing']) not in want
                      and now() < end(u)]
            on = {t for t in want if there.get(t, {}).get('on')}
            busy += [tr('%s：%s，但没人登记，可能是用户自己或没用 ForgeBand 的 AI 在用：别用也别关。%s用户说可以再加'
                     ' --user-ok，要问他就 band device ask') % (
                         n, tr('开着') if t in on else tr('像是还有程序在用'), tr('换一台关着的。') * (t in on))
                     for t, n in want.items()
                     if t not in uses and not allowed and (t in on or ':' in t and runs(
                         {'thing': t, 'name': n}, running, phones))]
            till = {t: now() + (minutes * 60 if minutes else HOLD if SIM.match(t) else 3600)
                    for t in want}
            if not busy:
                t, me = now(), (agent['name'], root)
                all_.executemany('INSERT INTO taken VALUES (?, ?, ?, ?, ?, ?, ?)', [
                    (t, u['name'], u['agent'], u['root']) + me + (t - u['until'],) for u in lost])
                all_.execute('DELETE FROM taken WHERE at < ?', (now() - 30 * 86400,))
                all_.executemany('DELETE FROM uses WHERE thing = ?', [(u['thing'],) for u in lost])
                for thing, name in want.items():
                    all_.execute('INSERT OR REPLACE INTO uses SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7,'
                                 ' ?8 WHERE NOT EXISTS (SELECT 1 FROM uses WHERE thing = ?1 AND'
                                 ' who = ?3 AND since > ?8)', (      # it asked once more since then
                        thing, name, who, agent['name'], root, why, till[thing], at or now()))
    me = tr('%s（%s）') % (agent['name'], os.path.basename(root))
    for u in lost:
        if not busy:
            tell(u, tr('%s 过了时间，已经归 %s用了：别再用它，也别关它，要用重新领（现在占着哪些只看状态行）') % (
                u['name'], me))
        elif u['next'] == 'works' and not quiet:
            tell(u, tr('%s 等着用 %s，它半小时没动静了。用完了就关掉、band device release；还要用就再领一次') % (
                me, u['name']))
    if busy:
        raise Busy(tr('没领到，一个都没领：\n%s\n先做别的，别自己当它空着。') % '\n'.join(busy),
                   [u for u in lost if u['next'] != 'free'])
    rule = base.read(os.path.join(base.local(), 'device-rules')).strip()
    names = tr('、').join(n if t == n or OTHER.match(t) else '%s %s' % (
        n, t.replace('编译', tr('编译'))) for t, n in want.items())
    more = [u['name'] for u in phones if u['who'] != who and '真机:' in ' '.join(want)]
    return tr('领到了，用到 %s：%s\n状态行里还写着占着它才算。用完先关掉你开的，再 band device release；不够就再领一次。%s') % (
        base.clock(min(till.values())), names, tr('\n用之前先看规矩：') + rule if rule else '') + (
        tr('\n别人占着的真机：%s。要是同一台，就放掉别用') % tr('、').join(more) if more else '') + linked(
            there, pairs, set(want) | {u['thing'] for u in every if u['who'] == who}, set(want))


def release(db, agent, words, leave_on=False, here=False, at=None):
    with closing(shared()) as all_:
        words, uses = [key(w) for w in words], held(db, agent, here)
        mine = [u for u in uses if u['since'] <= (at or now()) and (      # not what it took since
            not words or key(u['thing']) in words or key(u['name']) in words)]
        if uses and not mine:
            raise Stop(tr('没放掉，你占着的是：') + tr('、').join(u['name'] for u in uses))
        there = not leave_on and any(SIM.match(u['thing']) for u in mine) and simulators()[0] or {}
        on = [u['thing'] for u in mine if there.get(u['thing'], {}).get('on')]
        if on:
            raise Stop(tr('还开着，先关掉再放，不然别人领不到：\n%s\n你自己装的测试应用不要了，'
                          '关之前先卸载（数据会一起没了）。不是你开的、不该你关，就加 --leave-on')
                       % '\n'.join('xcrun simctl shutdown ' + x for x in on))
        mine = [u for u in mine if all_.execute('DELETE FROM uses WHERE (thing, who, root, since)'
                ' = (:thing, :who, :root, :since)', dict(u)).rowcount]      # if nothing changed it
    return tr('放掉了：') + tr('、').join(u['name'] for u in mine) if mine else tr('没有可放的，占着哪些看状态行')


def inherit(db, agent, old, at=None):
    """Whoever takes over a chat goes on with what it used in this project."""
    old = one(db, 'SELECT * FROM agents WHERE id = ? AND successor = ?', old, agent['id'])
    agent = one(db, 'SELECT * FROM agents WHERE id = ?', people.heir(db, old['id']))      # by now
    with closing(shared()) as all_:
        moved = all_.execute('UPDATE uses SET who = ?, agent = ?, since = ? WHERE who = ? AND'
                             ' root = ?', (me_as(db, agent), agent['name'], at or now(),
                                           me_as(db, old), base.get(db, 'root'))).rowcount
    return release(db, agent, [], True, True) if agent['left_at'] or quota.until(db, agent) else (
        tr('它占着的设备也归你了，看状态行。先看它起的程序还在不在上面跑') if moved else tr('它占着的设备已经放掉了，要用就领'))


def let_go(db, agent, here=False):
    """The agent stops for a long time: nobody should wait for what it no longer uses."""
    if held(db, agent, here):
        return do(db, agent, 'release', [], True, here) + tr('\n是你开的现在就关掉，不然别的聊天要用户同意才领得到。')


def held(db, agent, here=False):
    with suppress(OSError, sqlite3.Error):
        return [u for u in seen('SELECT * FROM uses WHERE who = ? ORDER BY until', me_as(db, agent))
                if not here or u['root'] == base.get(db, 'root')]
    return []


def given_back(db, agent, u):
    """It asked somebody outside of its sandbox to release this, and nobody did so far."""
    asked = [json.loads(r['value']) for r in rows(
        db, 'SELECT value FROM meta WHERE key LIKE ?', 'device-%%-%d' % agent['id'])]
    return any(what == 'release' and (not args[0] or {key(u['thing']), key(u['name'])} & {
        key(w) for w in args[0]}) for what, args in asked)


def left(u):
    s = u['until'] - now()
    return tr('还有 %s') % base.ago(s) if s > 0 else tr('过期 %s 了') % base.ago(-s)


def listed():
    """Every use on this computer but those of simulators, for people and for the dashboard."""
    return [dict(u, left=left(u), late=u['until'] < now()) for u in seen(
        'SELECT name, agent, root AS path, why, until, thing FROM uses ORDER BY name')
        if not SIM.match(u['thing'])]


def look(weigh=False, called=os.path.basename):
    """What goes on on the simulators: the same for all who ask. `called` names a project."""
    vendors = {a.PROVIDER for a in people.adapters().values() if a.PROVIDER}
    uses, there = seen('SELECT *, root AS path FROM uses'), sims.look(vendors, weigh)
    dark = sims.unsure(there['found'], there['running'], {u['thing'] for u in uses})
    uses = [dict(u, next=stand(u, dark=dark)) for u in uses if SIM.match(u['thing'])]
    return dict(sims.judge(dict(there, called=called), uses), at=now(), taken=[{
        'at': x['at'], 'text': tr('%s（%s）接手了 %s：原来是 %s（%s）登记的，到点 %s没续') % (
            x['agent'], called(x['root']), x['name'], x['was'],
            called(x['was_root']), base.ago(x['late']))} for x in seen(
                'SELECT * FROM taken WHERE at > ? ORDER BY rowid DESC', now() - 86400, of='taken')])


# ---- what is not there, or open without a claim: only the user can say yes

def ask(db, agent, what, why, at=None):
    what, why = (' '.join(x.split())[:200] for x in (what, why))
    if not what or not why:
        raise Stop(tr('写清楚要哪种机型、什么系统，为什么非它不可'))
    with closing(shared()) as all_, tx(all_):
        if any(what == u['what'] for u in asked(all_, me_as(db, agent))):
            raise Stop(tr('这个申请过了，用户还没定'))
        all_.execute('INSERT INTO asked VALUES (NULL, ?, ?, ?, ?, ?, ?, NULL)', (
            at or now(), me_as(db, agent), agent['name'], base.get(db, 'root'), what, why))
    return tr('向用户申请了，网页上会提醒他。先做别的，他定了会写信给你。没点头之前不用、不自己新建。')


def asked(db=None, who=None):
    """Not decided yet. After a day nobody waits for it any more."""
    sql, since = 'SELECT * FROM asked WHERE state IS NULL AND at > ? ORDER BY id', now() - 86400
    return [u for u in (rows(db, sql, since) if db else seen(sql, since, of='asked'))
            if who in (None, u['who'])]


def decide(n, state):
    """Returns who hears it. If nobody can be told, it stays open."""
    if state not in ('yes', 'no'):
        raise ValueError(tr('可以还是不行'))
    with closing(shared()) as all_, tx(all_):
        u = one(all_, 'SELECT * FROM asked WHERE id = ? AND state IS NULL', n)
        if not u:
            raise Stop(tr('这个申请已经定过了'))
        all_.execute('UPDATE asked SET state = ? WHERE id = ?', (state, n))
        with closing(base.open_box(u['root'], wait=3)) as db, tx(db):
            to = one(db, 'SELECT * FROM agents WHERE id = ?', people.heir(
                db, people.taken(db, u['agent'])))
            if not to['left_at']:
                mail.post(db, None, [to['id']], 'user', tr('你申请用「%s」，用户说%s') % (u['what'], (
                    tr('可以。开着没人登记的：band device claim 加 --user-ok。没有的机型就新建一台，'
                       '名字写「型号 - ForgeBand 编号」，再领。'
                    '那个系统没装，先告诉用户要下载多大，等他点头。')) if state == 'yes' else tr('不行。用现有的，或先做别的。')))
            return to['name'] + tr('（已经走了，没人收到）') * bool(to['left_at'])


# ---- a sandbox may neither write what is shared nor ask about simulators: somebody outside does

DO = {'claim': claim, 'release': release, 'inherit': inherit, 'ask': ask}      # and nothing else


def do(db, agent, what, *args):
    try:
        if serve(db, '-%d' % agent['id']):      # what it asked before comes first
            raise BlockingIOError      # somebody is at it: then this has to wait as well
        return DO[what](db, agent, *args)
    except (OSError, sqlite3.OperationalError):      # a damaged file is another error
        with tx(db):
            base.put(db, 'device-%.3f-%d' % (now(), agent['id']), json.dumps([what, args]))
    how = tr('已经托外面的代办，几分钟没回信就') if mail.reachable(db, agent) else tr('现在也没人能代办：')
    return tr('现在办不了，%s请用户打开面板 %s panel 。%s') % (
        how, mail.command(), tr('没说领到了就别动它。') * (what == 'claim'))


def serve(db, of=''):
    """One at a time. A request goes only together with its answer. Returns one that is left."""
    waiting = "SELECT * FROM meta WHERE key LIKE 'device-%" + of + "' ORDER BY key"
    if not one(db, waiting):
        return None
    with suppress(OSError, sqlite3.Error), open(
            os.path.join(base.get(db, 'root'), base.BOX, 'device.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        shared().close()      # or it cannot be done here either: leave it to others
        for r in rows(db, waiting):
            _, at, i = r['key'].split('-')
            agent = one(db, 'SELECT * FROM agents WHERE id = ?', i)
            gone, kind, what = not agent or agent['left_at'] or agent['successor'], 'ask', None
            try:
                what, args = json.loads(r['value'])
                said = DO[what](db, agent, *args, at=float(at))
                kind = 'ask' if what == 'claim' else 'info'
            except Stop as e:
                said = str(e)
            except (KeyError, TypeError, ValueError, AttributeError, sqlite3.InterfaceError):
                said = tr('这个请求看不懂，没办。要用就再领一次。')      # and the next ones go on
            with tx(db):
                db.execute('DELETE FROM meta WHERE key = ?', (r['key'],))
                if not gone:
                    head = tr('留言板：') if what in ('say', 'vote', 'answer') else tr('你要的设备：')
                    mail.post(db, None, [agent['id']], kind, head + (
                        said.encode('utf-8', 'replace').decode()))
    return one(db, waiting)
