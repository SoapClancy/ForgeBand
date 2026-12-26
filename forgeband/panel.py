"""The dashboard: one page on this computer for all projects. The databases decide, not this."""
import contextlib
import fcntl
import functools
import http.server
import json
import os
import secrets
import sqlite3
import threading

from . import base, device, mail, people, quota, view, work
from .base import Stop, ago, now, rows, tx

PORT = 4717
KEY = secrets.token_urlsafe(24)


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


def mood(db, v, still):
    """One word for the colour, a few for the person: what is this chat doing right now?"""
    if v['paused']:
        since = max(float(p) for p in (v['agent']['paused'], base.get(db, 'paused')) if p)
        # told so and quiet ever since, or nothing was going on anyway
        told = v['agent']['seen'] > since and now() - still < v['agent']['seen'] + 120
        return ('off', '已停下') if told or still >= 120 and not v['doing'] else (
            'wait', '还没停，要等它做完这一步')
    if v['held']:
        return 'wait', '额度用完，预计 %s 回来' % base.clock(v['held'])
    if v['waiting']:
        return 'wait', '在等：' + view.short(v['waiting'], 40)
    if v['stuck']:
        return 'bad', '手上有事，但 %s没动过' % ago(still)
    if still < (people.IDLE if v['doing'] else 120):
        return 'busy', '在干活'
    if v['doing']:
        return 'wait', '手上有事，还没接着做'
    return ('idle', '空闲，叫得醒') if v['reach'] else ('off', '空闲，收不到信')


STEPS = """
SELECT closed AS at, coalesce(owner, creator) AS who, title, CASE state WHEN 'closed' THEN
  '做完了' ELSE '不做了' END AS what, summary AS more FROM tasks WHERE closed IS NOT NULL
UNION ALL SELECT c.created, c.author, t.title, '交付审查', c.note FROM candidates c
  JOIN tasks t ON t.id = c.task WHERE t.risk != 'low'
UNION ALL SELECT r.created, r.reviewer, t.title, CASE r.verdict WHEN 'ok' THEN '审查通过'
  ELSE '要求修改' END, r.body FROM reviews r JOIN candidates c ON c.id = r.candidate
  JOIN tasks t ON t.id = c.task ORDER BY at DESC LIMIT 6"""


def stand(db, t):
    """Where a task stands, for the user: no numbers, no commands."""
    if t['state'] != 'delivered':
        return work.STATE[t['state']]
    left, who = '；'.join(work.missing(db, t)), work.asked(db, t)
    for sign, words in (('要求修改', '要修改'), ('挡路', '有问题没解决'), ('子任务', '等子任务')):
        if sign in left:
            return words
    return '通过了，等收尾' if not left else '等 %s 审' % '、'.join(who) if who else '还没人审'


def snapshot(db, root):
    """Everything the dashboard shows of one project, as plain data in plain words."""
    team = [view.agent_view(db, a) for a in people.team(db)]
    agents = []
    for v in team:
        a, still = v['agent'], now() - people.moved(v['agent'])
        colour, words = mood(db, v, still)
        agents.append({
            'name': a['name'], 'provider': a['provider'], 'roles': v['roles'], 'mood': colour,
            'words': words, 'quiet': round(still),
            'reach': v['reach'], 'proven': bool(a['wake_ok']), 'unread': v['unread'],
            'woken': a['wake_count'], 'account': quota.account(a),
            'about': a['session'] and about(a['adapter'], a['session'], now() // 20) or {},
            'quota': [dict(r) for r in v['quota']],
            'doing': [{'title': t['title'], 'since': now() - (t['claimed'] or now())}
                      for t in v['doing']]})
    tasks = [{'title': t['title'], 'owner': t['owner'] and people.name_of(db, t['owner']),
              'stand': stand(db, t)} for t in rows(db, view.TASKS)]
    disputes = [{'title': i['title'], 'says': [
        {'who': people.name_of(db, s['agent']), 'body': s['body']} for s in rows(
            db, 'SELECT * FROM says WHERE item = ? ORDER BY id DESC LIMIT 2', i['id'])][::-1]}
        for i in rows(db, "SELECT * FROM items WHERE disputed = 1 AND state != 'closed'")]
    count = {k: n for k, n in rows(
        db, "SELECT kind, count(*) FROM items WHERE state != 'closed' GROUP BY kind")}
    return {'path': root, 'paused': bool(base.get(db, 'paused')),
            'needs': view.needs_user(db, team), 'agents': agents, 'tasks': tasks, 'sent': sent(db),
            'disputes': disputes, 'open': {work.label(work.KIND, k): n for k, n in count.items()
                                           if k != 'decision'},
            'agreed': [i['title'] for i in rows(
                db, "SELECT title FROM items WHERE state != 'closed' AND kind = 'decision'"
                    ' ORDER BY id DESC LIMIT 5')],
            'steps': [{'at': s['at'], 'who': people.name_of(db, s['who']), 'title': s['title'],
                       'what': s['what'], 'more': view.short(s['more'], 200)}
                      for s in rows(db, STEPS)]}


def sent(db):
    """What the user last wrote here, and how far it got with each recipient."""
    out = []
    for m in rows(db, "SELECT * FROM messages WHERE kind = 'user' ORDER BY id DESC LIMIT 3"):
        to = []
        for r in rows(db, 'SELECT a.*, l.state FROM letters l JOIN agents a ON a.id = l.recipient'
                          ' WHERE l.message = ? ORDER BY a.id', m['id']):
            wait = quota.until(db, r)
            to.append({'name': r['name'], 'state': {
                'read': '看到了', 'handled': '做完了', 'dropped': '不用了'}.get(
                    r['state'], '等额度，预计 %s' % base.clock(wait) if wait else '还没看')
                + ('，但它走了' if r['left_at'] and r['state'] not in
                   ('handled', 'dropped') else '')})
        out.append({'at': m['created'], 'body': m['body'], 'to': to})
    return out


def data():
    out, (roots, wrong) = [], base.projects()
    for root, name in names(roots).items():
        try:
            db = base.open_box(root, wait=3)
            with contextlib.closing(db):
                out.append(dict(snapshot(db, root), name=name))
        except Exception as e:      # one unreadable project must not hide the others
            out.append({'name': name, 'path': root, 'agents': [], 'needs': [
                '这个项目的记录打不开，要你决定怎么办'], 'broken': str(e) if isinstance(e, Stop)
                        else '读不出来：%s %s' % (type(e).__name__, e)})
    try:
        uses = device.listed()
    except (OSError, sqlite3.Error):
        uses = []
    return {'now': now(), 'version': base.VERSION, 'projects': out, 'wrong': wrong, 'uses': uses,
            'roles': {k: title for k, (title, _) in people.role_cards().items()}}


def act(do, to, body):
    """Do what the user clicked in every project it is meant for. Returns where it worked, and
    where it did not: one broken project must not keep the others from hearing it."""
    out, (roots, wrong) = [], base.projects()
    bad = [wrong] if wrong else []
    for root, name in names(roots).items():
        if to.get('project') not in (None, root):
            continue
        try:
            with contextlib.closing(base.open_box(root, wait=3)) as db:
                ids = [a['id'] for a in people.team(db) if to.get('agent') in (None, a['name'])
                       and (not to.get('role') or to['role'] in people.roles_of(db, a['id']))]
                some = ids if to.get('agent') or to.get('role') else None
                if not ids and (do != 'continue' or some is not None):
                    continue
                with tx(db):
                    if do == 'send':
                        mail.post(db, None, ids, 'user', body)
                    elif do == 'stop':
                        mail.pause(db, some)
                    elif do == 'continue':
                        mail.resume(db, some)
                if do == 'back':
                    quota.recovered(db, to['account'])
            out.append(name)
        except (Stop, sqlite3.Error) as e:
            bad.append('%s（%s）' % (name, '正被别的程序占着，过一会儿再点一次' if 'locked' in str(e)
                                   else str(e).split('\n')[0]))
    clicked.set()      # waking takes a while, and the user should not have to wait for it
    return out, bad


class Page(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = 'band', ''

    def log_message(self, *args):
        pass

    def allowed(self):
        """Only this computer's own address: other sites cannot borrow the user's browser."""
        names = {'%s:%d' % (h, self.server.server_port) for h in ('127.0.0.1', 'localhost')}
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in names and (
            origin is None or origin in {'http://' + n for n in names})

    def reply(self, code, body, kind='application/json'):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (('Content-Type', kind + '; charset=utf-8'), ('Cache-Control', 'no-store'),
                     ('Content-Length', str(len(body))), ('X-Content-Type-Options', 'nosniff'),
                     ('Referrer-Policy', 'no-referrer'),
                     ('Content-Security-Policy', "default-src 'none'; connect-src 'self';"
                      " style-src 'nonce-%s'; script-src 'nonce-%s'; img-src data:;"
                      " base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % (KEY, KEY))):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {'error': '只能从这台电脑打开'})
        if self.path == '/':
            path = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'panel.html')
            return self.reply(200, base.read(path).replace('{{KEY}}', KEY).encode(), 'text/html')
        if self.path == '/data':
            return self.reply(200, data())
        return self.reply(404, {'error': '没有这一页'})

    def do_POST(self):
        if not self.allowed() or not secrets.compare_digest(
                self.headers.get('X-Band') or '', KEY):
            return self.reply(403, {'error': '只能从面板自己的页面操作，刷新一下再试'})
        size = int(self.headers.get('Content-Length') or 0)
        if self.path != '/do' or not 0 < size < 200000:
            return self.reply(400, {'error': '太长了，或者没有内容'})
        try:
            ask = json.loads(self.rfile.read(size))
            body = (ask.get('body') or '').strip()
            if ask['do'] not in ('send', 'stop', 'continue', 'back'):
                raise ValueError(ask['do'])
            if ask['do'] == 'send' and not body:
                return self.reply(400, {'error': '还没写内容'})
            done, bad = act(ask['do'], ask.get('to') or {}, body)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return self.reply(400, {'error': '看不懂这个请求：%s' % e})
        return self.reply(200, {'done': done, 'bad': bad} if done or bad else {
            'error': '没有这样的收件人'})


clicked = threading.Event()


def tend(root):
    with contextlib.suppress(Exception), contextlib.closing(base.open_box(root, wait=3)) as db:
        mail.beat(db, root, 0)


def carry():
    """While the page is up it also delivers wake-ups, like any listener outside a sandbox. One
    that hangs goes on by itself: the other projects wait 2 seconds for it, and no longer."""
    jobs = {}
    while True:
        for root in base.projects()[0]:
            if root not in jobs or not jobs[root].is_alive():
                jobs[root] = threading.Thread(target=tend, args=(root,), daemon=True)
                jobs[root].start()
                jobs[root].join(2)
        clicked.wait(15)
        clicked.clear()


def say(text):
    print(text, flush=True)      # whoever started this in the background needs the address


def serve():
    os.makedirs(base.local(), exist_ok=True)
    lock = open(os.path.join(base.local(), 'panel.lock'), 'a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.seek(0)
        url, _, code = lock.read().partition('\n')
        say('面板已经开着：%s%s' % (url, '' if code in ('', base.CODE) else
                               '\n它是另一份工具开的：%s\n要换成这一份，先关掉它再运行一次。' % code))
        return
    try:
        server = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), Page)
    except PermissionError:
        say('这里不许开本机端口（多半是沙盒）。请用户在自己的终端里运行 %s panel' % mail.command())
        return
    except OSError:
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Page)
    server.daemon_threads = True
    url = 'http://127.0.0.1:%d/' % server.server_port
    lock.truncate(0)
    lock.write(url + '\n' + base.CODE)
    lock.flush()
    say('面板：%s\n关掉这个命令就关掉面板。只有这台电脑能打开。' % url)
    threading.Thread(target=carry, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
