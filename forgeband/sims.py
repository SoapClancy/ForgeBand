"""What goes on on the simulators of this computer: who uses them, since when nothing moved, and how
much work they are. It only looks, and what it cannot see is unknown: never the same as unused."""
import collections
import ctypes
import json
import os
import re
import struct
import subprocess
import time

from . import base
from .base import ago, clock, now, tr

QUIET = 7200      # nothing moved for this long: the user is asked if it was forgotten
TEST = re.compile(r'(/.*?/)?xcodebuild\s(.*?(?<!-scheme)\s)?test(-without-building)?(\s|$)')
# what may follow the name of a simulator there: the quotes are gone, and a test may come last
AFTER = r'(?=,|\s*$|\s+(-\w|\w+=|(clean|build|analyze|archive|install|docbuild|test)[\w-]*(\s|$)))'
Program = collections.namedtuple('Program', 'parent since args')
LIB = ctypes.CDLL(None)


def output(*command, timeout=30):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout, encoding='utf-8',
                              errors='replace').stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def listed(timeout=30):
    """({number: simulator}, [{phone, watch}]), or None if nobody answers, or only half of it."""
    try:
        d = json.loads(output(os.environ.get('BAND_XCRUN') or 'xcrun', 'simctl', 'list', '-j',
                              timeout=timeout))
        kinds = {t['identifier']: t['name'] for t in d.get('devicetypes', ())}
        return ({s['udid']: {'kind': kinds.get(s.get('deviceTypeIdentifier'), ''),
                             'udid': s['udid'], 'name': s['name'], 'on': s['state'] != 'Shutdown',
                             'system': kind.split('.')[-1].replace('-', ' ', 1).replace('-', '.')}
                 for kind, some in d['devices'].items() for s in some
                 if s.get('isAvailable', True)},      # its system is gone: nobody can open it
                [{p['phone']['udid'], p['watch']['udid']} for p in d['pairs'].values()])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def programs():
    """{number: Program}. Empty if this process may not look, as in a sandbox."""
    out, t = {}, now()
    for line in output('ps', '-axww', '-o', 'pid=,ppid=,etime=,args=', timeout=10).split('\n'):
        m = re.match(r'\s*(\d+)\s+(\d+)\s+(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)\s(.*)', line)
        if m:
            days, hours, minutes, seconds = (int(x or 0) for x in m.groups()[2:6])
            age = ((days * 24 + hours) * 60 + minutes) * 60 + seconds
            out[int(m[1])] = Program(int(m[2]), t - age, m[7])
    return out


def tests(sims, running):
    """{number of xcodebuild: simulators} of the tests that run. A build alone uses none."""
    out, names = {}, collections.Counter(s['name'] for s in sims.values() if s['on'])
    for pid, p in running.items():
        if TEST.match(p.args):
            out[pid] = {u.upper() for u in re.findall('id=([0-9A-Fa-f-]{36})', p.args)} | {
                u for u, s in sims.items() if s['on'] and names[s['name']] == 1 and re.search(
                    'name=' + re.escape(s['name']) + AFTER, p.args)}
    return out


def inside(running):
    """{simulator: (its first program, its folder, {program: app})}. An app of the system is None:
    those start when they like."""
    begins = re.compile(r'launchd_sim (.*?/Devices/([0-9A-F-]{36})/data)/')
    first = {i: begins.match(p.args) for i, p in running.items() if begins.match(p.args)}
    out = {m[2]: (pid, m[1], {}) for pid, m in first.items()}
    for pid, p in running.items():
        if p.parent in first:
            app = re.search(r'/Bundle/Application/[^/]+/([^/]+)\.app/', p.args)
            out[first[p.parent][2]][2][pid] = app and app[1]
    return out


def moved(found, running):
    """{simulator: when something last happened there}: it came up, got an app, started one, or a
    test runs. What one of a pair does counts for both. Who is missing here, nobody can tell."""
    (sims, pairs), out = found or ({}, []), {}
    for u, (pid, folder, apps) in inside(running).items():
        out[u] = max([running[pid].since] + [running[a].since for a, app in apps.items() if app])
        try:      # this folder changes with every app that is installed or removed
            app = os.stat(os.path.join(folder, 'Containers/Bundle/Application')).st_mtime
            out[u] = max(out[u], min(app, now()))
        except OSError:
            pass
    out.update((u, now()) for used in tests(sims, running).values() for u in used)
    for pair in pairs:
        if pair & set(out):
            out.update(dict.fromkeys(pair, max(out[u] for u in pair if u in out)))
    return out


def opened(found, running):
    """{simulator: since when it is up, or a test of now has been waiting for it}. If only the other
    one of its pair is up, that one counts."""
    (some, pairs), out = found or ({}, []), {}
    waits = [(running[pid].since, x) for pid, x in tests(some, running).items()]
    up = {u: running[pid].since for u, (pid, _, _) in inside(running).items()}
    for u in some:
        near = {u}.union(*(p for p in pairs if u in p))
        at = [up[o] for o in ({u} if u in up else near) if o in up]
        out[u] = min([max(at, default=0)] + [t for t, x in waits if x & near])
    return out


def unsure(found, running, some):
    """Those of `some` that may be in use with no sign of it: a list is missing, or half of it."""
    (sims, pairs), there = found or ({}, []), inside(running)
    dark = {u for u, s in sims.items() if s['on'] and u not in there}
    dark |= {u for p in pairs if p & dark for u in p}
    return {u for u in some if not found or not running or u in dark}


# ---- who, and how much

def project(path):
    """The main folder of the Git project a path belongs to, however deep, or None."""
    while path != os.path.dirname(path):
        git = os.path.join(path, '.git')
        if os.path.isdir(git):
            return path
        if os.path.isfile(git):
            real = os.path.join(path, base.read(git).partition('gitdir:')[2].strip())
            return os.path.normpath(real).split('/.git/')[0]
        path = os.path.dirname(path)


def origin(pid, running, vendors):
    """(project, vendor) of whoever started this test. None stands for unknown."""
    here = output('lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn', timeout=5)
    here = re.search(r'\nn(/.*)', here)
    named = re.search(r'-(?:project|workspace)\s+(.+?\.xc(?:odeproj|workspace))', running[pid].args)
    home = project(os.path.join(here[1], named[1] if named else '')) if here else None
    while pid in running:
        path = ctypes.create_string_buffer(4096)
        LIB.proc_pidpath(pid, path, 4096)
        path = path.value.decode('utf-8', 'replace').replace(os.path.expanduser('~'), '').lower()
        for v in vendors:
            if v in path:
                return home, v
        pid = running[pid].parent
    return home, None


def used(pid):
    """[ticks of the processors, bytes] of a program, as the system counts them. To add up what `ps`
    calls memory would count ten times what all of them share."""
    b = ctypes.create_string_buffer(256)
    if LIB.proc_pid_rusage(pid, 0, b):
        return 0, 0
    return sum(struct.unpack_from('QQ', b, 16)), struct.unpack_from('Q', b, 72)[0]


def number(name):
    out, size = ctypes.create_string_buffer(8), ctypes.c_size_t(8)
    LIB.sysctlbyname(name, out, ctypes.byref(size), None, 0)
    return int.from_bytes(out.raw[:size.value], 'little')


before = {}


def load(running):
    """({simulator: (percent of all processors since the last look, bytes)}, the whole computer)."""
    before.setdefault('host', LIB.mach_host_self())
    clocks, base_, n = (ctypes.c_uint * 4)(), (ctypes.c_uint * 2)(), ctypes.c_uint(4)
    LIB.host_statistics(before['host'], 3, clocks, ctypes.byref(n))      # user, system, idle, nice
    LIB.mach_timebase_info(base_)
    each = {u: {a: used(a) for a in [pid, *some]} for u, (pid, _, some) in inside(running).items()}
    old, t, cores = dict(before), time.monotonic(), os.cpu_count() or 1
    before.update(t=t, clocks=list(clocks), ticks={
        a: x[0] for some in each.values() for a, x in some.items()})
    if 't' not in old or t - old['t'] > 60:      # not what it was in all the time nobody looked
        time.sleep(.5)
        return load(running)
    spent = [(b - a) % 2 ** 32 for a, b in zip(old['clocks'], clocks)]
    share = base_[0] / base_[1] / 1e7 / max(.1, t - old['t']) / cores
    each = {u: (sum(x[0] - old['ticks'].get(a, x[0]) for a, x in some.items()) * share,
                sum(x[1] for x in some.values())) for u, some in each.items()}
    return each, {'cpu': 100 - 100 * spent[2] / max(1, sum(spent)),
                  'memory': 100 - number(b'kern.memorystatus_level'),
                  'bytes': number(b'hw.memsize'), 'busy': os.getloadavg()[0] > 2 * cores}


def look(vendors, weigh):
    found, running = listed(10), programs()
    return {'found': found, 'running': running, 'moved': moved(found, running),
            'from': {pid: origin(pid, running, vendors) for pid in tests({}, running)},
            'load': load(running) if weigh and running else ({}, None)}


# ---- in words, from nothing but what was seen

NEXT = {'free': '别的 AI 可以接手', 'works': '它还在干活，别的 AI 要用得先等它放掉',
        'runs': '上面还有程序在跑，先不让别人接手', 'unknown': '查不到还有没有在用，先不让别人接手'}


def who(seen, group, mine):
    """(what is known of its users, for people; the projects that use it now; if a test runs)."""
    held, words, roots = [c for c in mine if c['next'] == 'theirs'], [], set()
    called = seen.get('called', os.path.basename)
    for c in mine:
        words.append((tr('%s（%s）登记着：%s') if c in held else tr('%s（%s）登记过，到点没续。%s')) % (
            c['agent'], called(c['path']), c['why'] if c in held else tr(NEXT[c['next']])))
        roots |= {c['path']} if c in held else set()
    sims, running = (seen['found'] or ({},))[0], seen['running']
    some = [pid for pid, used_ in tests(sims, running).items() if used_ & set(group)]
    for pid in some:
        home, vendor = seen['from'].get(pid, (None, None))
        words.append(tr('%s在跑测试，%s了%s') % (called(home) + ' ' if home else tr('有人'), ago(
            now() - running[pid].since), tr('，%s 开的') % vendor if vendor else ''))
        # a team may sit above or below the folder of its tests: that is still one project
        if home and not any(os.path.commonpath([home, r]) in (home, r) for r in roots):
            roots.add(home)
    return words, roots, bool(some)


def one(seen, group, claims):
    """One simulator, or a pair: a word for the mark, some for people, and what they go by."""
    sims, there = (seen['found'] or ({},))[0], inside(seen['running'])
    kinds, systems = (sorted({sims[u].get(x) or '' for u in group if u in sims} - {''})
                      for x in ('kind', 'system'))
    names = [(sims.get(u) or claims[u])['name'] for u in group]
    live = [u for u in group if u in sims and sims[u]['on']]
    last = max((seen['moved'][u] for u in group if u in seen['moved']), default=None)
    mine = {(c['agent'], c['path']): c for c in (claims.get(u) for u in group) if c}.values()
    words, roots, tested = who(seen, group, mine)
    if not seen['found'] or not seen['running']:
        mood, state = 'lost', tr('不知道有没有人在用')
    elif tested or any(c['next'] == 'theirs' for c in mine):
        mood, state = ('busy', tr('在用')) if live else ('open', tr('登记着，还没开'))
    elif not live:
        mood, state = 'off', tr('关着')
    elif unsure(seen['found'], seen['running'], group):
        mood, state = 'lost', tr('不知道有没有人在用')
    elif now() - last < QUIET:
        mood, state = 'idle', tr('可能在用，%s 还有动静') % clock(last)
    else:
        mood, state = 'wait', tr('%s没动静了') % ago(now() - last)
    short = [n.split(' - ', 1) for n in names]      # of a pair only the devices differ, mostly
    if len(names) > 1 and len({tuple(s[1:]) for s in short}) == 1:
        names = [' - '.join([tr(' ＋ ').join(s[0] for s in short)] + short[0][1:])]
    each = [seen['load'][0].get(u, (0, 0)) for u in live]
    apps = sorted({a for u in group if u in there for a in there[u][2].values() if a})
    return {'name': tr(' ＋ ').join(names), 'mood': mood, 'state': state, 'on': len(live),
            'words': words + [tr('没登记')] * bool(live and not mine),
            'by': [c['agent'] for c in mine],
            'cpu': sum(x[0] for x in each), 'bytes': sum(x[1] for x in each),
            'crash': sorted(map(seen.get('called', os.path.basename), roots)) * (len(roots) > 1),
            'facts': [[tr('编号'), group], [tr('机型'), kinds], [tr('系统'), systems],
                      [tr('开着的应用'), apps],
                      [tr('上次有动静'), [clock(last)] if last else []]]}


def judge(seen, uses):
    """All that people and agents get to see, in words. `uses` are the claims of simulators."""
    (sims, pairs), claims, groups = seen['found'] or ({}, []), {u['thing']: u for u in uses}, []
    name = {**{u: c['name'] for u, c in claims.items()}, **{u: s['name'] for u, s in sims.items()}}
    for u in sorted(set(claims) | {u for u in sims if sims[u]['on']}, key=lambda u: (
            'Watch' in name[u], name[u])):
        near = [g for g in groups if any(u in p and p & set(g) for p in pairs)]
        near[0].append(u) if near else groups.append([u])
    out = [one(seen, g, claims) for g in groups]
    quiet, (each, whole) = sum(d['on'] for d in out if d['mood'] == 'wait'), seen['load']
    needs = [tr('%s 上撞车了：%s 都在用') % (d['name'], tr(' 和 ').join(d['crash']))
             for d in out if d['crash']]
    return {'devices': out, 'ok': bool(sims and seen['running']), 'needs': needs + [
        tr('%d 台模拟器两小时没动静，是不是忘了关') % quiet] * bool(quiet), 'off': sorted(
            [s.get('kind') or '', s['name']] for u, s in sims.items() if not any(
                u in g for g in groups)),
            'all': whole and dict(whole, sims=[sum(x[i] for x in each.values()) for i in (0, 1)])}
