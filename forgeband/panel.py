"""The dashboard: one page on this computer for all projects. The databases decide, not this."""
import fcntl
import http.server
import json
import os
import secrets
import sqlite3
import threading
import time

from . import base, mail, people, quota, view
from .base import Stop, now, rows, tx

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


def data():
    out = []
    for root in projects():
        try:
            db = base.open_box(root)
        except Stop as e:
            out.append({'name': os.path.basename(root), 'path': root, 'broken': str(e)})
            continue
        try:
            out.append(view.snapshot(db, root, seen))
        except Exception as e:      # one unreadable project must not hide the others
            out.append({'name': os.path.basename(root), 'path': root,
                        'broken': '读不出来：%s %s' % (type(e).__name__, e)})
        finally:
            db.close()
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
