"""When others have every simulator somebody needs: the tool tries again for it, and after a while
asks who has them. No AI has to wake up for that until there is something to say."""
import json
import os
import sqlite3
from contextlib import closing, suppress

from . import base, device, mail, people
from .base import Stop, now, one, rows, tr, tx

# As the user wants it: again every 5 minutes, and after 15 those who have one are asked for it
RETRY, PATIENCE = 300, 900
AGAIN, LONGEST = 3600, 4 * 3600      # who does not answer is asked once more; and then it is over
ASKING = '有人等你占着的设备：'
# `asked`: who was asked, and until when nobody asks them again. '' is whoever waits, told of that
TABLE = ('CREATE TABLE IF NOT EXISTS waiting (id INTEGER PRIMARY KEY, at REAL, who TEXT,'
         ' agent TEXT, root TEXT, words TEXT, why TEXT, minutes INTEGER, next REAL, asked TEXT,'
         ' UNIQUE (who, words))')


def shared():
    db = device.shared()
    db.execute(TABLE)
    return db


def called(agent, root):
    return tr('%s（%s）') % (agent, os.path.basename(root))


def wanted(w):
    return tr('、').join(json.loads(w['words']))


def claim(db, agent, words, why, minutes=None, allowed=False, wait=False, at=None):
    """As device.claim does it. With `wait` that is not the end if somebody else has it."""
    me, same = device.me_as(db, agent), json.dumps(sorted(words), ensure_ascii=False)
    try:
        said = device.claim(db, agent, words, why, minutes, allowed, at)
    except device.Busy as e:
        if not wait:
            raise Stop(tr('%s非要不可，就在同一条命令后面加 --wait：替你排队，有了就写信叫你。') % e)
        with closing(shared()) as all_:      # one from yesterday has no place in it any more
            all_.execute('DELETE FROM waiting WHERE who = ? AND words = ? AND at < ?', (
                me, same, now() - LONGEST))
            all_.execute('INSERT OR IGNORE INTO waiting VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)', (
                now(), me, agent['name'], base.get(db, 'root'), same, why, minutes, now() + RETRY,
                '{}'))
        raise Stop(tr('%s替你排上队了：每 5 分钟试一次，有了就写信叫你；满 15 分钟还没有，就请占着的 AI 让出来。'
                   '不用自己再试，不等了就 band device release。') % e)
    with closing(shared()) as all_:
        all_.execute('DELETE FROM waiting WHERE who = ? AND words = ?', (me, same))
    return said


def release(db, agent, words, *args, at=None):
    """Whoever waits for it gets it at once, before anybody else comes along."""
    me, dropped = device.me_as(db, agent), 0
    said = device.release(db, agent, words, *args, at=at)
    answered(db, agent)
    with closing(shared()) as all_:
        if not words:
            dropped = all_.execute('DELETE FROM waiting WHERE who = ?', (me,)).rowcount
        all_.execute('UPDATE waiting SET next = 0')
    beat()
    return said + tr('。也不再替你排队') * bool(dropped)


def inherit(db, agent, old, at=None):
    """Whoever takes over waits for what the other waited for, and may stop it."""
    was = one(db, 'SELECT * FROM agents WHERE id = ?', old)
    with closing(shared()) as all_:
        all_.execute('UPDATE OR REPLACE waiting SET who = ?, agent = ? WHERE who = ? AND root = ?',
                     (device.me_as(db, agent), agent['name'], device.me_as(db, was),
                      base.get(db, 'root')))
    return device.inherit(db, agent, old, at)


def later(db, agent, minutes, at=None):
    """It still needs what others wait for, and says about how long."""
    if not 0 < minutes <= device.LONGEST:
        raise Stop(tr('写大约还要几分钟，最多 %d') % device.LONGEST)
    me, until = device.me_as(db, agent), (at or now()) + minutes * 60
    with closing(shared()) as all_, tx(all_):
        some = [w for w in rows(all_, 'SELECT * FROM waiting') if me in json.loads(w['asked'])]
        for w in some:
            all_.execute('UPDATE waiting SET asked = ? WHERE id = ?', (
                json.dumps(dict(json.loads(w['asked']), **{me: until})), w['id']))
    answered(db, agent)
    if not some:
        raise Stop(tr('现在没人在等你占着的设备'))
    for w in some:
        device.tell(w, tr('%s说大约 %s 用完你在等的 %s。照样替你排着队，有了就写信叫你') % (
            called(agent['name'], base.get(db, 'root')), base.clock(until), wanted(w)))
    return tr('告诉在等的了：你大约 %s 用完。提前用完就关掉、band device release，它马上能领到。') % (
        base.clock(until))


def answered(db, agent):
    with tx(db):
        db.execute("UPDATE letters SET state = 'handled', handled = ? WHERE recipient = ? AND"
                   " state != 'handled' AND message IN (SELECT id FROM messages WHERE sender IS"
                   " NULL AND kind = 'ask' AND %s)" % base.begins(ASKING), (now(), agent['id']))


def waits(who=None, root=None):
    with suppress(OSError, sqlite3.Error):
        return [w for w in device.seen('SELECT * FROM waiting ORDER BY id', of='waiting')
                if who is None or (w['who'], w['root']) == (who, root)]
    return []


def beat():
    """Every listener and the dashboard come here all the time: one of them does it for all."""
    with suppress(OSError, sqlite3.Error):
        for w in waits():
            if w['next'] <= now():
                with closing(shared()) as all_:
                    mine = all_.execute('UPDATE waiting SET next = ? WHERE id = ? AND next = ?', (
                        now() + RETRY, w['id'], w['next'])).rowcount
                if mine:      # what is wrong with one must not end a listener of somebody else
                    with suppress(Exception):
                        turn(w)


def turn(w):
    """Try once more for somebody. It hears of it if that is the end, or if others were asked."""
    long, there = now() - w['at'], os.path.isfile(os.path.join(w['root'], base.BOX, 'id'))
    try:
        with closing(base.open_box(w['root'], wait=3)) as db:
            old = people.taken(db, w['agent'])
            to = old and one(db, 'SELECT * FROM agents WHERE id = ?', people.heir(db, old))
            if to and not to['left_at']:
                try:      # after a night nobody expects it any more
                    said = tr('%s等了 %s还没有，不再替你排了。还要就再领一次，真的急就告诉用户。') % (
                        wanted(w), base.ago(long)) if long > LONGEST else device.claim(
                            db, to, json.loads(w['words']), w['why'], w['minutes'], quiet=True)
                except device.Busy as e:
                    return ask(w, e) if long >= PATIENCE else None
                except Stop as e:
                    said = str(e)
                with tx(db):
                    mail.post(db, None, [to['id']], 'ask', tr('你排队等的设备：') + said)
    except (Stop, OSError, sqlite3.Error):
        if there and long < LONGEST + AGAIN:
            return      # it is only busy: next time
    with closing(shared()) as all_:      # it is over, also if that project or that agent is gone
        all_.execute('DELETE FROM waiting WHERE id = ?', (w['id'],))


def ask(w, why):
    """One letter to each who has some of it. Who said how long it takes is left alone so long."""
    have = {}
    for u in why.by:
        have.setdefault(u['who'], []).append(u)
    with closing(shared()) as all_, tx(all_):
        still = one(all_, 'SELECT asked FROM waiting WHERE id = ?', w['id'])
        if not still:
            return      # it got one meanwhile, or does not want it any more
        asked = json.loads(still[0])
        new = [who for who in have if asked.get(who, 0) <= now()]
        all_.execute('UPDATE waiting SET asked = ? WHERE id = ?', (json.dumps(dict(
            asked, **{who: now() + AGAIN for who in new}, **{'': 0})), w['id']))
    words = wanted(w)
    for who in new:
        device.tell(have[who][0], tr('%s%s要 %s（%s），已经等了 %s。你占着 %s。能让就关掉、band device'
                    ' release "名字"；还要用就说大约还要几分钟：band device later 30') % (
                        tr(ASKING), called(w['agent'], w['root']), words, w['why'],
                        base.ago(now() - w['at']),
                        tr('、').join(u['name'] for u in have[who])), 'ask')
    if '' not in asked:
        some = tr('、').join(called(u[0]['agent'], u[0]['root']) for u in have.values())
        device.tell(w, tr('你等的 %s 还是都有人用，已经请 %s 让出来。对方说了时间会转告你，有了就写信叫你') % (
            words, some) if some else tr('%s\n没有能请的 AI，还在替你排队。非用不可就问用户：band device ask') % why,
                    'info' if some else 'ask')


def told(name=os.path.basename):
    """For people: who waits for what. `name` names a project."""
    names = {w['who']: w['agent'] for w in device.seen('SELECT who, agent FROM uses')}
    out = []
    for w in waits():
        asked = {names[who]: until for who, until in json.loads(w['asked']).items() if who in names}
        out.append(tr('%s（%s）在等 %s，%s了%s') % (
            w['agent'], name(w['root']), wanted(w), base.ago(now() - w['at']),
            tr('，已经请 %s 让出来') % tr('、').join(asked) if asked else ''))
    return out


device.DO.update(claim=claim, release=release, inherit=inherit, later=later)
