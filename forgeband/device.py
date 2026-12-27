"""What several projects on this computer share: simulators, real devices, apps, heavy builds.
Whoever wants one writes it down first, where all can see it. Nothing here ever touches a device."""
import fcntl
import json
import os
import re
import sqlite3
import subprocess
import unicodedata
from contextlib import closing, suppress

from . import base, mail, people, quota
from .base import Stop, now, one, rows, tx

WAIT = 600       # after its time is up, a use is respected this much longer
BUILDS = 3       # heavy builds at the same time
LONGEST = 240    # minutes for one claim, or a forgotten one keeps everybody away
# Nobody can look these up: they go by their name, a real device never by its number
OTHER = re.compile('(真机:(?![0-9A-F-]{24,}$)|应用:).|编译$')
SIM = re.compile('[0-9A-F-]{36}$')
# its own programs, and its window: no work
IDLE = 'CoreSimulator/Devices/', 'device claim', ' notifyutil ', ' -CurrentDeviceUDID '
TABLE = ('CREATE TABLE IF NOT EXISTS uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT, agent TEXT,'
         ' root TEXT, why TEXT, until REAL, since REAL)')


def output(*command):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=30,
                              stderr=subprocess.DEVNULL, encoding='utf-8', errors='replace').stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def simulators():
    try:
        found = json.loads(output(os.environ.get('BAND_XCRUN') or 'xcrun', 'simctl', 'list',
                                  'devices', '-j'))['devices']
        return {d['udid']: d for some in found.values() for d in some}
    except (ValueError, KeyError, TypeError):
        raise Stop('问不到模拟器的情况（xcrun simctl list 没有结果）。先别动它们，请用户看看。')


def working():
    return '\n'.join(p for p in output('ps', '-axww', '-o', 'args=').split('\n')
                     if not any(x in p for x in IDLE))


def is_on(sims, thing):
    return sims.get(thing, {}).get('state', 'Shutdown') != 'Shutdown'


def shared():
    db = base.machine()
    db.execute(TABLE)
    with suppress(sqlite3.OperationalError):      # it has it, unless an older version made it
        db.execute('ALTER TABLE uses ADD since REAL DEFAULT 0')
    return db


def seen(text, *args):
    """Reading is also allowed in a sandbox."""
    with closing(base.raw(os.path.join(base.local(), 'machine.db'), 3)) as db:
        there = one(db, "SELECT 1 FROM sqlite_master WHERE name = 'uses'")
        return rows(db, text, *args) if there else []      # nobody ever claimed anything


def me_as(db, agent):
    return agent['session'] or '%s %d' % (base.get(db, 'root'), agent['id'])


def key(word):
    """One thing has one name, however it is typed."""
    word = re.sub('[\\s"\'`‘’“”「」『』=]', '', unicodedata.normalize('NFKC', word))      # ：（） too
    kind, _, name = word.partition(':')
    if kind == '应用':
        name = re.sub(r'\.app$', '', os.path.basename(name.rstrip('/')), flags=re.I)
    return (kind + (':' + name if name else '')).upper()


def find(word, sims, provider):
    """(thing, name). An unknown name is refused: a typing mistake would look as if it was free."""
    if OTHER.match(key(word)):
        return key(word), word
    fits = [d for d in sims.values() if word.upper() == d['udid'].upper() or word == d['name']]
    if len(fits) != 1:
        raise Stop(('叫「%s」的模拟器不止一个，写编号：' if fits else '没有叫「%s」的模拟器。别的写成：真机:名字、应用:名字、编译')
                   % word + '、'.join(d['udid'] for d in fits))
    owner = [p.strip().lower() for p in fits[0]['name'].split(' - ')[1:]]
    if owner and provider not in owner:
        raise Stop('「%s」是别家的，用你自己的（名字是「型号 - 你是哪家」）' % fits[0]['name'])
    return fits[0]['udid'], fits[0]['name']


def runs(use, running, phones=None):
    """Whether a program has it in its command line. A phone has to be named as a device there: many
    a one is just called iPhone. By its number it may be any: not while others are claimed."""
    kind, _, name = key(use['thing']).partition(':')      # a build has no name to look for
    names = ['/%s.APP/' % name if kind == '应用' else name or kind] + (
        [key(use['name'])] if SIM.match(kind) else [])
    if kind == '真机':
        mine = '\n'.join(p for p in re.split(r'\n|\s(?=--?[A-Za-z])', running)
                         if 'Simulator' not in p)      # one command may test on both
        if re.search(r'(name|device)[ =]\W?%s(?!\w)' % re.escape(name), mine, re.I) or (
                not phones and re.search('devicectl .*-(-device|d)[ =][0-9A-Fa-f]{8}-', running)):
            return True
        running, names = mine, [x + name for x in ('NAME', 'DEVICE') if name[1:]] + [
            x + '00008' for x in ('ID', 'DEVICE', '-D', '-U', '-I') if not phones]
    return any(n in key(running) for n in names)


def over(use, running):
    """Its time was up long ago and no program works with it any more."""
    late = now() >= max(use['until'], base.woke()) + WAIT
    return late and running != '' and not runs(use, running)


def claim(db, agent, words, why, minutes, asked=False, at=None):
    """All of them or none. Raises Stop with the reason, or returns what to tell the agent."""
    if not 0 < minutes <= LONGEST:
        raise Stop('一次最多 %d 分钟，不够到时再领' % LONGEST)
    who, root = me_as(db, agent), base.get(db, 'root')
    with closing(shared()) as all_:      # first: a sandbox may not ask about simulators either
        sims = simulators() if any(not OTHER.match(key(w)) for w in words) else {}
        want = dict(find(w, sims, agent['provider']) for w in words)
        # ' ': the user knows that it is no work
        running = ' ' if asked else working() if any(':' in t for t in want) or one(
            all_, 'SELECT 1 FROM uses WHERE until < ?', now()) else ''
        a = one(db, 'SELECT * FROM agents WHERE id = ?', agent['id'])      # as it is after all that
        if a['left_at'] or a['successor'] or mail.paused(db, a) or quota.until(db, a):
            raise Stop('用户叫停了，额度到线了，或你已经交班：没领。能接着做了，要用再领。')
        with tx(all_):
            every = rows(all_, 'SELECT * FROM uses')      # an older version may have a thing twice
            uses = {key(u['thing']): u for u in every}
            if '编译' in want:      # its own place again, or an unused one, or an old one
                free = sorted((uses[n]['who'] != who if n in uses else .5, n) for n in (
                    '编译%d' % i for i in range(1, BUILDS + 1)) if n not in uses
                              or uses[n]['who'] == who or over(uses[n], running))
                if not free:
                    raise Stop('已经有 %d 个大型编译在跑，等一个完了再来' % BUILDS)
                want[free[0][1]] = want.pop('编译')
            lost = [u for u in every if key(u['thing']) in want and u['who'] != who]
            busy = ['%s：%s 在用（%s，%s）%s' % (u['name'], u['agent'], os.path.basename(u['root']), left(
                u), '。用户同意也还不行：请用户叫它放掉' * asked if now() < max(u['until'], base.woke()) + WAIT
                    else '。像是还有程序在用：用户说可以再加 --user-ok') for u in lost if not over(u, running)]
            phones = [u for u in every if u['thing'][:3] == '真机:' and key(u['thing']) not in want
                      and now() < max(u['until'], base.woke()) + WAIT]
            busy += ['%s：%s，但没人登记，可能是没用 ForgeBand 的聊天开的：用户说可以再加 --user-ok' % (
                n, '开着' if is_on(sims, t) else '像是还有程序在用') for t, n in want.items()
                     if t not in uses and not asked and (is_on(sims, t) or ':' in t and runs(
                         {'thing': t, 'name': n}, running, phones))]
            if busy:
                raise Stop('没领到，一个都没领：\n' + '\n'.join(busy) + '\n先做别的，别自己当它空着。')
            all_.executemany('DELETE FROM uses WHERE thing = ?', [(u['thing'],) for u in lost])
            for thing, name in want.items():
                all_.execute('INSERT OR REPLACE INTO uses SELECT ?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8'
                             ' WHERE NOT EXISTS (SELECT 1 FROM uses WHERE thing = ?1 AND who = ?3'
                             ' AND since > ?8)', (      # not if it asked once more since then
                    thing, name, who, agent['name'], root, why, now() + minutes * 60, at or now()))
    for u in lost:
        said = '%s 过了时间，已经归 %s（%s）用了：别再用它，也别关它，要用重新领（现在占着哪些只看状态行）' % (
            u['name'], agent['name'], os.path.basename(root))
        with suppress(OSError, sqlite3.Error, Stop), closing(base.open_box(u['root'], wait=3)) as d:
            old = people.taken(d, u['agent'])
            if old:
                with tx(d):
                    mail.post(d, None, [people.heir(d, old)], 'info', said)
    rule = base.read(os.path.join(base.local(), 'device-rules')).strip()
    names = '、'.join(n if t == n else n + ' ' + t for t, n in want.items())
    more = [u['name'] for u in phones if u['who'] != who and '真机:' in ' '.join(want)]
    return '领到了，用到 %s：%s\n状态行里还写着占着它才算。用完先关掉你开的，再 band device release；不够就再领一次。%s' % (
        base.clock(now() + minutes * 60), names, '\n用之前先看规矩：' + rule if rule else '') + (
        '\n别人占着的真机：%s。要是同一台，就放掉别用' % '、'.join(more) if more else '')


def release(db, agent, words, leave_on=False, here=False, at=None):
    with closing(shared()) as all_:
        words, uses = [key(w) for w in words], held(db, agent, here)
        mine = [u for u in uses if u['since'] <= (at or now()) and (      # not what it took since
            not words or key(u['thing']) in words or key(u['name']) in words)]
        if uses and not mine:
            raise Stop('没放掉，你占着的是：' + '、'.join(u['name'] for u in uses))
        sims = simulators() if not leave_on and any(SIM.match(u['thing']) for u in mine) else {}
        on = [u['thing'] for u in mine if is_on(sims, u['thing'])]
        if on:
            raise Stop('还开着，先关掉再放，不然别人领不到：\n%s\n不是你开的、不该你关，就加 --leave-on'
                       % '\n'.join('xcrun simctl shutdown ' + x for x in on))
        mine = [u for u in mine if all_.execute('DELETE FROM uses WHERE (thing, who, root, since)'
                ' = (:thing, :who, :root, :since)', dict(u)).rowcount]      # if nothing changed it
    return '放掉了：' + '、'.join(u['name'] for u in mine) if mine else '没有可放的，占着哪些看状态行'


def inherit(db, agent, old, at=None):
    """Whoever takes over a chat goes on with what it used in this project."""
    old = one(db, 'SELECT * FROM agents WHERE id = ? AND successor = ?', old, agent['id'])
    agent = one(db, 'SELECT * FROM agents WHERE id = ?', people.heir(db, old['id']))      # by now
    with closing(shared()) as all_:
        moved = all_.execute('UPDATE uses SET who = ?, agent = ?, since = ? WHERE who = ? AND'
                             ' root = ?', (me_as(db, agent), agent['name'], at or now(),
                                           me_as(db, old), base.get(db, 'root'))).rowcount
    return release(db, agent, [], True, True) if agent['left_at'] or quota.until(db, agent) else (
        '它占着的设备也归你了，看状态行。先看它起的程序还在不在上面跑' if moved else '它占着的设备已经放掉了，要用就领')


def let_go(db, agent, here=False):
    """The agent stops for a long time: nobody should wait for what it no longer uses."""
    if held(db, agent, here):
        return do(db, agent, 'release', [], True, here) + '\n是你开的现在就关掉，不然别的聊天要用户同意才领得到。'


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
    return '还有 %s' % base.ago(s) if s > 0 else '过期 %s 了' % base.ago(-s)


def listed():
    """Every use on this computer, for people and for the dashboard."""
    return [dict(u, left=left(u), late=u['until'] < now()) for u in seen(
        'SELECT name, agent, root AS path, why, until FROM uses ORDER BY name')]


# ---- a sandbox may neither write what is shared nor ask about simulators: somebody outside does

DO = {'claim': claim, 'release': release, 'inherit': inherit}      # and nothing else


def do(db, agent, what, *args):
    try:
        if serve(db, '-%d' % agent['id']):      # what it asked before comes first
            raise BlockingIOError      # somebody is at it: then this has to wait as well
        return DO[what](db, agent, *args)
    except (OSError, sqlite3.OperationalError):      # a damaged file is another error
        with tx(db):
            base.put(db, 'device-%.3f-%d' % (now(), agent['id']), json.dumps([what, args]))
    how = '已经托外面的代办，几分钟没回信就' if mail.reachable(db, agent) else '现在也没人能代办：'
    return '现在办不了，%s请用户打开面板 %s panel 。%s' % (how, mail.command(), '没说领到了就别动它。' * (what == 'claim'))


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
            gone, kind = not agent or agent['left_at'] or agent['successor'], 'ask'
            try:
                what, args = json.loads(r['value'])
                said = DO[what](db, agent, *args, at=float(at))
                kind = 'ask' if what == 'claim' else 'info'
            except Stop as e:
                said = str(e)
            except (KeyError, TypeError, ValueError, AttributeError, sqlite3.InterfaceError):
                said = '这个请求看不懂，没办。要用就再领一次。'      # and the next ones go on
            with tx(db):
                db.execute('DELETE FROM meta WHERE key = ?', (r['key'],))
                if not gone:
                    mail.post(db, None, [agent['id']], kind, '你要的设备：' + (
                        said.encode('utf-8', 'replace').decode()))
    return one(db, waiting)
