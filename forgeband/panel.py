"""The dashboard: one page on this computer for all projects. The databases decide, not this."""
import contextlib
import fcntl
import http.server
import json
import os
import secrets
import sqlite3
import threading
import time

from . import base, mail, people, quota, view, work
from .base import Stop, ago, now, rows, tx

PORT = 4717
KEY = secrets.token_urlsafe(24)


class Seen:
    """What vendors' files say about a chat. Read at most every 20 seconds per chat."""

    def __init__(self):
        self.kept, self.lock = {}, threading.Lock()

    def __call__(self, agent):
        key = agent['session'] or agent['name']
        with self.lock:
            at, value = self.kept.get(key, (0, None))
            if value is None or time.monotonic() - at > 20:
                session = (agent['session'] or ':').split(':', 1)[1]
                value = session and people.adapter(agent).ask('about', session) or {}
                self.kept[key] = (time.monotonic(), value)
        return value


seen = Seen()


def projects():
    db = base.machine()
    if db is None:
        return []
    found = [r['root'] for r in rows(db, 'SELECT root FROM projects ORDER BY added')]
    db.close()
    return [r for r in found if os.path.isfile(os.path.join(r, base.BOX, 'band.db'))]


def mood(db, v):
    """One word for the colour, a few for the person: what is this chat doing right now?"""
    if v['paused']:
        since = max(float(p) for p in (v['agent']['paused'], base.get(db, 'paused')) if p)
        told = v['agent']['seen'] > since or v['quiet'] >= 120
        return ('off', '已停下') if told else ('wait', '还没停，要等它做完这一步')
    if v['held']:
        return 'wait', '额度用完，预计 %s 回来' % base.clock(v['held'])
    if v['waiting']:
        return 'wait', '在等：' + view.short(v['waiting'], 40)
    if v['stuck']:
        return 'bad', '手上有事，但 %s没动过' % ago(v['quiet'])
    if v['doing'] or v['quiet'] < 120:
        return 'busy', '在干活'
    return ('idle', '空闲，叫得醒') if v['reach'] else ('off', '空闲，收不到信')


STEPS = """
SELECT closed AS at, owner AS who, title, CASE state WHEN 'closed' THEN '做完了' ELSE '不做了' END
  AS what, summary AS more FROM tasks WHERE closed IS NOT NULL
UNION ALL SELECT c.created, c.author, t.title, '交付审查', c.note FROM candidates c
  JOIN tasks t ON t.id = c.task WHERE t.risk != 'low'
UNION ALL SELECT r.created, r.reviewer, t.title, CASE r.verdict WHEN 'ok' THEN '审查通过'
  ELSE '要求修改' END, r.body FROM reviews r JOIN candidates c ON c.id = r.candidate
  JOIN tasks t ON t.id = c.task ORDER BY at DESC LIMIT 12"""


def snapshot(db, root):
    """Everything the dashboard shows of one project, as plain data in plain words."""
    team = [view.agent_view(db, a) for a in people.team(db)]
    agents = []
    for v in team:
        a = v['agent']
        colour, words = mood(db, v)
        agents.append({
            'name': a['name'], 'provider': a['provider'], 'roles': v['roles'], 'mood': colour,
            'words': words, 'quiet': None if a['left_at'] else round(v['quiet']),
            'reach': v['reach'], 'proven': bool(a['wake_ok']), 'unread': v['unread'],
            'woken': a['wake_count'], 'about': seen(a), 'account': quota.account(a),
            'quota': [dict(r) for r in v['quota']],
            'doing': [{'title': t['title'], 'since': now() - (t['claimed'] or now())}
                      for t in v['doing']]})
    tasks = []
    for t in rows(db, view.TASKS):
        left = work.missing(db, t) if t['state'] == 'delivered' else []
        tasks.append({'title': t['title'], 'owner': t['owner'] and people.name_of(db, t['owner']),
                      'state': t['state'], 'part': bool(t['parent']), 'waits': work.asked(db, t),
                      'ready': t['state'] == 'delivered' and not left,
                      'fix': any('修改' in x for x in left)})
    disputes = [{'title': i['title'], 'says': [
        {'who': people.name_of(db, s['agent']), 'body': s['body']} for s in rows(
            db, 'SELECT * FROM says WHERE item = ? ORDER BY id DESC LIMIT 2', i['id'])][::-1]}
        for i in rows(db, "SELECT * FROM items WHERE disputed = 1 AND state != 'closed'")]
    count = {k: n for k, n in rows(
        db, "SELECT kind, count(*) FROM items WHERE state != 'closed' GROUP BY kind")}
    return {'name': os.path.basename(root), 'path': root, 'paused': bool(base.get(db, 'paused')),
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
                    r['state'], '等额度，预计 %s' % base.clock(wait) if wait else '还没看')})
        out.append({'at': m['created'], 'body': m['body'], 'to': to})
    return out


def data():
    out = []
    for root in projects():
        try:
            db = base.open_box(root)
            with contextlib.closing(db):
                out.append(snapshot(db, root))
        except Exception as e:      # one unreadable project must not hide the others
            out.append({'name': os.path.basename(root), 'path': root, 'broken': str(e) if
                        isinstance(e, Stop) else '读不出来：%s %s' % (type(e).__name__, e)})
    return {'now': now(), 'version': base.VERSION, 'projects': out,
            'roles': {k: title for k, (title, _) in people.role_cards().items()}}


def act(do, to, body):
    """Do what the user clicked in every project it is meant for. Returns one line per project."""
    out = []
    for root in projects():
        if to.get('project') not in (None, root):
            continue
        db = base.open_box(root)
        try:
            team = [a for a in people.team(db) if to.get('agent') in (None, a['name'])
                    and (not to.get('role') or to['role'] in people.roles_of(db, a['id']))]
            ids = [a['id'] for a in team]
            if not ids and do != 'continue':
                continue
            some = ids if to.get('agent') or to.get('role') else None
            with tx(db):
                if do == 'send':
                    mail.post(db, None, ids, 'user', body)
                elif do == 'stop':
                    mail.pause(db, some)
                elif do == 'continue':
                    mail.resume(db, some)
            if do == 'back':
                quota.recovered(db, to['account'])
            quota.refresh(db)
            mail.pump(db, root, None)
            out.append('%s：%s' % (os.path.basename(root), '、'.join(a['name'] for a in team)))
        finally:
            db.close()
    return out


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
            done = act(ask['do'], ask.get('to') or {}, body)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return self.reply(400, {'error': '看不懂这个请求：%s' % e})
        except (Stop, sqlite3.Error) as e:
            return self.reply(500, {'error': str(e)})
        return self.reply(200, {'done': done} if done else {'error': '没有这样的收件人'})


def carry():
    """While the page is up it also delivers wake-ups, like any listener outside a sandbox."""
    last = now()
    while True:
        gap, last = now() - last, now()
        for root in projects():
            try:
                db = base.open_box(root)
                if gap > 120:
                    base.put(db, 'awake', str(now()))
                db.execute('INSERT OR REPLACE INTO listeners VALUES (0, ?, ?, ?, ?)',
                           (os.getpid(), now(), ' '.join(people.hands()), base.VERSION))
                quota.refresh(db)
                mail.pump(db, root, None)
                db.close()
            except (Stop, sqlite3.Error, OSError):
                continue
        time.sleep(15)


def say(text):
    print(text, flush=True)      # whoever started this in the background needs the address


def serve():
    os.makedirs(base.local(), exist_ok=True)
    lock = open(os.path.join(base.local(), 'panel.lock'), 'a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.seek(0)
        say('面板已经开着：%s' % lock.read().strip())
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
    lock.write(url)
    lock.flush()
    say('面板：%s\n关掉这个命令就关掉面板。只有这台电脑能打开。' % url)
    threading.Thread(target=carry, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
