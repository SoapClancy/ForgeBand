"""What is going on, computed from the database and the chats' own files. Read only."""
import os
import re

from . import base, mail, people, quota, work
from .base import ago, now, one, rows

LIMIT = 1900      # estimated tokens for the page an agent reads


def tokens(text):
    wide = len(re.findall(r'[\u2e80-\uffff]', text))
    return wide + (len(text) - wide) / 3.8


def short(text, size=60):
    text = ' '.join((text or '').split())
    return text if len(text) <= size else text[:size - 1] + '…'


def agent_view(db, a):
    quiet = people.idle(db, a)
    doing = rows(db, "SELECT id, title, claimed FROM tasks WHERE owner = ? AND state = 'doing'",
                 a['id'])
    owes = one(db, "SELECT count(*) FROM letters l JOIN messages m ON m.id = l.message WHERE"
                   " l.recipient = ? AND l.state = 'read' AND m.kind IN ('ask', 'user')",
               a['id'])[0]
    return {'agent': a, 'quiet': quiet, 'doing': doing, 'owes': owes,
            'roles': [people.role_cards()[r][0] for r in people.roles_of(db, a['id'])
                      if r in people.role_cards()],
            'unread': mail.unread(db, a['id']), 'reach': mail.reachable(db, a),
            'waiting': a['waiting'] if people.expected(a) else None,
            'paused': mail.paused(db, a), 'held': quota.until(db, a),
            'tight': bool(quota.advice(db, a)),
            'stuck': bool((doing or owes) and quiet >= people.IDLE and not people.expected(a))}


def mood(db, v):
    """One word for the colour, a few for the person: what is this chat doing right now?"""
    if v['paused']:
        since = max(float(p) for p in (v['agent']['paused'], base.get(db, 'paused')) if p)
        told = v['agent']['seen'] > since or v['quiet'] >= 120
        return ('off', '已停下') if told else ('wait', '还没停，要等它做完这一步')
    if v['held']:
        return 'wait', '额度用完，预计 %s 回来' % base.clock(v['held'])
    if v['waiting']:
        return 'wait', '在等：' + short(v['waiting'], 40)
    if v['stuck']:
        return 'bad', '手上有事，但 %s没动过' % ago(v['quiet'])
    if v['doing'] or v['quiet'] < 120:
        return 'busy', '在干活'
    return ('idle', '空闲，叫得醒') if v['reach'] else ('off', '空闲，收不到信')


def waits_for(db, t):
    """Whose review a delivered task is waiting for."""
    who = rows(db, "SELECT DISTINCT a.name FROM letters l JOIN messages m ON m.id = l.message"
                   " JOIN candidates c ON c.id = m.candidate JOIN agents a ON a.id = l.recipient"
                   " WHERE m.task = ? AND m.job = 'review' AND c.live = 1 AND l.state IN"
                   " ('stored', 'notified', 'read')", t['id'])
    return [w[0] for w in who]


STEPS = """
SELECT closed AS at, owner AS who, title, CASE state WHEN 'closed' THEN '做完了' ELSE '不做了' END
  AS what, summary AS more FROM tasks WHERE closed IS NOT NULL
UNION ALL SELECT c.created, c.author, t.title, '交付审查', c.note FROM candidates c
  JOIN tasks t ON t.id = c.task WHERE t.risk != 'low'
UNION ALL SELECT r.created, r.reviewer, t.title, CASE r.verdict WHEN 'ok' THEN '审查通过'
  ELSE '要求修改' END, r.body FROM reviews r JOIN candidates c ON c.id = r.candidate
  JOIN tasks t ON t.id = c.task ORDER BY at DESC LIMIT 12"""


def snapshot(db, root, about):
    """Everything the dashboard shows of one project, as plain data in plain words."""
    team = [agent_view(db, a) for a in people.team(db)]
    agents = []
    for v in team:
        a = v['agent']
        colour, words = mood(db, v)
        agents.append({
            'name': a['name'], 'provider': a['provider'], 'roles': v['roles'], 'mood': colour,
            'words': words, 'quiet': None if a['left_at'] else round(v['quiet']),
            'reach': v['reach'], 'proven': bool(a['wake_ok']), 'unread': v['unread'],
            'woken': a['wake_count'], 'about': about(a), 'account': quota.account(a),
            'quota': [dict(r) for r in quota.known(db, a)],
            'doing': [{'title': t['title'], 'since': now() - (t['claimed'] or now())}
                      for t in v['doing']]})
    tasks = []
    for t in rows(db, TASKS):
        left = work.missing(db, t) if t['state'] == 'delivered' else []
        tasks.append({'title': t['title'], 'owner': t['owner'] and people.name_of(db, t['owner']),
                      'state': t['state'], 'part': bool(t['parent']), 'waits': waits_for(db, t),
                      'ready': t['state'] == 'delivered' and not left,
                      'fix': any('修改' in x for x in left)})
    disputes = [{'title': i['title'], 'says': [
        {'who': people.name_of(db, s['agent']), 'body': s['body']} for s in rows(
            db, 'SELECT * FROM says WHERE item = ? ORDER BY id DESC LIMIT 2', i['id'])][::-1]}
        for i in rows(db, "SELECT * FROM items WHERE disputed = 1 AND state != 'closed'")]
    count = {k: n for k, n in rows(
        db, "SELECT kind, count(*) FROM items WHERE state != 'closed' GROUP BY kind")}
    return {'name': os.path.basename(root), 'path': root, 'paused': bool(base.get(db, 'paused')),
            'needs': needs_user(db, team), 'agents': agents, 'tasks': tasks, 'sent': sent(db),
            'disputes': disputes, 'open': {work.label(work.KIND, k): n for k, n in count.items()
                                           if k != 'decision'},
            'agreed': [i['title'] for i in rows(
                db, "SELECT title FROM items WHERE state != 'closed' AND kind = 'decision'"
                    ' ORDER BY id DESC LIMIT 5')],
            'steps': [{'at': s['at'], 'who': people.name_of(db, s['who']), 'title': s['title'],
                       'what': s['what'], 'more': short(s['more'], 200)} for s in rows(db, STEPS)]}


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


def needs_user(db, team):
    """Only what the user alone can do or decide."""
    out = []
    for v in team:
        a, name = v['agent'], v['agent']['name']
        if v['held'] or v['paused']:
            continue
        if v['unread'] and a['wake_count'] >= mail.TRIES:
            out.append('点一下 %s：叫了 %d 次没反应%s' % (
                name, a['wake_count'], '（%s）' % short(a['wake_error']) if a['wake_error'] else ''))
        elif v['unread'] and not v['reach'] and v['quiet'] >= people.IDLE:
            out.append('点一下 %s：有 %d 封信，但它收不到' % (name, v['unread']))
        elif v['stuck']:
            out.append('看一下 %s：手上有事，%s没动，可能在等你点允许' % (name, ago(v['quiet'])))
    for i in rows(db, "SELECT * FROM items WHERE disputed = 1 AND state != 'closed'"):
        risk = one(db, 'SELECT risk FROM tasks WHERE id = ?', i['task']) if i['task'] else None
        if risk and risk[0] == 'high':
            out.append('定一下 #%d：%s（双方谈不拢，任务风险高）' % (i['id'], short(i['title'])))
    return out


def team_line(v):
    a = v['agent']
    parts = [a['name'], '、'.join(v['roles']) or '没定角色']
    if v['doing']:
        parts.append('在做 ' + '、'.join('任务 %d' % t['id'] for t in v['doing'][:3]))
    if v['waiting']:
        parts.append('在等：' + short(v['waiting'], 30))
    if v['paused']:
        parts.append('用户叫停中')
    if v['held']:
        parts.append('额度用完，预计 %s 回来' % base.clock(v['held']))
    elif v['tight']:
        parts.append('额度快用完，别给它大任务')
    parts.append('%s前动过' % ago(v['quiet']))
    parts.append('收信' + ('通' if v['reach'] else '不通'))
    return '｜'.join(parts)


def task_line(db, t):
    left = work.missing(db, t) if t['state'] == 'delivered' else []
    state = '；'.join(left) or ('可以收尾' if t['state'] == 'delivered' else work.STATE[t['state']])
    owner = people.name_of(db, t['owner']) if t['owner'] else '没人接'
    return '%s%d %s｜%s风险｜%s%s' % (
        '  ' if t['parent'] else '', t['id'], short(t['title']), work.label(work.RISK, t['risk']),
        owner, '' if state == owner else '｜' + state)


def item_line(i):
    kind = work.label(work.KIND, i['kind'])
    if i['severity']:
        kind += '·' + work.label(work.SEVERITY, i['severity'])
    tail = ['任务 %d' % i['task']] if i['task'] else []
    tail += ['等提出的人确认'] if i['state'] == 'fixed' else []
    tail += ['有分歧'] if i['disputed'] else []
    tail += ['用户定的'] if i['by_user'] else []
    return '#%d %s｜%s' % (i['id'], kind, '｜'.join([short(i['title'])] + tail))


ITEMS = "SELECT * FROM items WHERE state != 'closed' ORDER BY severity IS NOT 'block'," \
        " disputed DESC, kind != 'issue', id"
TASKS = "SELECT * FROM tasks WHERE state NOT IN ('closed', 'dropped')" \
        ' ORDER BY coalesce(parent, id), id'


def page(db, root):
    """The one page an agent reads instead of the history. Shrinks lists to stay short."""
    team = [agent_view(db, a) for a in people.team(db)]
    tasks = [task_line(db, t) for t in rows(db, TASKS)]
    items = [item_line(i) for i in rows(db, ITEMS)]
    events = ['%s %s：%s' % (base.clock(e['at']), people.name_of(db, e['agent']), short(e['body']))
              for e in rows(db, 'SELECT * FROM events ORDER BY id DESC LIMIT 6')]
    parts = [('需要用户', needs_user(db, team), 'band state'),
             ('谁在', [team_line(v) for v in team], 'band who'),
             ('没关闭的任务', tasks, 'band task list'),
             ('没关闭的条目', items, 'band item list'), ('最近', events, None)]
    size = 40
    while True:
        out = ['项目 %s（%s）%s' % (os.path.basename(root), root,
                                '｜用户叫停中' if base.get(db, 'paused') else '')]
        for title, lines, more in parts:
            if not lines:
                continue
            out.append('%s（%d）' % (title, len(lines)) if more else title)
            out += ['- ' + x for x in lines[:size]]
            if len(lines) > size and more:
                out.append('- 还有 %d 条：%s' % (len(lines) - size, more))
        text = '\n'.join(out)
        if tokens(text) <= LIMIT or size <= 3:
            return text
        size -= 3


def message(db, m):
    head = '信 %d｜%s｜%s' % (m['id'], people.name_of(db, m['sender']), base.clock(m['created']))
    if m['kind'] == 'test':
        return '信 %d｜试信：说明你叫得醒。不用回。' % m['id']
    if m['kind'] == 'info':
        head += '｜只是知会，不用回'
    if m['job']:
        c = one(db, 'SELECT version FROM candidates WHERE id = ?', m['candidate'])
        head += '｜' + {'review': '请审任务 %d，版本 %s', 'fix': '任务 %d 要修改（%s）',
                       'close': '任务 %d 通过了，请收尾（%s）'}[m['job']] % (m['task'], c and c[0])
        head += '｜详情 band task show %d' % m['task']
    elif m['task']:
        head += '｜关于任务 %d' % m['task']
    if m['reply_to']:
        head += '｜回复信 %d' % m['reply_to']
    return head + ('\n' + m['body'] if m['body'] else '')


def already_done(db, me_id, m):
    """For a letter read earlier: signs that the work was in fact finished."""
    if not m['task']:
        return ''
    c = one(db, 'SELECT * FROM candidates WHERE task = ? AND author = ? AND created >= ?'
                ' ORDER BY id DESC', m['task'], me_id, m['created'])
    return '\n  你后来交付过任务 %d（%s），先看看是不是已经做完了' % (m['task'], c['version']) if c else ''


def task_text(db, me, t):
    out = [task_line(db, t).strip()]
    if t['body']:
        out.append(t['body'])
    if t['files']:
        out.append('负责的文件：' + '、'.join(t['files'].split('\n')))
    if t['workdir']:
        out.append('工作目录：' + t['workdir'])
    c = work.live(db, t['id'])
    if c:
        out.append('现在的版本：%s（%s）%s' % (c['version'], people.name_of(db, c['author']),
                                        '\n' + c['note'] if c['note'] else ''))
        secret = me is not None and work.hidden(db, me, t)
        for r in work.verdicts(db, c):
            if secret:
                out.append('已经有别人审过。你先写自己的，写完再给你看。')
                break
            said = '%s %s' % (people.name_of(db, r['reviewer']),
                              '通过' if r['verdict'] == 'ok' else '要求修改')
            said += '（角度：%s）' % r['angle'] if r['angle'] else ''
            out.append(said + ('：' + r['body'] if r['body'] else ''))
        if secret:
            return '\n'.join(out)
    out += [item_line(i) for i in rows(
        db, "SELECT * FROM items WHERE task = ? AND state != 'closed' ORDER BY id", t['id'])]
    if t['summary']:
        out.append('小结：' + t['summary'])
    return '\n'.join(out)
