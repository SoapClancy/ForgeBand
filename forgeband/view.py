"""What is going on, computed from the database and the chats' own files. Read only."""
import os
import re

from . import base, mail, people, quota, work
from .base import ago, now, one, rows, tr

LIMIT = 1900      # estimated tokens for the page an agent reads


def tokens(text):
    wide = len(re.findall(r'[\u2e80-\uffff]', text))
    return wide + (len(text) - wide) / 3.8


def short(text, size=60):
    text = ' '.join((text or '').split())
    return text if len(text) <= size else text[:size - 1] + '…'


def asked(db, i):
    """The letters it sent that still wait for an answer, one line for each who has yet to write."""
    return rows(db, """SELECT m.id AS letter, m.task, m.body, m.created, o.* FROM mailbox m
        JOIN agents o ON o.id = m.recipient WHERE m.sender = ? AND m.kind = 'ask' AND m.open
        AND m.job IS NULL AND o.left_at IS NULL AND NOT EXISTS (SELECT 1 FROM mailbox r
        WHERE r.sender = o.id AND r.recipient = m.sender AND r.task = m.task AND r.id > m.id)
        ORDER BY o.id""", i)


def answers(db, a, doing, letters):
    """Whom it waits for, in words. Its letters and what it handed in say so, so this is no guess.
    With a task in hand that it asked nobody about it could go on: then it does not only wait."""
    mine = {t['id'] for t in doing}
    if mine - {o['task'] for o in letters}:
        return None
    who = {o['id']: o for o in letters if not mine or o['task'] in mine}
    handed = [] if mine else rows(
        db, "SELECT * FROM tasks WHERE owner = ? AND state = 'delivered'", a['id'])
    for t in handed:
        left = work.missing(db, t)
        who.update({o['id']: o for o in people.team(db) if 'review' in left
                    and 'change' not in left and o['name'] in work.asked(db, t)})
    out = []
    for o in who.values():
        until = quota.until(db, o)
        out.append(o['name'] + (tr('（额度用完，预计 %s 恢复）') % base.clock(until) if until else
                                tr('（你让它停着）') if mail.paused(db, o) else ''))
    return tr('、').join(out) or None


def agent_view(db, a):
    quiet = people.idle(db, a)
    doing = [t for t in rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'", a['id'])
             if (work.aside(db, t) or [0, 0, True])[2]]
    owes = one(db, "SELECT count(*) FROM mailbox WHERE recipient = ? AND state = 'read' AND kind"
                   " IN ('ask', 'user')", a['id'])[0]
    busy, since = people.turn(db, a)
    letters = asked(db, a['id'])
    waiting = a['waiting'] if people.expected(a) else (
        answers(db, a, doing, letters) if busy is False and not owes else None)
    rang = not a['wake_error'] and now() - (a['wake_sent'] or 0) < people.IDLE
    fresh = tr('额度恢复了，等它接着做') if now() - quota.back(db, a) < quota.TURN + people.IDLE \
        else tr('刚叫过它，等它接着做') if rang else None
    lies = busy is not True and people.lying(a)
    lies = lies and now() - lies >= people.LIES
    return {'agent': a, 'lies': lies, 'quiet': quiet, 'doing': doing, 'owes': owes, 'busy': busy,
            'since': since, 'asked': letters, 'fresh': fresh, 'proven': bool(a['wake_ok']),
            'alone': people.apart(db, a['id']),
            'roles': [people.role_cards()[r][0] for r in people.roles_of(db, a['id'])
                      if r in people.role_cards()], 'unread': mail.unread(db, a['id']),
            'reach': mail.reachable(db, a), 'waiting': waiting,
            'paused': mail.paused(db, a), 'held': quota.until(db, a),
            'pass': quota.going(db, a), 'quota': quota.known(db, a),
            'tight': bool(quota.advice(db, a, remind=False)),
            'stuck': bool((doing or owes) and quiet >= people.IDLE and not (
                waiting or fresh))}


def unfinished(v):
    return [tr('任务 %d') % t['id'] + ' ' + short(t['title']) for t in v['doing']] + [
        tr('%d 封信') % v['owes']] * bool(v['owes'])


def needs_user(db, team, ago=ago):
    """Only what the user alone can do or decide."""
    out, numbered = [], lambda t: tr('任务 %d') % t['id'] + ' ' + short(t['title'])
    since = min([now() - people.moved(v['agent']) for v in team] or [0])
    busy = [v for v in team if (v['stuck'] or v['unread']) and not v['held'] and not v['paused']]
    if since > 3 * 86400 and busy:      # one line for all: other projects need the room
        out.append(tr('要不要接着做：%s没人动了，%d 个聊天手上还有事，可能在等你点一下。不做了就停下它') % (ago(since), len(busy)))
        busy = []
    deaf = [v for v in busy if v['unread'] and v['agent']['wake_count'] < mail.TRIES
            and not (v['reach'] or v['alone']) and v['quiet'] >= people.IDLE]
    if deaf:      # after the computer was restarted that is all of them
        out.append((tr('点一下 %s：有信没读，但它收不到') if len(deaf) == 1 else
                    tr('点一下 %s：有信没读，但它们收不到')) % tr('、').join(
                        v['agent']['name'] for v in deaf))
    lies = [v for v in team if v['lies'] and not v['held'] and not v['paused']]
    if lies:
        out.append(tr('打开一下 %s 的应用：叫过它了，消息还排在应用里没取') % tr('、').join(
            v['agent']['name'] for v in lies))
    deaf = [v for v in deaf if v not in lies]
    tried = [v for v in busy if v['unread'] and v['agent']['wake_count'] >= mail.TRIES
             and v not in lies]
    if tried:
        out.append(tr('点一下 ') + tr('；').join(tr('%s：叫了 %d 次没反应%s') % (
            a['name'], a['wake_count'],
            a['wake_error'] and tr('（%s）') % short(a['wake_error']) or '')
            for a in (v['agent'] for v in tried)))
    for over, words in ((True, tr('停下 %s了，没做完，也没写在等什么：')), (False, tr('%s没动静，可能在等你点允许'))):
        idle = [v for v in busy if v['stuck'] and v not in deaf + tried + lies and
                (v['busy'] is False) == over]
        if idle:      # one line for all: after a restart that is everybody
            out.append(tr('看一下 %s：') % tr('、').join(v['agent']['name'] for v in idle)
                       + words % ago(now() - max(v['since'] for v in idle))
                       + tr('；').join(x for v in idle for x in unfinished(v) if over))
    for v in team:
        for t in rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'",
                      v['agent']['id']):
            what = work.aside(db, t)
            if what and not re.search(r'\d', what[0]) and not (v['busy'] or v['paused']):
                out.append(tr('等你一句话：%s。%s') % (numbered(t), short(what[1], 200)))
    for i in rows(db, "SELECT i.* FROM items i LEFT JOIN tasks t ON t.id = i.task WHERE"
                      " i.disputed = 1 AND i.state != 'closed' AND (i.by_user OR"
                      " coalesce(t.risk, 'high') = 'high')"):
        out.append(tr('定一下：%s（双方谈不拢）') % ('#%d %s' % (i['id'], short(i['title']))))
    for t in rows(db, "SELECT * FROM tasks WHERE state NOT IN ('closed', 'dropped')"):
        c = work.live(db, t['id'])      # until it passes, or there is another version
        bad = c and any(r['verdict'] == 'change' for r in work.verdicts(db, c))
        if bad and (n := work.returned(db, t['id'])) > 2:
            said = one(db, 'SELECT body FROM says WHERE task = ? AND created >= (SELECT'
                       " min(created) FROM reviews WHERE candidate = ? AND verdict = 'change') AND"
                       ' %s ORDER BY id DESC' % base.begins(*work.FOR_USER), t['id'], c['id'])
            out.append(tr('第 %d 次没过审查：%s（%s）。%s') % (n, numbered(t), people.name_of(
                db, t['owner']), short(said[0], 400) if said else tr('它还没写卡在哪')))
    for t in rows(db, "SELECT * FROM tasks WHERE state = 'delivered'"):
        if work.lacking(db, t) > len(work.reviewers(db, t)) and not all(v['paused'] for v in team):
            out.append(tr('再开一个聊天来审：%s（能审它的人不够）') % numbered(t))
    for m in rows(db, "SELECT m.body, a.name FROM mailbox m JOIN agents a ON a.id = m.recipient"
                      " WHERE m.kind = 'user' AND m.open AND a.successor IS NULL AND a.left_at > ?"
                      ' AND NOT EXISTS (SELECT 1 FROM letters l JOIN agents o ON o.id = recipient'
                      " WHERE message = m.id AND (state = 'handled' OR state != 'dropped' AND"
                      ' o.left_at IS NULL)) AND NOT EXISTS (SELECT 1 FROM messages WHERE kind ='
                      " 'user' AND created > a.left_at) GROUP BY m.id", now() - 86400):
        out.append(tr('重发一次：%s 走了，你让它做的没做完：%s') % (m['name'], short(m['body'])))
    return out


def team_line(v):
    a = v['agent']
    parts = [a['name'], tr('、').join(v['roles']) or tr('没定角色')]
    if v['doing']:
        parts.append(tr('在做 ') + tr('、').join(tr('任务 %d') % t['id'] for t in v['doing'][:3]))
    if v['waiting']:
        parts.append(tr('在等：') + short(v['waiting'], 30))
    if v['paused']:
        parts.append(tr('用户叫停中'))
    if v['held']:
        parts.append(tr('额度用完，预计 %s 回来') % base.clock(v['held']))
    else:
        parts.append(tr('额度') + (tr('、').join(tr('%s已用 %d%%%s') % (
            quota.span(r['minutes']), r['used'], quota.money(r) + quota.old(r))
            for r in v['quota']
            if (r['resets'] or now()) >= now()) or tr('未知')))
        parts += [tr('用户放行了') if v['pass'] else tr('别给它大任务')] if v['tight'] else []
    parts.append(tr('在干活') if v['busy'] else (tr('空闲 %s了') if v['busy'] is False else
                                             tr('说不准，%s没动静')) % ago(now() - v['since']))
    return tr('｜').join(parts + [
        tr('收信通') if v['reach'] else tr('收信不通')] * (not v['alone']))


def task_line(db, t):
    left = work.missing(db, t) if t['state'] == 'delivered' else {}
    state = tr('；').join(left.values()) or (
        tr('可以收尾') if t['state'] == 'delivered' else tr(work.STATE[t['state']]))
    owner = people.name_of(db, t['owner']) if t['owner'] else tr('没人接')
    if t['owner'] and one(db, 'SELECT left_at FROM agents WHERE id = ?', t['owner'])[0]:
        owner += tr('（已交班，可以接）')
    return tr('%s%d %s｜%s风险｜%s%s') % (
        '  ' if t['parent'] else '', t['id'], short(t['title']), work.label(work.RISK, t['risk']),
        owner, '' if state == owner else tr('｜') + state)


SECRET = '另一位审查写的。你先写自己的，写完再给你看。'


def secret(db, me, i):
    return bool(me and i['task'] and i['raiser'] != me['id'] and i['kind'] == 'issue'
                and work.hidden(db, me, work.task(db, i['task'])))


def items(db, me, sql, *args, whole=False):
    return ['#%d %s' % (i['id'], tr(SECRET)) if secret(db, me, i) else item_line(
        db, dict(i, body=None) if whole else i, whole) for i in rows(db, sql, *args)]


def item_line(db, i, whole=False):
    kind = work.label(work.KIND, i['kind'])
    if i['severity']:
        kind += '·' + work.label(work.SEVERITY, i['severity'])
    tail = [tr('任务 %d') % i['task']] if i['task'] else []
    t = i['state'] == 'open' and work.doer(db, i['id'])
    tail += [tr('由任务 %d 做') % t['id']] if t and t['state'] not in ('closed', 'dropped') else []
    tail += [tr('等提出的人确认')] if i['state'] == 'fixed' else []
    tail += [tr('有分歧')] if i['disputed'] else []
    tail += [tr('用户定的')] if i['by_user'] else []
    tail += [tr('已经被 #%d 取代') % i['replaced_by']] if i['replaced_by'] else []
    return tr('#%d %s｜%s') % (i['id'], kind, tr('｜').join(
        [i['title'] if whole else short(i['title'])] + tail)) + (
            '\n' + i['body'] if whole and i['body'] else '')


HEAPS = '没修好的', '等确认的', '待办', '决定'
ITEMS = "SELECT *, CASE WHEN state = 'fixed' THEN 1 WHEN kind = 'issue' THEN 0 WHEN kind =" \
        " 'decision' THEN 3 ELSE 2 END AS heap FROM items WHERE state != 'closed' ORDER BY heap," \
        " severity IS NOT 'block', disputed DESC, CASE kind WHEN 'decision' THEN -id ELSE id END"
TASKS = "SELECT * FROM tasks WHERE state NOT IN ('closed', 'dropped')" \
        ' ORDER BY coalesce(parent, id), id'


def heaps(db, me):
    """What is not closed, by what it asks for: in one heap nobody sees what is left to do."""
    lines = list(zip([i['heap'] for i in rows(db, ITEMS)], items(db, me, ITEMS)))
    some = [(tr(h), [x for k, x in lines if k == n]) for n, h in enumerate(HEAPS)]
    return [(h, found) for h, found in some if found]


def page(db, root, me=None, after=''):
    """The one page an agent reads instead of the history. Shrinks lists to stay short."""
    team = [agent_view(db, a) for a in people.team(db)]
    tasks = [task_line(db, t) for t in rows(db, TASKS)]
    mine = [tr('信 %d 给 %s｜%s｜%s') % (
        m['id'], people.name_of(db, m['recipient']),
        tr('读了，没做完') if m['state'] == 'read' else tr('还没读'), short(m['body']))
            for m in rows(db, "SELECT * FROM mailbox WHERE sender = ? AND job IS NULL AND kind ="
                              " 'ask' AND open", me['id'] if me else 0)]
    events = [tr('%s %s：%s') % (
        base.clock(e['at']), people.name_of(db, e['agent']), short(e['body']))
              for e in rows(db, 'SELECT * FROM events ORDER BY id DESC LIMIT 6')]
    open_ = dict(heaps(db, me))
    said = open_.pop(tr('决定'), [])      # the latest are always there, however long the rest is
    parts = [(tr('需要用户'), needs_user(db, team), 'band state'),
             (tr('谁在'), [team_line(v) for v in team], 'band who'),
             (tr('没关闭的任务'), tasks, 'band task list'),
             (tr('现在有效的决定 %d 条，新的在前。这里没列全、你又没看过的，先看一遍：band item list 决定') % len(
                 said), said[:8], None),
             (tr('没关闭的条目：') + tr('、').join('%s %d' % (h, len(x)) for h, x in open_.items()),
              sum(open_.values(), []), 'band item list'),
             (tr('你发出的，还没做完'), mine, None), (tr('最近'), events, None)]
    size = 40
    while True:
        out = [tr('项目 %s（%s）%s') % (
            os.path.basename(root), base.far(root) or root, tr('｜用户叫停中') * bool(
            base.get(db, 'paused') and not (me and me['paused'] == 0)))]
        for title, lines, more in parts:
            if not lines:
                continue
            out.append(tr('%s（%d）') % (title, len(lines)) if more else title)
            out += ['- ' + x for x in lines[:size]]
            if len(lines) > size and more:
                out.append(tr('- 还有 %d 条：%s') % (len(lines) - size, more))
        text = '\n'.join(out)
        if tokens(text + after) <= LIMIT or size <= 3:
            return text
        size -= 3


def message(db, m, again=False):
    """`again`: its reader has had the whole of it before."""
    who = people.name_of(db, m['sender']) if m['sender'] or m['kind'] == 'user' else tr('工具')
    head = tr('信 %d｜%s｜%s') % (m['id'], who, base.clock(m['created']))
    if m['kind'] == 'test':
        return tr('信 %d｜试信：看到就行，不用回。') % m['id']
    if m['kind'] == 'info':
        head += tr('｜只是知会，不用回')
    if m['kind'] == 'user':
        head += tr('｜用户在面板上等回话：band send --re %d "…"') % m['id']
    if m['job']:
        c = one(db, 'SELECT * FROM candidates WHERE id = ?', m['candidate'])
        head += tr('｜') + {'review': tr('请审任务 %d，版本 %s'), 'fix': tr('任务 %d 要修改（%s）'),
                       'close': tr('任务 %d 通过了，请收尾（%s）')}[m['job']] % (m['task'], c and c['version'])
        head += tr('｜详情 band task show %d') % m['task']
    elif m['task']:
        head += tr('｜关于任务 %d') % m['task']
    if m['reply_to']:
        head += tr('｜回复信 %d') % m['reply_to']
    # what it quotes must not look like a letter of its own, least of all like one from the user
    more = m['job'] == 'review' and c and work.since_review(db, m['recipient'], c)
    text = ''.join('\n' + re.sub('(?m)^(?=(信|Letter) *\\d+ *[｜|])', '> ', x)
                   for x in (m['body'], more) if x)
    if again and len(text) > 200:
        text = '\n' + short(text, 80) + tr('\n（上次给你看过，全文：band inbox %d）') % m['id']
    return head + text


def already_done(db, me_id, m):
    """For a letter read earlier: signs that the work was in fact finished."""
    if not m['task']:
        return ''
    c = one(db, 'SELECT * FROM candidates WHERE task = ? AND author = ? AND created >= ?'
                ' ORDER BY id DESC', m['task'], me_id, m['created'])
    return tr('\n  你后来交付过任务 %d（%s），先看看是不是已经做完了') % (m['task'], c['version']) if c else ''


def checks(db, t):
    """[name, passed it] of each who judged the version that is there now. Who only is in the team
    has checked nothing."""
    c = work.live(db, t['id'])
    return [[people.name_of(db, r['reviewer']), r['verdict'] == 'ok']
            for r in (work.verdicts(db, c) if c else ())]


def task_text(db, me, t):
    """First what holds now and who checked it, then what was asked and how it went: that is older,
    and was taken for the state of things."""
    out = [task_line(db, t).strip()] + ([t['title']] if short(t['title']) != t['title'] else [])
    out += [tr('结论：') + t['summary']] if t['summary'] else []
    c, quiet = work.live(db, t['id']), me is not None and work.hidden(db, me, t)
    if c:
        out += [] if quiet else [tr('谁验证过：%s。没列出来的都没给过结论') % tr('、').join(
            '%s %s' % (n, tr('通过') if ok else tr('要求修改')) for n, ok in checks(db, t))
            if checks(db, t) else tr('谁验证过：除了做的人，还没有')]
        out.append(tr('现在的版本：%s（%s）%s') % (
            c['version'] or tr('没有提交号'), people.name_of(db, c['author']),
            '\n' + c['note'] if c['note'] else ''))
        for r in work.verdicts(db, c):
            if quiet:
                out.append(tr('已经有人从「%s」审过，换一个角度。你先写自己的，写完再给你看。') % r['angle'])
                continue
            said = '%s %s' % (people.name_of(db, r['reviewer']),
                              tr('通过') if r['verdict'] == 'ok' else tr('要求修改'))
            said += tr('（角度：%s）') % r['angle'] if r['angle'] else ''
            out.append(said + (tr('：') + r['body'] if r['body'] else ''))
    out += [] if quiet else [item_line(db, i, True) for i in rows(
        db, "SELECT * FROM items WHERE task = ? AND state != 'closed' ORDER BY id", t['id'])]
    out += [tr('负责的文件：') + t['files'].replace('\n', tr('、'))] if t['files'] else []
    out += [tr('工作目录：') + t['workdir']] if t['workdir'] else []
    out += [tr('要做的：') + line for line in items(
        db, me, 'SELECT * FROM items WHERE %s = ? ORDER BY id' % work.DOES, t['id'])]
    out += [tr('当初的要求（%s 写的）：%s') % (base.clock(t['created']), t['body'])] if t['body'] else []
    for s in rows(db, 'SELECT * FROM (SELECT * FROM says WHERE task = ? AND item IS NULL ORDER BY'
                      ' id DESC LIMIT 5) ORDER BY id', t['id']):
        out.append(tr('%s %s：%s') % (base.clock(s['created']), people.name_of(db, s['agent']),
                                 s['body']))
    return '\n'.join(out)
