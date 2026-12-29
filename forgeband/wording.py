"""The user settles the words of a product on a page: one list, one click for each text.
How it is used stands in guides/wording.md. It needs no project and knows no other module's data."""
import collections
import contextlib
import fcntl
import glob
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from forgeband import base  # noqa: E402
from forgeband.base import Stop, tr  # noqa: E402

PORT = 4720      # and the next ones, if it is taken
SAME = '不改', 'same'      # what somebody writes instead of the old text again
MARK = re.compile('〔[^〕]*〕')


def marks(text):
    return sorted(MARK.findall(text))


def beside(path, name):
    return os.path.join(os.path.dirname(os.path.abspath(path)), name)


def log(path):
    return os.path.splitext(os.path.abspath(path))[0] + '.decisions.jsonl'


def written(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise Stop(tr('读不了 %s：%s') % (path, e))


def put(path, data):
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + '.new', path)


def load(path):
    """The list, with every "same" written out. Ids become text: that is what JSON keys are."""
    d = written(path)
    try:
        texts, whole = [dict(x, id=str(x['id'])) for x in d['texts']], lambda x, t: (
            x['old'] if t.strip().lower() in SAME else t.strip())
        for x in texts:
            x['suggest'] = {k: whole(x, t) for k, t in (x.get('suggest') or {}).items()}
            x.update(pick=whole(x, x.get('pick') or ''), page=x.get('page') or '',
                     when=x.get('when') or '', note=x.get('note') or '', old=x['old'] + '')
    except (KeyError, TypeError, AttributeError) as e:
        raise Stop(tr('清单的格式不对：%s。照 band rules 定文案 里的样子写') % repr(e))
    twice = [i for i, n in collections.Counter(x['id'] for x in texts).items() if n > 1]
    if twice:
        raise Stop(tr('编号重复了：%s') % ' '.join(twice))
    return dict(d, texts=texts)


def wrong(d):
    """What to put right before the user sees it."""
    out = []
    for x in d['texts']:
        if not x['pick']:
            out.append(tr('%s 还没有推荐的那句') % x['id'])
        out += [tr('%s 的占位符和原文不一样：%s') % (x['id'], t) for t in sorted(
            {x['pick'] or x['old'], *x['suggest'].values()}) if marks(t) != marks(x['old'])]
    return out


# ---- what the user decided: a file that only grows

def history(path):
    if not os.path.exists(log(path)):
        return []
    out = []
    with open(log(path), encoding='utf-8') as f:
        for line in f:
            with contextlib.suppress(ValueError):      # cut off while it was written
                out.append(json.loads(line))
    return out


def decided(path, d):
    """What counts now. A decision on another text that once had this number does not."""
    old, out = {x['id']: x['old'] for x in d['texts']}, {}
    for r in history(path):
        if old.get(r['id']) == r['old']:
            out[r['id']] = r
    now = {i: r for i, r in out.items() if r['do'] != 'clear'}
    return now, {i: r['op'] for i, r in out.items()}


def save(path, changes):
    """Add what is new. Each change names the decisions its window knew: another window's is not
    overwritten unseen. A change that was sent twice is written down once."""
    d, clash = load(path), []
    old = {x['id']: x['old'] for x in d['texts']}
    with open(log(path), 'ab+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        there, (_, last) = {r['op'] for r in history(path)}, decided(path, d)
        lines = []
        for c in changes:
            if c['id'] not in old or c['old'] != old[c['id']]:      # the list was changed
                clash.append(c['id'])
            elif c['op'] not in there:
                if last.get(c['id']) not in [None] + c['seen']:
                    clash.append(c['id'])
                    continue
                lines.append(dict({k: c[k] for k in ('id', 'do', 'text', 'old', 'op')},
                                  at=time.strftime('%Y-%m-%d %H:%M:%S')))
                last[c['id']] = c['op']
        if lines:
            f.seek(0, 2)
            if f.tell():
                f.seek(-1, 2)
                lines[:0] = [] if f.read(1) == b'\n' else ['']
            f.write(''.join((json.dumps(x, ensure_ascii=False) if x else '') + '\n'
                            for x in lines).encode())
            f.flush()
            os.fsync(f.fileno())
    return clash


def fits(c):
    return isinstance(c, dict) and all(isinstance(c.get(k), str) for k in (
        'id', 'do', 'text', 'old', 'op')) and c['do'] in ('accept', 'other', 'clear') \
        and c['op'] and isinstance(c.get('seen'), list)


# ---- the page

def says():
    return {
        'intro': tr('点「接受」，就用推荐的那句；想换，点「其他」自己写。再点一次就取消。随时自动保存，'
                    '可以分几次看，也可以改主意。灰色的字由程序自己填。'),
        'old': tr('现在的'), 'when': tr('什么时候出现'), 'from': tr('%s 的建议'), 'one': tr('建议 %s'),
        'pick': tr('推荐'), 'yours': tr('你的决定'), 'accept': tr('接受'), 'other': tr('其他'),
        'same': tr('不改'), 'done': tr('已定'), 'open': tr('只看没定的'), 'hide': tr('隐藏名字'),
        'rest': tr('剩下的 %s 条都接受'), 'sure': tr('确定都接受？'), 'undo': tr('撤销刚才的 %s 条'),
        'saving': tr('正在保存…'), 'saved': tr('已保存'),
        'failed': tr('还没存进文件，正在重试。先别关这个窗口'), 'gone': tr('连不上，正在重试'),
        'hint': tr('点前面任何一句，就先填那一句'), 'type': tr('你想用的文字'),
        'marks': tr('占位符和原来的不一样。照你写的留着，AI 会来问你'),
        'clash': tr('没存：别的窗口已经改过这条，或者清单变了。现在显示的是存着的。你刚才选的：%s')}


def shown(path):
    d = load(path)
    state = decided(path, d)
    return {'title': d.get('title') or tr('定文案'), 'texts': d['texts'], 'saved': state[0],
            'last': state[1], 'words': says(), 'tongue': base.language(),
            'key': hashlib.sha256(os.path.abspath(path).encode()).hexdigest()[:12]}


class Page(BaseHTTPRequestHandler):
    def own(self):
        """Only this computer's own address: other sites cannot borrow the user's browser."""
        names = {'%s:%d' % (h, self.server.server_port) for h in ('localhost', '127.0.0.1')}
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in names and (
            origin is None or origin in {'http://' + n for n in names})

    def reply(self, code, body=b'', kind='application/json'):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (('Content-Type', kind + '; charset=utf-8'), ('Cache-Control', 'no-store'),
                     ('Content-Length', str(len(body))), ('X-Frame-Options', 'DENY')):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.own():
            return self.reply(403)
        if self.path == '/':
            page = base.read(os.path.join(base.HERE, 'wording.html'))
            return self.reply(200, page.encode(), 'text/html')
        self.answer(lambda: shown(self.server.path)) if self.path == '/data' else self.reply(404)

    def do_POST(self):
        size = self.headers.get('Content-Length') or ''
        if not self.own() or self.path != '/save' or not size.isdigit() or \
                self.headers.get('Content-Type') != 'application/json':
            return self.reply(403)
        if int(size) > 2000000:
            return self.reply(413)
        try:
            changes = json.loads(self.rfile.read(int(size)))
        except ValueError:
            return self.reply(400)
        if not isinstance(changes, list) or not all(map(fits, changes)):
            return self.reply(400)
        self.answer(lambda: dict(clash=save(self.server.path, changes), **shown(self.server.path)))

    def answer(self, what):
        try:
            with self.server.one:
                body = what()
        except (Stop, OSError) as e:
            return self.reply(500, {'error': str(e)})
        self.reply(200, body)

    def log_message(self, *a):
        pass


def server(path, port=PORT):
    load(path)
    for n in range(port, port + 20) if port else [0]:
        with contextlib.suppress(OSError):
            s = ThreadingHTTPServer(('127.0.0.1', n), Page)
            s.path, s.one, s.daemon_threads = path, threading.Lock(), True
            return s
    raise Stop(tr('%d 到 %d 的端口都占着') % (port, port + 19))


# ---- several vendors: a vote without names

def mix(path):
    d, votes, key = load(path), [], {}
    if os.path.exists(beside(path, 'vote-key.json')):
        raise Stop(tr('已经打乱过了，再来一次会对不上投好的票。真要重来，先把 vote 开头的文件都挪走'))
    for x in d['texts']:
        some = sorted(set(x['suggest'].values()))
        random.SystemRandom().shuffle(some)
        key[x['id']] = dict(zip('ABCDEFGHIJ', some))
        if len(some) > 1:
            votes.append(dict({k: x[k] for k in ('id', 'old', 'when')}, **key[x['id']]))
    put(beside(path, 'vote.json'), votes)
    put(beside(path, 'vote-key.json'), key)
    return tr('要投的 %d 条，写进了 vote.json；写得一样的 %d 条不用投') % (
        len(votes), len(key) - len(votes))


def count(path):
    """Fills in `pick` where most agree. What somebody settled with a note stays."""
    d, raw, key, out = load(path), written(path), written(beside(path, 'vote-key.json')), []
    papers = {f: written(f) for f in glob.glob(glob.escape(beside(path, '')) + 'vote-*.json')
              if not f.endswith('vote-key.json')}
    if not papers:
        raise Stop(tr('还没有人投票：每家写一份 vote-名字.json'))
    for x, r in zip(d['texts'], raw['texts']):
        some = key.get(x['id']) or {}
        if set(some.values()) != set(x['suggest'].values()):
            raise Stop(tr('%s 的建议在打乱以后改过，票对不上了') % x['id'])
        cast = collections.Counter(some.values() if len(some) == 1 else (
            some.get(str(v.get(x['id'])).strip()) for v in papers.values()))
        if None in cast:
            raise Stop(tr('%s 有票没投，或者投了没有的选项') % x['id'])
        best = cast.most_common(2)
        if not x['note'] and best and (len(best) == 1 or best[0][1] > best[1][1]):
            r['pick'] = best[0][0]
        elif not x['note']:
            r['pick'] = ''
            out.append(tr('%s 平票：%s') % (x['id'], ' | '.join(sorted(cast))))
    put(path, raw)
    return '\n'.join([tr('计好了 %d 份票，结果写进了 pick') % len(papers)] + out + wrong(load(path)))


def result(path):
    """What was decided, for whoever changes the code. The decisions are copied first."""
    d = load(path)
    state, out = decided(path, d)[0], []
    if os.path.exists(log(path)):
        with open(log(path), 'rb') as f:
            data = f.read()
        copy = '%s.%s.bak' % (log(path), hashlib.sha256(data).hexdigest()[:8])
        if not os.path.exists(copy):
            with open(copy, 'wb') as f:
                f.write(data)
        out.append(tr('决定备份在 %s') % copy)
    for x in d['texts']:
        r = state.get(x['id'])
        text = r and r['text'].strip()
        out.append('%s | %s' % (x['id'], tr('还没定') if not text else tr('不改') if text == x['old']
                              else '%s → %s' % (x['old'], r['text'])) + (
            tr('｜占位符对不上，先问用户') if text and marks(text) != marks(x['old']) else ''))
    left = sum(1 for x in d['texts'] if not (state.get(x['id']) or {'text': ''})['text'].strip())
    return '\n'.join(out + [tr('共 %d 条，还没定 %d 条') % (len(d['texts']), left)])


def check(path):
    return '\n'.join(wrong(load(path))) or tr('清单没问题')


def main(args):
    does = {'check': check, 'mix': mix, 'count': count, 'result': result}
    try:
        if len(args) != 2 or args[0] not in [*does, 'page']:
            raise Stop(tr('用法：wording.py check、mix、count、page 或 result，再写清单文件。先读 band rules 定文案'))
        if args[0] != 'page':
            return print(does[args[0]](args[1]))
        s = server(args[1])
        print(tr('用户在这里选：%s') % ('http://localhost:%d/' % s.server_port), flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            s.serve_forever()
    except Stop as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main(sys.argv[1:])
