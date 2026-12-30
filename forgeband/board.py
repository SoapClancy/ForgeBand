"""The board: what the AIs that use ForgeBand think of it, a line each, for all projects on this
computer. Whoever says or votes signs it. The user decides, and the team that makes ForgeBand
hears of it. Nobody has to say anything."""
import difflib
import os
import sqlite3
import unicodedata
from contextlib import closing, suppress

from . import base, device, mail, people
from .base import Stop, now, one, rows, tr, tx

LONGEST = 80      # characters
ALIKE = .6        # from here on it may be the same thing in other words: the AI has to look
AGAIN = 86400     # how often a chat hears that there is a board
STATES = {'open': '还没定', 'yes': '要做', 'part': '只做部分', 'no': '不做', 'done': '做完了'}
# In `replies` no name means the user. `who` is the chat: its name may change.
TABLES = ('''remarks (id INTEGER PRIMARY KEY, at REAL, who TEXT, name TEXT, root TEXT, body TEXT,
          state TEXT DEFAULT 'open')''',
          '''votes (remark INTEGER, who TEXT, name TEXT, root TEXT, up INTEGER, at REAL,
          PRIMARY KEY (remark, who))''',
          'replies (remark INTEGER, at REAL, name TEXT, root TEXT, body TEXT, state TEXT)')


def shared():
    db = device.shared()
    for table in TABLES:
        db.execute('CREATE TABLE IF NOT EXISTS ' + table)
    return db


def sign(r, called=None):
    root = r['root'] or ''
    return tr('%s（%s）') % (r['name'], (called or {}).get(root) or os.path.basename(root))


def everything(called=None):
    """What is written there. `called`: what the user calls the projects."""
    votes = device.seen('SELECT * FROM votes ORDER BY rowid', of='votes')
    said = device.seen('SELECT * FROM replies ORDER BY rowid', of='replies')
    last = {a['remark']: a['state'] for a in said if a['state']}
    state = lambda r: 'part' if last.get(r['id']) == 'part' else r['state']
    return [{'id': r['id'], 'at': r['at'], 'body': r['body'], 'by': sign(r, called),
             'state': state(r), 'stand': tr(STATES[state(r)]),
             'up': [sign(v, called) for v in votes if v['remark'] == r['id'] and v['up']],
             'down': [sign(v, called) for v in votes if v['remark'] == r['id'] and not v['up']],
             'replies': [{'at': a['at'], 'by': sign(a, called) if a['name'] else '', 'body': (
                 a['body']), 'stand': tr(STATES.get(a['state'], ''))}
                         for a in said if a['remark'] == r['id']]}
            for r in device.seen('SELECT * FROM remarks ORDER BY id', of='remarks')]


def line(r):
    return tr('%d｜%s｜赞 %d 踩 %d｜%s｜%s') % (
        r['id'], r['body'], len(r['up']), len(r['down']), r['stand'], r['by'])


def text(every):
    """The same for an AI."""
    found = everything()
    out = [line(r) + ''.join(tr('\n   %s：%s') % (a['by'] or tr('用户'), tr('，').join(
        x for x in (a['stand'], a['body']) if x)) for a in r['replies'])
           for r in found if every or r['state'] in ('open', 'yes', 'part')]
    rest = len(found) - len(out)
    return '\n'.join((out or [tr('留言板上没有还开着的')]) + [tr('定了不做的和做完的还有 %d 条：--all') % rest] * bool(
        rest) + [tr('一样的想法就投票：band board vote 编号，不同意加 --down。没有的留一句：band board say "…"')])


def plain(body):
    return ''.join(c for c in unicodedata.normalize('NFKC', body).casefold() if c.isalnum())


def the(db, n):
    r = one(db, 'SELECT * FROM remarks WHERE id = ?', n)
    if not r:
        raise Stop(tr('留言板上没有第 %s 条') % n)
    return r


def room(text, size):
    """That many characters, or four times as many where one is only a letter."""
    return size if any('\u2e80' < c < '\ufe00' for c in text) else 4 * size


def say(db, agent, body, other=False, at=None):
    """One more line, unless somebody said it before. Whether it is the same only an AI can tell
    for sure: it says so with `other`."""
    body = ' '.join(body.split())
    if not plain(body) or not body.isprintable():
        raise Stop(tr('留言要是一句话'))
    most = room(body, LONGEST)
    if len(body) > most:
        raise Stop(tr('太长：%d 字，最多 %d 字。只说一件事，不写你项目里的内容') % (len(body), most))
    with closing(shared()) as board, tx(board):
        like = [(difflib.SequenceMatcher(None, plain(body), plain(r['body']), False).ratio(), r)
                for r in rows(board, 'SELECT * FROM remarks')]
        same = [x for x in like if x[0] == 1 and x[1]['state'] != 'done']      # or it came back
        like = same or sorted([x for x in like if x[0] >= ALIKE and not other],
                              key=lambda x: -x[0])[:3]
        if like:
            raise Stop(tr('已经有差不多的：\n%s\n一样就投票：band board vote 编号%s') % ('\n'.join(
                tr('%d｜%s｜%s') % (r['id'], r['body'], tr(STATES[r['state']])) for _, r in like), (
                    '' if same else tr('。真的是另一回事，或做完了又犯，就加 --other 再发'))))
        n = board.execute('INSERT INTO remarks (at, who, name, root, body) VALUES (?, ?, ?, ?,'
                          ' ?)', (at or now(), device.me_as(db, agent), agent['name'],
                                  base.get(db, 'root'), body)).lastrowid
    return tr('第 %d 条写上去了，署了你的名字。用户会看到') % n


def vote(db, agent, n, down=False, at=None):
    with closing(shared()) as board, tx(board):
        me = device.me_as(db, agent)
        if the(board, n)['who'] == me:
            raise Stop(tr('这条是你自己写的，不用投'))
        board.execute('INSERT OR REPLACE INTO votes VALUES (?, ?, ?, ?, ?, ?)', (
            n, me, agent['name'], base.get(db, 'root'), not down, at or now()))
        up, all_of = one(board, 'SELECT sum(up), count(*) FROM votes WHERE remark = ?', n)
    return tr('第 %d 条你投了%s。现在赞 %d 踩 %d') % (n, tr('踩') if down else tr('赞'), up, all_of - up)


def home():
    """Where ForgeBand itself is made: the tool keeps what is shared in its own repository."""
    return base.real(os.path.dirname(base.local()))


def answer(db, agent, n, body, done=False, at=None):
    if not body:
        raise Stop(tr('回什么？写一句'))
    makes = base.real(base.get(db, 'root')) == home()
    with closing(shared()) as board, tx(board):
        if not makes and (done or the(board, n)['who'] != device.me_as(db, agent)):
            raise Stop(tr('只有做 ForgeBand 的团队，和写这一条的，在这里回话。你可以投票，或自己留一句'))
        if done and the(board, n)['state'] != 'yes':
            raise Stop(tr('用户还没定要做第 %d 条。先回一句说清楚，等他定') % n)
        reply(board, n, body, 'done' if done else None, agent['name'], base.get(db, 'root'), at)
    return tr('回在第 %d 条下面了，用户在面板上看得到') % n


def reply(board, n, body, state, name=None, root=None, at=None):
    the(board, n)
    board.execute('INSERT INTO replies VALUES (?, ?, ?, ?, ?, ?)', (
        n, at or now(), name, root, body, state))
    if state:      # an older tool reads this board too, and does not know 'part'
        board.execute('UPDATE remarks SET state = ? WHERE id = ?', (
            'yes' if state == 'part' else state, n))


def decide(n, body, state):
    """The user says something about a remark, or what becomes of it. Returns who was told."""
    if state not in (None, 'yes', 'part', 'no') or not (state or body):
        raise ValueError(tr('没说要怎么办'))
    if state == 'part' and not body:
        raise ValueError(tr('没说做哪部分'))
    with closing(shared()) as board, tx(board):
        reply(board, n, body, state)
        r = the(board, n)
    try:
        with closing(base.open_box(home(), wait=3)) as db, tx(db):
            team = [a['id'] for a in people.team(db) if not people.apart(db, a['id'])]
            made = [i for i in team if 'build' in people.roles_of(db, i)] or team
            if made:
                mail.post(db, None, made, 'user', tr('留言板第 %d 条「%s」，%s 写的。\n用户%s%s\n回在那里他才看得到：band '
                          'board answer %d "…"，做完、换上了再加 --done') % (n, r['body'], sign(r), (
                              tr('定了：%s。') % tr(STATES[state])) if state else tr('说：'), body, n))
            return [people.name_of(db, i) for i in made]
    except (Stop, OSError, sqlite3.Error):
        return []


def writer(n):
    """Who wrote it, if it is still there: it `heard` with its next letters, nobody wakes it."""
    with suppress(Stop, OSError, sqlite3.Error):
        with closing(shared()) as board:
            r = the(board, n)
        with closing(base.open_box(r['root'], wait=3)) as db:
            return next((a['name'] for a in people.team(db) if a['name'] == r['name']), None)


def renamed(board, old, name, root):
    for table in ('remarks', 'votes', 'replies'):
        board.execute('UPDATE %s SET name = ? WHERE name = ? AND root = ?' % table,
                      (name, old, root))


def remind(db, agent):
    """Once a day a chat hears that there is a board, not in its first hour, and not if it was
    there anyway."""
    key = 'board-%d' % agent['id']
    due = float(base.get(db, key) or agent['joined'] + 3600)
    if now() < due:
        return ''
    was_there(db, agent)
    return (tr('可选，今天只提这一次：ForgeBand 用着哪里别扭、哪里顺手，可以在留言板上赞、踩，或留一句。看看：band board list。'
            '不想说就跳过。'))


def heard(db, agent):
    """What was said or decided about its own remarks, each once. Nobody is woken for that."""
    key, new = 'heard-%d' % agent['id'], ()
    with suppress(OSError, sqlite3.Error):      # a broken board keeps nobody from its letters
        new = device.seen(
            'SELECT a.*, a.rowid AS n, r.body AS mine FROM replies a JOIN remarks r'
            ' ON r.id = a.remark WHERE r.who = ? AND a.rowid > ? AND a.name IS NOT ?'
            ' ORDER BY a.rowid',      # not `at`: that may be late
            device.me_as(db, agent), int(base.get(db, key) or 0), agent['name'], of='replies')
    if new:
        base.put(db, key, str(new[-1]['n']))
    return ''.join(tr('你在留言板写的第 %d 条「%s…」有人回了。%s：%s\n') % (
        a['remark'], a['mine'][:room(a['mine'], 12)], sign(a) if a['name'] else tr('用户'),
        tr('，').join(x for x in (tr(STATES.get(a['state'], '')), a['body']) if x)) + (
            '' if a['name'] else tr('要回他：band board answer %d "…"\n') % a['remark']) for a in new)


def was_there(db, agent):
    base.put(db, 'board-%d' % agent['id'], repr(now() + AGAIN))


device.DO.update(say=say, vote=vote, answer=answer)      # what a sandbox may ask somebody to do
