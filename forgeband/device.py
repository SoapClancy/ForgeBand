"""What several projects on this computer share: simulators, real devices, apps, heavy builds.

Whoever wants to use one writes it down first, where every project can see it. Nothing here ever
starts, stops or changes a device."""
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing, suppress

from . import base, mail
from .base import Stop, now, one, rows, tx

WAIT = 600       # after its time is up, a use is respected this much longer
BUILDS = 3       # heavy builds at the same time
LONGEST = 240    # minutes for one claim, or a forgotten one keeps everybody away
OTHER = re.compile('(真机|应用):.|编译$')      # nobody can look these up: they go by their name
TABLE = ('CREATE TABLE IF NOT EXISTS uses (thing TEXT PRIMARY KEY, name TEXT, who TEXT, agent TEXT,'
         ' root TEXT, why TEXT, until REAL)')


def output(*command):
    try:
        out = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, timeout=60).stdout
        return out.decode('utf-8', 'replace')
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
    """What runs on this computer, without the simulators themselves and what is open in them."""
    return '\n'.join(p for p in output('ps', '-axww', '-o', 'args=').split('\n')
                     if 'CoreSimulator/Devices/' not in p and 'device claim' not in p)


def is_on(sims, thing):
    return sims.get(thing, {}).get('state', 'Shutdown') != 'Shutdown'


def shared():
    db = base.machine()
    db.execute(TABLE)
    return db


def seen(text, *args):
    """Reading is also allowed in a sandbox."""
    with closing(base.raw(os.path.join(base.local(), 'machine.db'), 3)) as db:
        try:
            return rows(db, text, *args)
        except sqlite3.OperationalError as e:
            if 'no such table' in str(e):      # nobody ever claimed anything
                return []
            raise


def me_as(db, agent):
    return agent['session'] or '%s %s' % (base.get(db, 'root'), agent['name'])


def find(word, sims, provider):
    """(thing, name) of what somebody asks for. An unknown name is refused, not registered: a typing
    mistake would look as if the device was free."""
    if OTHER.match(word):
        return word, word
    fits = [d for d in sims.values() if word.upper() == d['udid'].upper() or word == d['name']]
    if len(fits) != 1:
        raise Stop('有 %d 个模拟器叫「%s」，写编号：%s' % (len(fits), word, '、'.join(
            d['udid'] for d in fits)) if fits else
            '没有叫「%s」的模拟器。别的写成：真机:名字、应用:名字、编译' % word)
    owner = [p.strip().lower() for p in fits[0]['name'].split(' - ')[1:]]
    if owner and provider not in owner:
        raise Stop('「%s」是别家的，用你自己的（名字是「型号 - 你是哪家」）' % fits[0]['name'])
    return fits[0]['udid'], fits[0]['name']


def over(use, running):
    """Its time was up long ago and no program works with it any more."""
    return now() >= use['until'] + WAIT and running != '' and use['thing'] not in running


def claim(db, agent, words, why, minutes, asked=False):
    """All of them or none. Raises Stop with the reason, or returns what to tell the agent."""
    if not 0 < minutes <= LONGEST:
        raise Stop('一次最多 %d 分钟，不够到时再领' % LONGEST)
    who, root, words = me_as(db, agent), base.get(db, 'root'), [w.replace('：', ':') for w in words]
    sims = simulators() if any(not OTHER.match(w) for w in words) else {}
    with closing(shared()) as all_:
        want = dict(find(w, sims, agent['provider']) for w in words)
        old = rows(all_, 'SELECT * FROM uses')
        running = working() if any(now() > u['until'] for u in old) else ''
        with tx(all_):
            if '编译' in want:
                mine = [u['thing'] for u in rows(all_, "SELECT * FROM uses WHERE name = '编译'"
                                                       ' AND who = ?', who)]
                free = [n for n in ('编译%d' % i for i in range(1, BUILDS + 1)) if not (
                    lambda u: u and not over(u, running))(one(
                        all_, 'SELECT * FROM uses WHERE thing = ?', n))]
                if not mine + free:
                    raise Stop('已经有 %d 个大型编译在跑，等一个完了再来' % BUILDS)
                want[(mine + free)[0]] = want.pop('编译')
            busy = []
            for thing, name in want.items():
                u = one(all_, 'SELECT * FROM uses WHERE thing = ?', thing)
                if u and u['who'] != who and not over(u, running):
                    busy.append('%s：%s 在用（%s，%s）' % (
                        name, u['agent'], os.path.basename(u['root']), left(u)))
                elif not u and not asked and is_on(sims, thing):
                    busy.append('%s：开着，但没人登记，可能有没用 ForgeBand 的聊天在用。先问用户，'
                                '用户说可以再加 --user-ok' % name)
            if busy:
                raise Stop('没领到，一个都没领：\n' + '\n'.join(busy) + '\n先做别的，别自己当它空着。')
            for thing, name in want.items():
                all_.execute('INSERT OR REPLACE INTO uses VALUES (?, ?, ?, ?, ?, ?, ?)', (
                    thing, name, who, agent['name'], root, why, now() + minutes * 60))
    rule = base.read(os.path.join(base.local(), 'device-rules')).strip()
    return '领到了，用到 %s：%s\n用完先关掉你开的，再 band device release；不够就再领一次。%s' % (
        base.clock(now() + minutes * 60), '、'.join('%s %s' % (n, '' if t == n else t)
                                                  for t, n in want.items()).strip(),
        '\n用之前先看规矩：' + rule if rule else '')


def release(db, agent, words, leave_on=False):
    who, out = me_as(db, agent), []
    with closing(shared()) as all_:
        mine = [u for u in rows(all_, 'SELECT * FROM uses WHERE who = ?', who)
                if not words or u['thing'] in words or u['name'] in words]
        sims = simulators() if any(re.match(r'[0-9A-F-]{36}$', u['thing']) for u in mine) else {}
        on = [u for u in mine if is_on(sims, u['thing'])]
        if on and not leave_on:
            raise Stop('还开着，先关掉再放，不然别人领不到：\n%s\n不是你开的、不该你关，就加 --leave-on'
                       % '\n'.join('xcrun simctl shutdown %s' % u['thing'] for u in on))
        for u in mine:
            all_.execute('DELETE FROM uses WHERE thing = ? AND who = ?', (u['thing'], who))
            out.append(u['name'] + ('（还开着）' if u in on else ''))
    return '放掉了：' + '、'.join(out) if out else '你没有占着什么'


def let_go(db, agent):
    """The agent stops for a long time: nobody should wait for what it no longer uses."""
    with suppress(OSError, sqlite3.Error, Stop):
        if held(db, agent):
            return release(db, agent, [], leave_on=True) + '。是你开的就先关掉'


def held(db, agent):
    with suppress(OSError, sqlite3.Error):
        return seen('SELECT * FROM uses WHERE who = ? ORDER BY until', me_as(db, agent))
    return []


def left(u):
    s = u['until'] - now()
    return '还有 %s' % base.ago(s) if s > 0 else '过期 %s 了' % base.ago(-s)


def listed():
    """Every use on this computer, for people and for the dashboard."""
    return [{'name': u['name'], 'agent': u['agent'], 'path': u['root'], 'why': u['why'],
             'left': left(u), 'late': u['until'] < now()}
            for u in seen('SELECT * FROM uses ORDER BY name')]


# ---- a sandbox may neither write what is shared nor ask about simulators: somebody outside does

def ask(db, agent, what):
    with tx(db):
        base.put(db, 'device-%.3f-%d' % (now(), agent['id']), json.dumps(what))
    return '沙盒里领不了，已经托外面的代办，结果写信给你。没收到「领到了」之前别动它。' if mail.reachable(
        db, agent) else '沙盒里领不了，现在也没人能代办：请用户打开面板。没收到「领到了」之前别动它。'


def serve(db):
    for r in rows(db, "SELECT * FROM meta WHERE key LIKE 'device-%' ORDER BY key"):
        with suppress(OSError, sqlite3.Error):
            shared().close()      # or it cannot be done here either: leave it to others
            if not db.execute('DELETE FROM meta WHERE key = ? AND value = ?', tuple(r)).rowcount:
                continue
            agent, what = one(db, 'SELECT * FROM agents WHERE id = ?',
                              r['key'].split('-')[2]), json.loads(r['value'])
            try:
                said = claim(db, agent, *what['claim']) if 'claim' in what else release(
                    db, agent, *what['release'])
            except Stop as e:
                said = str(e)
            with tx(db):
                mail.post(db, None, [agent['id']], 'ask', '你要的设备：' + said)
