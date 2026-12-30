"""The dashboard: one page on this computer for all projects. The databases decide, not this."""
import base64
import collections
import contextlib
import fcntl
import functools
import glob
import hashlib
import html
import http.client
import http.server
import json
import os
import plistlib
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse

from . import base, board, device, mail, people, quota, spent, view, waiting, work
from .adapters import _notice, _prices
from .base import Stop, ago, now, one, rows, tr, tx

PORT = 4717
NAMES = 'forgeband.localhost', '127.0.0.1', 'localhost'      # all of them are this computer
KEY, RUN = secrets.token_urlsafe(24), secrets.token_hex(8)      # a page of an older RUN reloads


def copy(code):
    """Which copy of the tool lies there: `git pull` changes the program, not its folder."""
    code, sums = os.path.realpath(code), hashlib.sha256()
    for path in sorted(glob.glob(glob.escape(code) + '/forgeband/**/*.py', recursive=True)):
        with open(path, 'rb') as f:
            sums.update(f.read())
    return '%s (%s)' % (code, sums.hexdigest()[:12])


COPY, LOOK = copy(base.CODE), 10      # what runs; how often it looks whether that is still so


@functools.lru_cache(maxsize=300)
def about(kind, session, slot):
    """What the vendor's files say about a chat. Read once per slot of 20 seconds."""
    return people.adapter({'adapter': kind}).ask('about', session.split(':', 1)[1])


def names(roots):
    """The folder's name, with as much of the path before it as tells it from the others."""
    def tail(root, n):
        return root.split(os.sep)[-n:]
    out = {}
    for root in roots:
        n = 1
        while any(o != root and tail(o, n) == tail(root, n) for o in roots):
            n += 1
        out[root] = os.sep.join(tail(root, n))
    return out


def title(db, name):
    """What the user calls the project on this page. Everywhere else it goes by its folder."""
    return base.get(db, 'title') or name


def mood(v):
    """One word for the mark, a few for the user. Where nobody can tell, it says so."""
    if v['paused']:
        return {True: ('busy', tr('还没停，要等它做完这一步')), False: ('off', tr('已停下'))}.get(
            v['busy'], ('lost', tr('不确定停没停')))
    if v['held']:
        return 'wait', tr('额度用完，预计 %s 回来') % base.clock(v['held'])
    if v['lies']:
        return 'bad', tr('叫过了，它的应用还没取信')
    if v['waiting']:
        return 'wait', tr('在等：') + view.short(v['waiting'], 90)
    if v['busy']:
        return 'busy', tr('在干活')
    if v['fresh'] and v['quiet'] >= people.IDLE and (v['doing'] or v['owes'] or v['unread']):
        return 'wait', v['fresh']
    if v['busy'] is None:
        return 'bad' if v['stuck'] else 'lost', tr('说不准，%s没动静') % ago(now() - v['since'])
    if v['doing'] or v['owes']:
        return 'bad' if v['stuck'] else 'off', tr('歇着，任务做到一半') if v['doing'] else tr('歇着，还有消息没处理完')
    return 'idle', tr('空闲') + ('' if v['alone'] else tr('，没在收信') if not v['reach'] else
                           tr('，叫得醒') if v['proven'] else tr('，还没试过叫醒'))


@functools.lru_cache(maxsize=100)
def taken(root, task, slot):
    """What a task took so far. Reads the chats of all who were at it, so once per minute."""
    with contextlib.closing(base.open_box(root, wait=3)) as db:
        names = {a['id']: (a['name'], a['provider']) for a in rows(db, 'SELECT * FROM agents')}
        return [dict(spent.priced(r), **dict(zip(('who', 'provider'), names[r['agent']])))
                for r in spent.of(db, task)]


@functools.lru_cache(maxsize=300)
def landed(root, version, slot):
    """Is it in the main branch, here or as last fetched? Looked up once per slot of a minute."""
    refs = ['refs/%s/%s' % (a, b) for b in ('main', 'master') for a in ('heads', 'remotes/origin')]
    ask = ['for-each-ref', '--format=%(refname)'] + refs
    with contextlib.suppress(Stop):
        bad, inside = work.git(root, *ask, '--contains', version)
        name = (inside or work.git(root, *ask)[1]).split('\n')[0].split('/')[-1]
        return (tr('这个版本已进 %s') if inside else tr('这个版本还没进 %s')) % name \
            if name and not bad else ''


def merged(db, root, i):
    c = one(db, "SELECT version FROM candidates JOIN tasks t ON t.id = task WHERE task = ? AND"
                " t.state = 'closed' AND version IS NOT NULL ORDER BY candidates.id DESC", i)
    return c and not base.far(root) and landed(root, c[0], now() // 60) or ''


STEPS = """
SELECT closed AS at, coalesce(owner, creator) AS who, id, title, state AS sign,
  summary AS body FROM tasks WHERE closed IS NOT NULL
UNION ALL SELECT c.created, c.author, t.id, t.title, 'delivered', c.note FROM candidates c
  JOIN tasks t ON t.id = c.task WHERE t.risk != 'low'
UNION ALL SELECT r.created, r.reviewer, t.id, t.title, r.verdict, r.body
  FROM reviews r JOIN candidates c ON c.id = r.candidate JOIN tasks t ON t.id = c.task"""


SIGNS = {'closed': '做完了', 'dropped': '不做了', 'delivered': '交付审查', 'ok': '审查通过',
         'change': '要求修改', 'took': '接了这个任务', 'note': '记了一笔'}


def stand(db, t, moods=None):
    """Where a task stands: a word for the mark, a few for the user, and whom it waits for."""
    if t['state'] == 'doing':
        what = work.aside(db, t)
        if what and not what[2]:
            return 'wait', tr('先放着，等%s') % what[0], []
        if moods is None:
            moods = {a['id']: mood(view.agent_view(db, a))[0] for a in people.team(db)}
        if moods.get(t['owner']) != 'busy':
            return 'off', tr('做到一半'), []
        return 'busy', tr('在做'), []
    if t['state'] != 'delivered':
        return 'open' if t['state'] == 'open' else 'ok', tr(work.STATE[t['state']]), []
    left, stuck = work.missing(db, t), work.blockers(db, t['id'])
    who = work.asked(db, t) or [people.name_of(db, w) for w in sorted(
        {work.confirmer(db, b) for b in stuck if b['state'] == 'fixed'} - {None})]
    for sign, mark, words in (('change', 'fix', tr('要修改')), ('parts', 'wait', tr('等子任务'))):
        if sign in left:
            return mark, words, []
    if any(b['state'] == 'open' for b in stuck):
        return 'fix', tr('有问题没解决'), []
    return ('ok', tr('审过了，等它自己收尾'), []) if not left else (
        'wait', tr('等 %s 审') % tr('、').join(who) if who else tr('还没人审'), who)


def job(db, t, moods=None):
    mark, words, waits = stand(db, t, moods)
    ripe = t['state'] == 'delivered' and mark == 'ok' and [
        dict(since=at, why=why and view.short(why, 200))
        for i, at, why in work.ripe(db, t['owner']) if i == t['id']]
    return {**(ripe[0] if ripe else {}),
            'id': t['id'], 'title': t['title'], 'parent': t['parent'], 'mood': mark,
            'owner': t['owner'] and people.name_of(db, t['owner']), 'stand': words, 'waits': waits}


def steps(db, more='', *args):
    return [dict(s, who=people.name_of(db, s['who']), what=tr(SIGNS[s['sign']])) for s in rows(
        db, 'SELECT * FROM (%s) %s' % (STEPS, more), *args)]


# a new wish is to do until it is done, whatever kind it was noted as
KEPT = {'等确认': "state = 'fixed'",      # in the order the page shows them
        '进行中': "state = 'open' AND %s" % work.RUNS,
        'TODO': "state = 'open' AND kind != 'decision' AND NOT %s" % work.RUNS,
        'Done': "state = 'closed' AND replaced_by IS NULL AND kind != 'decision' AND (kind !="
                " 'issue' OR id IN (SELECT item FROM says WHERE task))",
        'Requirements': "state != 'closed' AND kind = 'decision'"}


def waits(db, i):
    """Who is at it, or has yet to say that it is done."""
    t = i['state'] == 'fixed' and not i['by_user'] and work.doer(db, i['id'])
    if t and t['state'] in ('doing', 'delivered'):
        return tr('等任务 %d 审过') % t['id']
    if i['state'] == 'fixed':
        return tr('等你确认') if i['by_user'] else tr('等 %s 确认') % people.name_of(
            db, people.heir(db, i['raiser']))
    return i['state'] == 'open' and under_way(db, work.doer(db, i['id'])) or ''


def under_way(db, t):
    return '' if not t or t['state'] not in ('doing', 'delivered') else tr(
        '等审查') if t['state'] == 'delivered' else tr('%s 在做') % people.name_of(db, t['owner'])


def took(db, root):
    """For each noted item what the task that does it took so far, maybe for several at once. All
    in one go: the page asks every few seconds, however much was noted down."""
    does, sums = work.links(db), spent.brief(db, root)
    many = collections.Counter(does.values())
    return {n: dict(sums[t], items=many[t], by=t) for n, t in does.items() if t in sums}, sums


def kept(db, each, sums):
    """What was noted down, by how far it is. A task that none of it stands for has its own line."""
    sure, doing, _, done, _ = KEPT
    out = {name: [{'id': i['id'], 'title': i['title'], 'wait': waits(db, i),
                   'at': i['closed'] or i['created'], 'kind': work.label(work.KIND, i['kind']),
                   'mine': i['state'] == 'fixed' and bool(i['by_user']),
                   'took': each.get(i['id'])} for i in rows(
                       db, 'SELECT * FROM items WHERE %s ORDER BY closed DESC, id DESC' % which)]
           for name, which in KEPT.items()}
    there = {name: {r['took']['by'] for r in all_ if r['took']} for name, all_ in out.items()}
    over = there[sure] | there[done] | {r[0] for r in rows(
        db, "SELECT substr(key, 8) + 0 FROM meta WHERE key LIKE 'undone-%'")}
    for t in rows(db, 'SELECT * FROM tasks ORDER BY id DESC'):
        if t['id'] in sums and t['id'] not in (over if t['closed'] else there[doing]):
            out[done if t['closed'] else doing].append({
                'id': t['id'], 'title': t['title'], 'wait': under_way(db, t),
                'at': t['closed'] or t['claimed'],
                'took': sums[t['id']], 'task': True})
    out[done].sort(key=lambda r: -r['at'])
    return {tr(name): all_ for name, all_ in out.items()}


def noted(db, i):
    if not i:
        return None
    t, by = one(db, 'SELECT * FROM tasks WHERE id = ?', i['task']), work.doer(db, i['id'])
    wait = waits(db, i)
    return dict({k: i[k] for k in ('title', 'body', 'closed', 'state')}, at=i['created'], stand=(
        tr('已经被新的取代') if i['replaced_by'] else tr('做完了') if i['state'] == 'closed' else wait or (
            tr('定下来的，一直有效') if i['kind'] == 'decision' else tr('还没做'))), mood={
        'closed': 'note' if i['replaced_by'] else 'ok', 'fixed': 'wait'}.get(
            i['state'], 'busy' if wait else 'note'),
        user=bool(i['by_user']), kind=work.label(work.KIND, i['kind']), swaps=[[
            {'id': r['id'], 'title': r['title'], 'stand': ''} for r in rows(
                db, 'SELECT * FROM items WHERE %s = ?' % key, n)] for key, n in (
                    ('id', i['replaced_by']), ('replaced_by', i['id']))],
        who=people.name_of(db, i['raiser']), task=t and job(db, t), by=by and job(db, by),
        says=[
            {'who': people.name_of(db, s['agent']), 'at': s['created'], 'body': s['body']}
            for s in rows(db, 'SELECT * FROM says WHERE item = ?', i['id'])])


# while it works, when it stopped before the end, and before it looked
DOES = {'own': ('在做', '做到一半', ''), 'review': ('在审', '看了，没审完', '等它审'),
        'fix': ('在改', '看了，没改完', '等它改'), 'close': ('在收尾', '看了，没收尾', '等它收尾'),
        'user': ('在回你的话', '看了，没回你', '你的话，还没看'),
        'ask': ('在办来信', '看了，没办完', '来信，还没看')}


def hands(db, v, busy):
    """What it has in hand, as far as it was noted down: its tasks, and the letters that ask
    something of it. What it began last comes first, then what it has not looked at."""
    do = lambda what, at: tr(DOES[what][2 if not at else 0 if busy else 1])
    out = [{'task': t['id'], 'job': 'own', 'do': do('own', 1), 'text': t['title'], 'who': None,
            'at': t['claimed'] or 1} for t in v['doing']]
    for m in rows(db, 'SELECT m.*, l.read, t.title FROM letters l JOIN messages m ON'
                      ' m.id = l.message LEFT JOIN tasks t ON t.id = m.task WHERE l.recipient = ?'
                      " AND m.kind IN ('ask', 'user') AND l.state IN ('stored', 'notified', 'read')"
                      ' ORDER BY m.id', v['agent']['id']):
        who = tr('你') if m['kind'] == 'user' else tr('工具')
        out.append({'task': m['task'], 'job': m['job'], 'do': do(m['job'] or m['kind'], m['read']),
                    'text': m['title'] if m['job'] else view.short(m['body'], 1500),
                    'at': m['read'], 'letter': m['id'],
                    'who': people.name_of(db, m['sender']) if m['sender'] else who})
    return sorted(out, key=lambda x: -(x['at'] or 0))


def snapshot(db, root):
    """What the first page shows of one project: only what fits in a glance."""
    team = [view.agent_view(db, a) for a in people.team(db)]
    agents = []
    for v in team:
        a, still = v['agent'], now() - people.moved(v['agent'])
        colour, words = mood(v)
        agents.append({
            'id': a['id'], 'name': a['name'], 'provider': a['provider'], 'roles': v['roles'],
            'mood': colour, 'words': words, 'quiet': round(still), 'paused': bool(v['paused']),
            'reach': v['reach'], 'proven': v['proven'], 'unread': v['unread'], 'alone': v['alone'],
            'woken': a['wake_count'], 'account': quota.account(a), 'joined': a['joined'],
            'said': one(db, 'SELECT coalesce(max(id), 0) FROM messages WHERE %s' % ANSWER,
                        a['id'])[0],
            'about': a['session'] and about(a['adapter'], a['session'], now() // 20) or {},
            'pass': v['pass'], 'quota': [dict(
                r, old=quota.old(r), warn=quota.line(quota.WARN, r['minutes']),
                full=quota.line(quota.FULL, r['minutes']), money=quota.bill(r), **{
                    'pass': quota.passed(db, a, r)}) for r in v['quota']],
            'doing': [{'title': t['title'], 'since': now() - (t['claimed'] or now())}
                      for t in v['doing']], 'hands': hands(db, v, colour == 'busy'),
            'asked': [{'letter': o['letter'], 'task': o['task'], 'who': o['name'],
                       'text': view.short(o['body'], 1500)} for o in v['asked']]})
    moods = {a['id']: a['mood'] for a in agents}
    disputes = [{'id': i['id'], 'title': i['title'], 'at': i['created'], 'says': [
        {'who': people.name_of(db, s['agent']), 'body': s['body']} for s in rows(
            db, 'SELECT * FROM says WHERE item = ? ORDER BY id DESC LIMIT 2', i['id'])][::-1]}
        for i in rows(db, "SELECT * FROM items WHERE disputed = 1 AND state != 'closed'")]
    each, sums = took(db, root)
    return {'path': root, 'paused': bool(team) and all(v['paused'] for v in team),
            'together': bool(base.get(db, 'paused')),
            'needs': view.needs_user(db, team), 'agents': agents, 'kept': kept(db, each, sums),
            'gone': [r['name'] for r in rows(      # somebody may take over from them
                db, 'SELECT name FROM agents WHERE successor IS NULL AND left_at > ?'
                    ' ORDER BY left_at DESC LIMIT 5', now() - 7 * 86400)],
            'tasks': [dict(job(db, t, moods), took=sums.get(t['id']))
                      for t in rows(db, view.TASKS)], 'sent': sent(db),
            'disputes': disputes, 'steps': [      # of each task only the last thing that happened
                dict({k: s[k] for k in ('at', 'who', 'id', 'title', 'sign', 'what')},
                     main=merged(db, root, s['id'])) for s in steps(
                    db, 'GROUP BY id HAVING at = max(at) ORDER BY at DESC LIMIT 4')]}


ANSWER = """sender = ?1 AND kind = 'info' AND reply_to
            AND NOT EXISTS (SELECT 1 FROM letters WHERE message = messages.id)"""


@base.zoned()
def look(root, agent=None, task=None, item=None):
    """One agent, task or item in full, only when the user opens it."""
    if root not in base.projects()[0]:
        raise Stop(tr('没有这个项目'))
    with contextlib.closing(base.open_box(root, wait=3)) as db:
        if agent:
            a = one(db, 'SELECT * FROM agents WHERE id = ?', agent)
            return a and {'talk': talk(db, a), 'changes': [dict(e) for e in rows(
                db, 'SELECT at, body FROM events WHERE agent = ? AND %s ORDER BY id DESC LIMIT 12'
                % base.begins('担任', '放下', '换成 %s（原来 %s）'), agent)]}
        if item:
            i = noted(db, one(db, 'SELECT * FROM items WHERE id = ?', item))
            return i and dict(i, took=took(db, root)[0].get(item))
        t = one(db, 'SELECT * FROM tasks WHERE id = ?', task)
        if not t:
            return None
        parts = rows(db, 'SELECT * FROM tasks WHERE parent = ? OR id = ? ORDER BY id',
                     task, t['parent'])
        story = [{'at': e['at'], 'who': people.name_of(db, e['agent']), 'sign': 'took',
                  'body': ''} for e in rows(db, 'SELECT * FROM authors WHERE task = ?', task)] + [
            {'at': s['created'], 'who': people.name_of(db, s['agent']), 'sign': 'note',
             'body': s['body']} for s in rows(
                 db, 'SELECT * FROM says WHERE task = ? AND item IS NULL', task)] + \
            steps(db, 'WHERE id = ?', task)
        c = work.live(db, task)
        return dict(job(db, t), body=t['body'], checks=c and view.checks(db, t),
                    result=t['summary'] or c and c['note'] or '',
                    risk=work.label(work.RISK, t['risk']),
                    near=[dict(job(db, p), whole=p['id'] == t['parent']) for p in parts],
                    begun=t['claimed'], ended=t['closed'],
                    spent=taken(root, task, (t['state'], now() // 60)) if t['claimed'] else [],
                    back=work.returned(db, task), versions=one(
                        db, 'SELECT count(*) FROM candidates WHERE task = ?', task)[0],
                    does=[{'id': i['id'], 'title': i['title'], 'stand': noted(db, i)['stand']}
                          for i in work.does(db, task)],
                    story=sorted((dict(s, what=tr(SIGNS[s['sign']])) for s in story),
                                 key=lambda s: s['at']), main=merged(db, root, t['id']),
                    issues=[
                        {'who': people.name_of(db, i['raiser']), 'id': i['id'], 'title': i['title'],
                         'body': i['body'], 'kind': work.label(work.KIND, i['kind']),
                         'real': i['kind'] == 'issue' and not i['replaced_by'],
                         'block': i['severity'] == 'block',
                         'over': i['state'] == 'closed', 'state': {
                             'open': '', 'fixed': tr('说是修好了'), 'closed': tr('解决了')}[i['state']]}
                        for i in rows(db, 'SELECT * FROM items WHERE task = ? ORDER BY state ='
                                          " 'closed', id", task)])


def unseen():
    """SQL: a letter `m` of the user that this agent has not read, nor whoever it replaced. Each
    of several has its own copy. What the tool tells for the user is decided, so that stays."""
    return "m.kind = 'user' AND l.state IN ('stored', 'notified') AND l.read IS NULL AND NOT " + (
        base.begins('你申请用「%s」，用户说%s', '留言板第 %d 条「%s」，%s 写的。\n用户%s%s\n回在那里他才'
                    '看得到：band board answer %d "…"，做完、换上了再加 --done'))


# how far a letter got; one that was taken back has a time, one that a successor took over has none
FATE = "CASE WHEN l.state = 'dropped' AND l.handled THEN 'back' ELSE l.state END AS state"


def fate(db, a, state):
    """How far a letter of the user got with one agent."""
    wait = quota.until(db, a)
    return {'read': tr('看到了'), 'handled': tr('它说办完了'), 'dropped': tr('不用了'),
            'back': tr('撤回了')}.get(
        state, tr('等额度，预计 %s') % base.clock(wait) if wait else tr('它停着，继续以后才看') if mail.paused(
            db, a) else tr('还没看')) + (
            tr('，但它走了') if a['left_at'] and state not in ('handled', 'dropped', 'back') else '')


def talk(db, a):
    """What the user and this agent wrote to each other here. An answer is nobody's letter."""
    return [{'id': m['id'], 'at': m['created'], 'body': m['body'] or tr('（内容已经清理了）'),
             'mine': bool(m['sender']), 'state': '' if m['sender'] else fate(db, a, m['state']),
             'unseen': bool(m['unseen']), 'back': m['state'] == 'back'}
            for m in rows(db, """SELECT m.*, %s, %s AS unseen FROM messages m
                LEFT JOIN letters l ON l.message = m.id AND l.recipient = ?1
                WHERE m.kind = 'user' AND l.state IS NOT NULL OR m.id IN (SELECT id FROM
                messages WHERE %s) ORDER BY m.id DESC LIMIT 40""" % (
                    FATE, unseen(), ANSWER), a['id'])][::-1]


def sent(db):
    """What the user last wrote here, and how far it got with each recipient."""
    out = []
    for m in rows(db, "SELECT * FROM messages WHERE kind = 'user' ORDER BY id DESC LIMIT 30"):
        to = []
        for r in rows(db, 'SELECT a.*, %s FROM letters l JOIN agents a ON a.id = l.recipient'
                          ' WHERE l.message = ? ORDER BY a.id' % FATE, m['id']):
            to.append({'id': r['id'], 'name': r['name'], 'state': fate(db, r, r['state'])})
        out.append({'at': m['created'], 'body': view.short(m['body'], 300), 'to': to})
    return out


@base.zoned()
def elsewhere(projects, chats):
    """One chat can be in several projects, and its app only tells that it works. Where it has
    nothing in hand, say in which others it has: that much is known, not what it does just now."""
    at, busy = collections.defaultdict(list), lambda a: any(h['at'] for h in a['hands'])
    for p in projects:
        for a in p['agents']:
            if chats.get((p['path'], a['id'])) and busy(a):
                at[chats[p['path'], a['id']]].append(p['name'])
    for p in projects:
        for a in p['agents']:
            a['away'] = [] if busy(a) else at.get(chats.get((p['path'], a['id'])), [])


def data():
    out, chats, (roots, wrong) = [], {}, base.projects()
    for root, name in names(roots).items():
        try:
            db = base.open_box(root, wait=3)
            with contextlib.closing(db):
                called[root] = title(db, name)
                out.append(dict(snapshot(db, root), name=called[root], far=base.far(root)))
                chats.update({(root, a['id']): a['session'] for a in people.team(db)})
        except Exception as e:      # one unreadable project must not hide the others
            out.append({'name': name, 'path': root, 'agents': [], 'needs': [
                tr('这个项目的记录打不开，要你决定怎么办')], 'broken': str(base.failed(root, e))})
    elsewhere(out, chats)
    try:
        uses, said, asks = device.listed(), board.everything(called), [
            {'id': u['id'], 'by': board.sign(dict(u, name=u['agent']), called), 'what': u['what'],
             'why': u['why']} for u in device.asked()]
    except (OSError, sqlite3.Error) as e:
        uses, said, asks = [], [], []
        if type(e) is sqlite3.DatabaseError:      # not only busy: it would look as if all was gone
            wrong = wrong or tr('坏的是') + base.damaged(e)
    return {'now': now(), 'version': base.VERSION, 'projects': out, 'wrong': wrong, 'uses': uses,
            'board': said, 'asks': asks, 'priced': _prices.stamp()}


nothing = {'ok': False, 'devices': [], 'needs': [], 'off': [], 'all': None}
called = {}      # what the page last named each project
looked, looking = dict(nothing, at=0, good=0, taken=[], waits=[]), threading.Lock()


@base.zoned()
def phones():
    """The simulators: one look for all windows, and only while somebody has the page open. Their
    service may hang for an hour, so nothing else waits for it."""
    with looking:
        if not looked['at'] or time.monotonic() - looked['since'] > 8:
            try:
                name = lambda p: called.get(p) or os.path.basename(p)
                looked.update(device.look(True, name), waits=waiting.told(name))
                looked['good'] = looked['at'] if looked['ok'] else looked['good']
            except (OSError, sqlite3.Error):
                looked.update(nothing, at=now())
            looked['since'] = time.monotonic()
        return dict(looked)


def rename(db, agent, name):
    """Everything goes by number except what is changed here. The old name still finds it."""
    old, name = agent['name'], unicodedata.normalize('NFKC', name).strip()
    if not re.fullmatch(r'[^\W\d_][\w-]{0,23}', name):
        raise Stop(tr('名字要用文字开头，后面只能有文字、数字、- 和 _，最多 24 个字'))
    other = {a.ACCOUNT for a in people.adapters().values()} | {
        x.casefold() for tongue in base.LANGUAGES
        for role, (title, _) in people.role_cards(tongue).items() for x in (role, title)}
    if name.casefold() in {'all', '全部', 'user', '用户', 'tool', '工具'} | other:
        raise Stop(tr('「%s」有别的用处，换一个') % name)
    if people.taken(db, name) not in (None, agent['id']):
        raise Stop(tr('重名了：「%s」是别的 AI 的名字，或它以前的名字，换一个') % name)
    if name == old:
        return
    db.execute('DELETE FROM meta WHERE key = ?', ('was-' + name,))      # its own, taken up again
    base.put(db, 'was-' + old, str(agent['id']))
    db.execute('UPDATE agents SET name = ? WHERE id = ?', (name, agent['id']))
    db.execute('UPDATE OR REPLACE readings SET account = ? WHERE account = ?', (name, old))
    base.note(db, None, tr('把 %s 改名为 %s') % (old, name))
    with contextlib.suppress(OSError, sqlite3.Error), contextlib.closing(board.shared()) as shared:
        for table in ('uses', 'asked'):
            shared.execute('UPDATE %s SET agent = ? WHERE agent = ? AND root = ?' % table,
                           (name, old, base.get(db, 'root')))
        board.renamed(shared, old, name, base.get(db, 'root'))


def retitle(db, root, roots, name):
    """Only on this page: the folder keeps its name, for agents too. Empty goes back to that."""
    name, own = ' '.join(unicodedata.normalize('NFKC', name).split()), names(roots)
    if len(name) > 24 or not name.replace('\u200d', '').isprintable():      # it joins emoji
        raise Stop(tr('项目名%s') % (tr('最多 24 个字') if len(name) > 24 else tr('里有看不见的字，去掉再试')))
    for r in set(roots) - {root}:
        other = own[r]
        with contextlib.suppress(Stop, OSError, sqlite3.Error), contextlib.closing(
                base.open_box(r, wait=1)) as there:
            other = title(there, other)
        if (name or own[root]).casefold() == other.casefold():
            raise Stop(tr('重名了：「%s」是另一个项目，换一个') % other)
    base.put(db, 'title', name)


def act(do, to, body):
    """Do what the user clicked in every project it is meant for. Returns where it worked, and
    where it did not: one broken project must not keep the others from hearing it."""
    out, (roots, wrong) = [], base.projects()
    bad = [wrong] if wrong and not to.get('project') else []
    for root, name in names(roots).items():
        if to.get('project') not in (None, root):
            continue
        try:
            with contextlib.closing(base.open_box(root, wait=3)) as db:
                name = title(db, name)
                with tx(db):
                    ids = [a['id'] for a in people.team(db)
                           if to.get('agents') is None or a['id'] in to['agents']]
                    every = 'agents' not in to      # in this project, whoever that is by then
                    some = None if every else ids
                    if do == 'name' and every:
                        retitle(db, root, roots, body)
                    elif do in ('done', 'undone'):
                        for n in to.get('items') or [to['item']]:      # all or none
                            work.answered(db, n, do == 'done', body)
                    elif not ids and (do != 'continue' or not every):
                        continue
                    elif do == 'pass':
                        if not [a for a in people.team(db) if a['id'] in ids
                                and quota.let_pass(db, a)]:
                            raise Stop(tr('额度还没到提醒线，或者已经真的用完：放行没有用'))
                    elif do == 'unpass':
                        for a in people.team(db):
                            if a['id'] in ids:
                                quota.revoke(db, a, to.get('account'))
                    elif do == 'send':
                        mail.post(db, None, ids, 'user', body)
                    elif do == 'unsend':      # reading takes the same lock: one of them is first
                        if not db.execute("""UPDATE letters SET state = 'dropped', handled = ? WHERE
                                (message, recipient) IN (SELECT m.id, l.recipient FROM messages m
                                JOIN letters l ON message = m.id WHERE m.id = ? AND recipient = ?
                                AND %s)""" % unseen(), (now(), to['letter'], ids[0])).rowcount:
                            raise Stop(tr('撤不了：它已经看到了，或者已经撤回过'))
                    elif do == 'stop' and 'known' in to and (new := [
                            a['name'] for a in people.team(db) if not mail.paused(db, a)
                            and a['id'] in ids and a['id'] not in to['known']]):
                        raise Stop(tr('没停：刚刚来了 %s，再点一次「停下」') % tr('、').join(new))
                    elif do == 'stop':
                        mail.pause(db, some)
                    elif do == 'continue':
                        mail.resume(db, some, alone=not every)      # not what was given up long ago
                    elif do == 'name':
                        rename(db, one(db, 'SELECT * FROM agents WHERE id = ?', ids[0]), body)
                if do == 'back':
                    quota.recovered(db, to['account'])
            out.append(name)
            if len(ids) < len(to.get('agents') or ()):
                bad.append(tr('%s（选的人里有 %d 个已经不在了）') % (name, len(to['agents']) - len(ids)))
        except (Stop, sqlite3.Error) as e:
            why = tr('正被别的程序占着，过一会儿再点一次') if 'locked' in str(e) else str(e).split('\n')[0]
            bad.append(why if do in ('name', 'unsend', 'done', 'undone') else tr('%s（%s）') % (
                name, why))
    clicked.set()      # waking takes a while, and the user should not have to wait for it
    return out, bad


def zone():
    return base.chosen().get('zone', '')


def run():
    """A page that is still open under another one of these loads itself again."""
    return '-'.join((RUN, base.language(), urllib.parse.quote(zone(), '')))


def told():
    """The words of the page in the language of the user; in Chinese it has them itself."""
    return json.loads(base.page('page.json') or '{}') if base.language() == 'en' else {}


def written(text):
    """The words outside the script of the page."""
    words = told()
    body, script = text.split('<script nonce="{{KEY}}">\n"use strict";\nconst $', 1)
    return re.sub('(?<=[>"])[^<>"]*[\u3400-\u9fff][^<>"]*(?=[<"])', lambda m: m.group().replace(
        m.group().strip(), html.escape(words.get(m.group().strip(), m.group().strip()))), body) + (
            '<script nonce="{{KEY}}">\n"use strict";\nconst $' + script)


def drawn(usual):
    """The file with an app's picture. The app may lie elsewhere, or call the file otherwise."""
    if os.path.isfile(usual):
        return usual
    app = os.path.basename(usual.split('/Contents/')[0])
    for place in ['/Applications/' + app, os.path.expanduser('~/Applications/' + app)] + (
            subprocess.run(['mdfind', "kMDItemFSName == '%s'" % app], timeout=5, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.split('\n')):
        with contextlib.suppress(OSError, ValueError, KeyError), open(
                os.path.join(place, 'Contents/Info.plist'), 'rb') as f:
            name = plistlib.load(f)['CFBundleIconFile']
            return os.path.join(place, 'Contents/Resources', os.path.splitext(name)[0] + '.icns')
    return usual


def picture(path):
    """The smallest PNG in an .icns that is sharp enough. No other program is needed for that: it
    might be slow or not allowed."""
    with open(path, 'rb') as f:
        parts, i, found = f.read(), 8, {}
    while i + 8 < len(parts):
        size = int.from_bytes(parts[i + 4:i + 8], 'big')
        if parts[i + 8:i + 12] == b'\x89PNG':
            found[int.from_bytes(parts[i + 24:i + 28], 'big')] = parts[i + 8:i + size]
        i += max(size, 8)
    return found[min(found, key=lambda wide: (wide < 64, abs(wide - 64)))]


@functools.lru_cache(maxsize=1)
def icons(slot=0):
    """The small pictures of the AI apps that are installed here, for an attribute of the page. What
    went wrong once is tried again in the next slot, and is no matter of the other apps."""
    out = {}
    for a in people.adapters().values():
        with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
            if a.ICON:
                out[a.PROVIDER] = 'data:image/png;base64,' + base64.b64encode(
                    picture(drawn(a.ICON))).decode()
    return html.escape(json.dumps(out))


def prompts():
    """What the user can copy into a chat, from prompts.md. The page fills in the {words}.
    First who does what: there `how` is the role."""
    out = []
    for part in ('\n' + base.page('prompts.md')).split('\n# ')[1:]:
        head, *some = part.split('\n## ')
        name, _, about = head.partition('\n')
        texts = []
        for one_ in some:
            title, when, text = one_.split('\n', 2)
            title, how, whose = (title.split(' | ') + [''])[:3]
            texts.append({'name': title, 'how': how, 'when': re.split('：|: ', when, 1)[1],
                          'text': text.strip(), 'roles': whose.split()})
        out.append({'name': name, 'about': about.strip(), 'texts': texts})
    return {'folder': base.door(), 'home': base.home(), 'team': out[0], 'groups': out[1:],
            'commands': commands(), 'models': models()}


def commands():
    """What band can do, in plain words, from commands.md. A test keeps the list complete."""
    out = []
    for part in ('\n' + base.page('commands.md')).split('\n# ')[1:]:
        head, *lines = part.strip().split('\n- ')
        name, _, about = head.partition('\n')
        out.append({'name': name, 'about': about, 'lines': [re.split('：|: ', x, 1) for x in lines]})
    return out


def models():
    """The makers' models side by side, from models.md. `times` is the price measured
    against the one with a star, which is 1×: in a short chat, and in a long one."""
    about, table, notes = base.page('models.md').strip().split('\n\n')
    head, _, *lines = [[c.strip() for c in x[1:-1].split('|')] for x in table.split('\n')]
    one = re.compile(r'([^;*$]+?)(\*?) \$([\d.]+) / \$([\d.]+)(?: > \$[\d.]+ / \$([\d.]+))?')
    cells = [[[(n.strip(), star, *_prices.listed(maker, n, i, o, more or o))
               for n, star, i, o, more in one.findall(c)] for maker, c in zip(head[1:], x[1:])]
             for x in lines]
    first = [next(m[3] for x in cells for m in x[i] if m[1]) for i in range(len(head) - 1)]
    return {'about': about, 'makers': head[1:], 'notes': notes[2:].split('\n- '), 'rows': [
        [*re.split('：|: ', x[0], 1), [[{'name': n, 'price': [i, o], 'times': [o / per, more / per]}
                                       for n, _, i, o, more in c]
                                      for c, per in zip(row, first)]]
        for x, row in zip(lines, cells)], 'priced': _prices.stamp(),
            'at': {maker: known['at'] for maker, known in _prices.load().items()}}


class Page(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = 'band', ''

    def log_message(self, *args):
        pass

    def allowed(self):
        """Only this computer's own address: other sites cannot borrow the user's browser."""
        names = {'%s:%d' % (h, self.server.server_port) for h in NAMES}
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in names and (
            origin is None or origin in {'http://' + n for n in names})

    def reply(self, code, body, kind='application/json'):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (('Content-Type', kind + '; charset=utf-8'), ('Cache-Control', 'no-store'),
                     ('Content-Length', str(len(body))), ('X-Content-Type-Options', 'nosniff'),
                     ('Referrer-Policy', 'no-referrer'), ('X-Run', run()),
                     ('Content-Security-Policy', "default-src 'none'; connect-src 'self';"
                      " style-src 'nonce-%s'; script-src 'nonce-%s'; img-src data:;"
                      " base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % (KEY, KEY))):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {'error': tr('只能从这台电脑打开')})
        if self.path == '/':
            text = written(base.read(os.path.join(base.HERE, 'panel.html')))
            for name, words in (
                    ('ICON', urllib.parse.quote(base.read(os.path.join(base.HERE, 'icon.svg')))),
                    ('KEY', KEY), ('RUN', run()), ('TOOL', '%s · %s' % (
                        base.VERSION, COPY[-13:-1])), ('ICONS', icons(now() // 600)),
                    ('LANG', base.LANGUAGES[base.language()]),
                    ('WORDS', html.escape(json.dumps(told()))), ('ZONE', html.escape(zone()))):
                text = text.replace('{{%s}}' % name, words)
            return self.reply(200, text.encode(), 'text/html')
        path, _, ask = self.path.partition('?')
        if path == '/data':
            if not ask:      # a page behind others says so, and nobody looks at that
                watched.set()
            return self.reply(200, data())
        if self.path == '/prompts':
            return self.reply(200, prompts())
        if self.path == '/sims':
            return self.reply(200, phones())
        if path == '/look':
            q = dict(urllib.parse.parse_qsl(ask))
            try:
                found = look(q.get('project'), *(int(q.get(x) or 0) for x in (
                    'agent', 'task', 'item')))
            except (Stop, ValueError, sqlite3.Error) as e:
                return self.reply(400, {'error': str(e)})
            return self.reply(200, found) if found else self.reply(404, {'error': tr('找不到了')})
        return self.reply(404, {'error': tr('没有这一页')})

    def do_POST(self):
        if not self.allowed() or not secrets.compare_digest(
                self.headers.get('X-Band') or '', KEY):
            return self.reply(403, {'error': tr('只能从面板自己的页面操作，刷新一下再试')})
        size = int(self.headers.get('Content-Length') or 0)
        if self.path != '/do' or not 0 < size < 200000:
            return self.reply(400, {'error': tr('太长了，或者没有内容')})
        try:
            ask = json.loads(self.rfile.read(size))
            body, to = (ask.get('body') or '').strip(), ask.get('to') or {}
            to, = to if isinstance(to, list) else [to]      # one project: they are independent
            for n in [to[k] for k in ('item', 'letter', 'remark', 'ask') if k in to] + to.get(
                    'agents', []):
                if type(n) is not int or n < 1:      # True would be number 1
                    raise ValueError(n)
            if ask['do'] == 'quit':      # one that starts now must not take this address
                os.truncate(os.path.join(base.local(), 'panel.lock'), 0)
                try:
                    return self.reply(200, {'done': ['ok'], 'bad': []})
                finally:      # also when nobody waits for that; it cannot wait for itself
                    threading.Thread(target=self.server.shutdown).start()
            if ask['do'] == 'board':
                told = board.decide(to['remark'], body, to.get('state'))
                clicked.set()
                by = None if told else board.writer(to['remark'])
                return self.reply(200, {'done': told or [tr('留言板')], 'bad': [] if told else [
                    tr('写这条的 %s 下次收信会看到，也能在这里回你') % by if by else
                    tr('做 ForgeBand 的项目里现在没有 AI，还没人收到')]})
            if ask['do'] == 'choose':
                base.choose(to['name'], str(to['value'] or ''))
                return self.reply(200, {'done': ['ok'], 'bad': []})
            if ask['do'] == 'ask':
                told = device.decide(to['ask'], to.get('state'))
                clicked.set()
                return self.reply(200, {'done': [told], 'bad': []})
            if ask['do'] not in ('send', 'stop', 'continue', 'back', 'name', 'pass', 'unsend',
                                 'done', 'undone', 'unpass'):
                raise ValueError(ask['do'])
            own = 'item' in to and 'agents' not in to and 'items' not in to
            some = to.get('items')
            many = isinstance(some, list) and some and all(type(n) is int for n in some) and not (
                {'item', 'agents'} & set(to))
            one_of = {'done': own or many, 'undone': own, 'name': len(to.get('agents', 'x')) == 1,
                      'unsend': len(to.get('agents', '')) == 1 and 'letter' in to}
            known = {'project', 'agents', 'account', 'known', 'letter', 'item', 'items'}
            if set(to) - known or not to.get('project') and (
                    ask['do'] != 'back' or 'agents' in to) or not one_of.get(ask['do'], True):
                raise ValueError(tr('没说清是哪个项目的谁'))
            if not body and (ask['do'] in ('send', 'undone') or
                             ask['do'] == 'name' and 'agents' in to):
                return self.reply(400, {'error': tr('还没写内容')})
            done, bad = act(ask['do'], to, body)
        except (ValueError, LookupError, TypeError, AttributeError, OverflowError) as e:
            return self.reply(400, {'error': tr('看不懂这个请求：%s') % e})
        except (Stop, sqlite3.Error, OSError) as e:      # of the board; projects say it themselves
            return self.reply(200, {'error': tr('没记下来：%s') % e})
        return self.reply(200, {'done': done, 'bad': bad} if done or bad else {
            'error': tr('没有这样的收件人')})


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64      # with the usual 5, a few tabs at the same moment are refused


clicked, watched = threading.Event(), threading.Event()      # `watched`: somebody looks


def carry():
    """While the page is up it also delivers wake-ups, like any listener outside a sandbox."""
    while True:
        mail.aside(base.projects()[0])
        clicked.wait(15)
        clicked.clear()


def count():
    """Apart from `carry`: some chats have a record of gigabytes, and no wake-up waits for that."""
    while True:
        time.sleep(10)      # the first wake-ups come before it
        seen = watched.is_set()
        watched.clear()
        for root in base.projects()[0]:
            with contextlib.suppress(Exception):
                spent.keep(root, seen)


def pending(url):
    """What only the user can do, for `_notice.tell`. How long it takes already is nothing new."""
    out = {}
    for root, name in names(base.projects()[0]).items():
        with contextlib.suppress(Exception), contextlib.closing(      # one must not hide the others
                base.open_box(root, wait=3)) as db:
            team = [view.agent_view(db, a) for a in people.team(db)]
            out[root] = title(db, name), url + '#' + urllib.parse.quote(root), [
                *zip(view.needs_user(db, team, lambda s: ''), view.needs_user(db, team)),
                *(('item %d, %d' % (i['id'], i['said']),
                   tr('等你确认：') + '#%d %s' % (i['id'], view.short(i['title'])))
                  for i in rows(db, 'SELECT *, (SELECT count(*) FROM says WHERE item = items.id)'
                                " said FROM items WHERE state = 'fixed' AND by_user"
                                ' ORDER BY id DESC'))]
    for u in device.asked():      # also from who shares only the simulators, without a project
        out.setdefault(u['root'], (os.path.basename(u['root'] or '') or tr('模拟器'), url, []))[
            2].insert(0, ('ask %d' % u['id'], tr('%s 申请用「%s」') % (u['agent'], u['what'])))
    return out


def warn(url):
    """A word on the screen for each new one, as nobody looks at the page all day."""
    _notice.ready()
    while _notice.works():
        time.sleep(20)
        with contextlib.suppress(OSError, sqlite3.Error):
            _notice.tell(pending(url))


def ask_prices():
    while True:
        with contextlib.suppress(OSError):      # the disk is full
            _prices.keep()
        time.sleep(3600)      # each page is asked once in some hours; what failed, sooner


def renew():
    """After an update it is still the program from before, and shows wrongly what the new page
    asks for. So it has the new one started, which tells this one to go. Not in the middle of an
    update, and once for each: one that does not start leaves this one in place."""
    seen = tried = COPY
    while True:
        time.sleep(LOOK)
        with contextlib.suppress(OSError):
            new = copy(base.door())
            if new == seen and new not in (COPY, tried):
                tried = new
                subprocess.Popen([sys.executable, os.path.join(base.door(), 'band'), 'panel',
                                  '--start'], cwd=base.local(), stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            seen = new


def say(text):
    print(text, flush=True)      # whoever started this in the background needs the address


def running(lock):
    """[address, copy of the tool, KEY] of the one that runs. None: `lock` is taken now, and what
    a dead one had left in it is gone."""
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.seek(0)
        return (lock.read() + '\n\n').split('\n')[:3]
    lock.truncate(0)


def start():
    """The address, for the app of `_notice`: of the one that runs, or of a new one that needs no
    window. One of another copy of the tool makes way, so a new version needs nothing else."""
    os.makedirs(base.local(), exist_ok=True)
    log, child, left = os.path.join(base.local(), 'panel.log'), None, 3
    end = time.monotonic() + 30
    while time.monotonic() < end:
        with open(os.path.join(base.local(), 'panel.lock'), 'a+') as lock:
            there = running(lock)
        url, code, key = there or ('', '', '')
        if url and (code == COPY or not key):      # before there was a third line, it stays
            return say(url + _notice.last())
        if url:
            with contextlib.suppress(OSError, http.client.HTTPException), contextlib.closing(
                    http.client.HTTPConnection(urllib.parse.urlsplit(url).netloc.replace(
                        *NAMES[:2]), timeout=5)) as c:      # its number may be another's by now
                c.request('POST', '/do', '{"do": "quit"}', {'X-Band': key})
                c.getresponse()
        elif not there and (not child or child.poll() is not None):
            if not left:
                break
            left -= 1      # it may have come just while the lock was looked at
            with open(log, 'wb') as f:
                child = subprocess.Popen(
                    [sys.executable, os.path.join(base.door(), 'band'), 'panel'], cwd=base.local(),
                    stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
        time.sleep(.2)
    raise SystemExit(tr('面板没开起来：%s') % (
        child and base.read(log) or tr('原来那个没反应，也不肯退出')))


def serve():
    os.makedirs(base.local(), exist_ok=True)
    lock = open(os.path.join(base.local(), 'panel.lock'), 'a+')
    there = running(lock)
    if there:
        url, code, _ = there
        say(tr('面板已经开着：%s%s') % (url, '' if code in ('', COPY) else
                               tr('\n它是另一份工具开的：%s\n要换成这一份，先关掉它再运行一次。') % code))
        return
    try:
        server = Server(('127.0.0.1', PORT), Page)
    except PermissionError:
        say(tr('这里不许开本机端口（多半是沙盒）。请用户在自己的终端里运行 %s panel') % mail.command())
        return
    except OSError:
        server = Server(('127.0.0.1', 0), Page)
    server.daemon_threads = True
    url, old = ('http://%s:%d/' % (h, server.server_port) for h in NAMES[:2])
    lock.write('%s\n%s\n%s' % (url, COPY, KEY))
    lock.flush()
    say(tr('面板：%s\n打不开就用 %s 。关掉这个命令就关掉面板。只有这台电脑能打开。') % (url, old))
    for each in (carry, count, ask_prices, renew, functools.partial(warn, url)):
        threading.Thread(target=each, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
