"""Tasks, delivered versions, reviews, and the items that must not get lost."""
import os
import subprocess

from . import base, mail, people
from .base import Stop, now, one, rows, tx

RISK = {'低': 'low', '一般': 'normal', '高': 'high'}
SEVERITY = {'挡住': 'block', '一般': 'normal', '小': 'minor'}
KIND = {'问题': 'issue', '待办': 'todo', '功能': 'feature', '路线图': 'roadmap', '决定': 'decision'}
NEEDED = {'low': 0, 'normal': 1, 'high': 2}      # reviewers who did not write it
STATE = {'open': '没人接', 'doing': '在做', 'delivered': '已交付', 'closed': '已关闭',
         'dropped': '不做了'}


def key(table, text, what):
    if text in table.values():
        return text
    if text not in table:
        raise Stop('%s只能写：%s' % (what, '、'.join(table)))
    return table[text]


def label(table, value):
    return next(k for k, v in table.items() if v == value)


def running(db, me):
    if mail.paused(db, me):
        raise Stop('用户叫停了。手上的先放下，不认领也不交付；用户点「继续」后会叫醒你。')


def task(db, i):
    row = one(db, 'SELECT * FROM tasks WHERE id = ?', i)
    if not row:
        raise Stop('没有任务 %s' % i)
    return row


def live(db, i):
    return one(db, 'SELECT * FROM candidates WHERE task = ? AND live = 1', i)


# ---- tasks

def add(db, me, title, body=None, risk='一般', files=None, parent=None, role=None):
    if parent:
        task(db, parent)
    with tx(db):
        cur = db.execute(
            'INSERT INTO tasks (title, body, risk, files, parent, role, state, creator, created)'
            " VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
            (title, body, key(RISK, risk, '风险'), '\n'.join(files or []) or None, parent,
             people.role_key(role) if role else None, me['id'], now()))
        base.note(db, me['id'], '新任务 %d：%s' % (cur.lastrowid, title))
    return cur.lastrowid


def _take(db, me, i, workdir, old=None):
    if old is None:
        done = db.execute("UPDATE tasks SET owner = ?, state = 'doing', workdir = ?, claimed = ?"
                          " WHERE id = ? AND owner IS NULL AND state = 'open'",
                          (me['id'], workdir, now(), i)).rowcount
    else:
        done = db.execute('UPDATE tasks SET owner = ?, workdir = ?, claimed = ? WHERE id = ?'
                          " AND owner = ? AND state IN ('doing', 'delivered') AND EXISTS"
                          ' (SELECT 1 FROM agents WHERE id = ? AND seen = ?)',
                          (me['id'], workdir, now(), i, old['id'], old['id'], old['seen'])).rowcount
        if done:
            mail.drop_jobs(db, i, old['id'])
    if done:
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?)', (i, me['id']))
        base.note(db, me['id'], '接了任务 %d' % i + ('（原来是 %s 的）' % old['name'] if old else ''))
    return bool(done)


def claim(db, me, i, workdir):
    running(db, me)
    t = task(db, i)
    if t['state'] in ('closed', 'dropped'):
        raise Stop('任务 %s %s' % (i, STATE[t['state']]))
    if t['owner'] == me['id']:
        return t
    old = None
    if t['owner']:
        old = one(db, 'SELECT * FROM agents WHERE id = ?', t['owner'])
        quiet = people.idle(db, old)
        if not people.gone(db, old):
            raise Stop('任务 %s 是 %s 的，%s。先做别的，或发信问它。' % (
                i, old['name'], '它在等：%s' % old['waiting'] if people.expected(old)
                else '%s前还在动' % base.ago(quiet)))
        people.still_working(db, [t])
    with tx(db):
        if not _take(db, me, i, workdir, old):
            who = people.name_of(db, task(db, i)['owner'])
            raise Stop('任务 %s 刚被 %s 拿走了' % (i, who) if not old else '原来的负责人刚刚又动了，先不接')
    return task(db, i)


def claim_next(db, me, workdir):
    """The oldest open task that fits my roles. Exactly one agent gets each."""
    running(db, me)
    with tx(db):
        t = one(db, "SELECT id FROM tasks WHERE state = 'open' AND (role IS NULL OR role IN"
                    ' (SELECT role FROM roles WHERE agent = ?)) AND NOT EXISTS (SELECT 1 FROM'
                    " tasks c WHERE c.parent = tasks.id AND c.state != 'dropped')"
                    ' ORDER BY id LIMIT 1', me['id'])
        if t:
            _take(db, me, t['id'], workdir)
    return task(db, t['id']) if t else None


def release(db, me, i, why, wrote=True):
    with tx(db):
        _own(db, me, i)
        db.execute("UPDATE tasks SET owner = NULL, state = 'open' WHERE id = ?", (i,))
        if not wrote:
            if one(db, 'SELECT 1 FROM candidates WHERE task = ? AND author = ?', i, me['id']):
                raise Stop('你交付过这个任务，不能说没写过')
            db.execute('DELETE FROM authors WHERE task = ? AND agent = ?', (i, me['id']))
        db.execute('UPDATE candidates SET live = 0 WHERE task = ?', (i,))
        mail.drop_jobs(db, i)
        base.note(db, me['id'], '交出任务 %s：%s' % (i, why))


def _own(db, me, i):
    t = task(db, i)
    if t['owner'] != me['id']:
        raise Stop('任务 %s 现在%s，你不能交付或关闭它。'
                   % (i, '由 %s 负责' % people.name_of(db, t['owner']) if t['owner'] else '没人负责'))
    if t['state'] in ('closed', 'dropped'):
        raise Stop('任务 %s %s' % (i, STATE[t['state']]))
    return t


# ---- versions

def git(folder, *args):
    try:
        r = subprocess.run(['git', '-C', folder] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Stop('git 没跑成：%s' % e)
    return r.returncode, r.stdout.decode('utf-8', 'replace').strip()


def commit_of(folder, text):
    code, sha = git(folder, 'rev-parse', '--verify', '--quiet', '%s^{commit}' % text)
    if code or len(sha) < 40:
        raise Stop('%s 里没有提交 %s' % (folder, text))
    return sha


def deliver(db, me, i, commit, folder, note=None, to=None, answers=()):
    """Record a version and ask for the reviews it needs. The same commit twice is one delivery."""
    running(db, me)
    t = _own(db, me, i)
    folder = t['workdir'] if t['workdir'] and os.path.isdir(t['workdir']) else folder
    if not commit and t['risk'] != 'low':
        raise Stop('要写 --commit：审查要绑定一个完整的提交。')
    sha = commit_of(folder, commit) if commit else None
    dirty = git(folder, 'status', '--porcelain')[1] if commit else ''
    picked = [people.find(db, to)] if to else pick_reviewers(db, me, t)
    with tx(db):
        running(db, one(db, 'SELECT * FROM agents WHERE id = ?', me['id']))
        t = _own(db, me, i)
        mail.handle(db, me['id'], answers)
        old = live(db, i)
        if sha and old and old['version'] == sha:      # said twice: at most ask one more person
            ask = [a for a in picked if to and may_review(db, a['id'], i)
                   and not one(db, "SELECT 1 FROM letters l JOIN messages m ON m.id = l.message"
                                   " WHERE m.candidate = ? AND m.job = 'review' AND"
                                   " l.recipient = ? AND l.state != 'dropped'", old['id'], a['id'])]
            _ask_review(db, me, i, old['id'], ask, note)
            return old, ask, dirty
        db.execute('UPDATE candidates SET live = 0 WHERE task = ? AND live = 1', (i,))
        mail.finish_jobs(db, me['id'], i, ('fix', 'close'))
        mail.drop_jobs(db, i)
        cur = db.execute('INSERT INTO candidates (task, author, version, note, live, created)'
                         ' VALUES (?, ?, ?, ?, 1, ?)', (i, me['id'], sha, note, now()))
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?)', (i, me['id']))
        db.execute("UPDATE tasks SET state = 'delivered' WHERE id = ?", (i,))
        base.note(db, me['id'], '交付任务 %s：%s' % (i, t['title']))
        need = NEEDED[t['risk']]
        ask = [a for a in picked if may_review(db, a['id'], i)][:max(need, 1 if to else 0)]
        ask = ask if need else []
        _ask_review(db, me, i, cur.lastrowid, ask, note)
        return live(db, i), ask, dirty


def _ask_review(db, me, i, candidate, who, note):
    if who:
        mail.post(db, me['id'], [a['id'] for a in who], 'ask', note, task=i,
                  candidate=candidate, job='review')


def may_review(db, agent_id, i):
    return task(db, i)['owner'] != agent_id and not one(
        db, 'SELECT 1 FROM authors WHERE task = ? AND agent = ?', i, agent_id)


def pick_reviewers(db, me, t):
    """Best first: able to answer now, another vendor, plays the review role."""
    if not NEEDED[t['risk']]:
        return []
    scored = []
    for a in people.team(db):
        if a['id'] == me['id'] or not may_review(db, a['id'], t['id']):
            continue
        reading = people.adapter(a).ask('quota', a['session'].split(':', 1)[1]) \
            if a['session'] else None
        away = bool(mail.blocked_until(reading)) or people.gone(db, a)
        scored.append((away, a['provider'] == me['provider'],
                       'review' not in people.roles_of(db, a['id']), a['id'], a))
    return [s[-1] for s in sorted(scored, key=lambda s: s[:4])]


# ---- reviews

def verdicts(db, candidate):
    """The latest word of each reviewer on this exact version."""
    return rows(db, 'SELECT * FROM reviews WHERE candidate = ? AND id IN (SELECT max(id) FROM'
                    ' reviews GROUP BY candidate, reviewer) ORDER BY id', candidate['id'])


def blockers(db, i, raiser=None):
    sql = "SELECT * FROM items WHERE task = ? AND kind = 'issue' AND severity = 'block'" \
          " AND state != 'closed'"
    found = rows(db, sql + ' ORDER BY id', i)
    return [b for b in found if not raiser or people.stands_for(db, raiser, b['raiser'])]


def missing(db, t):
    """What still stands between this task and being accepted, in words; empty means nothing."""
    c = live(db, t['id'])
    if not c:
        return ['还没交付']
    out = []
    said = verdicts(db, c)
    if any(r['verdict'] == 'change' for r in said):
        out.append('%s 要求修改' % '、'.join(people.name_of(db, r['reviewer']) for r in said
                                       if r['verdict'] == 'change'))
    short = NEEDED[t['risk']] - sum(1 for r in said if r['verdict'] == 'ok')
    if short > 0:
        out.append('还欠 %d 份审查' % short)
    stuck = blockers(db, t['id'])
    if stuck:
        out.append('没解决的挡路问题：%s' % '、'.join('#%d' % b['id'] for b in stuck))
    return out


def review(db, me, i, version, ok, body=None, issues=(), closes=(), angle=None):
    running(db, me)
    t = task(db, i)
    if t['risk'] == 'high' and not angle:
        raise Stop('高风险的任务要写 --angle：你从哪个角度审的（两位审查要不同）')
    if not ok and not issues:
        raise Stop('要求修改就得写清问题：--issue "挡住：什么情况下会怎样，怎么重现"')
    parsed = [parse_issue(x) for x in issues]
    with tx(db):
        t, c = task(db, i), live(db, i)
        if not c or t['state'] in ('closed', 'dropped'):
            raise Stop('任务 %s 现在没有等审查的版本' % i)
        if not may_review(db, me['id'], i):
            raise Stop('你写过这个任务，不能审它。')
        if not c['version'] or len(version) < 7 or not c['version'].startswith(version.lower()):
            raise Stop('你审的版本已经不是现在这个了。现在是 %s，请重新看过再下结论。' % c['version'])
        for n in closes:
            close_item(db, me, n, None)
        if ok and blockers(db, i, me['id']):
            raise Stop('你提的挡路问题还没关：%s。确认修好了就加 --close 编号'
                       % '、'.join('#%d' % b['id'] for b in blockers(db, i, me['id'])))
        if ok and any(s == 'block' for s, _ in parsed):
            raise Stop('有挡住的问题就不能通过，去掉 --ok')
        for severity, text in parsed:
            _item(db, me, 'issue', text, None, i, severity)
        db.execute('INSERT INTO reviews (candidate, reviewer, verdict, angle, body, created)'
                   ' VALUES (?, ?, ?, ?, ?, ?)',
                   (c['id'], me['id'], 'ok' if ok else 'change', angle, body, now()))
        mail.finish_jobs(db, me['id'], i, ('review',))
        base.note(db, me['id'], '审了任务 %s：%s' % (i, '通过' if ok else '要改'))
        left = missing(db, t)
        if not ok:
            mail.post(db, me['id'], [t['owner']], 'ask', body, task=i,
                      candidate=c['id'], job='fix')
        elif not left:
            mail.post(db, me['id'], [t['owner']], 'ask', body, task=i,
                      candidate=c['id'], job='close')
    return left


def hidden(db, me, t):
    """High risk: each reviewer writes before reading the other."""
    c = live(db, t['id'])
    return bool(c and t['risk'] == 'high' and may_review(db, me['id'], t['id'])
                and not any(r['reviewer'] == me['id'] for r in verdicts(db, c)))


def close(db, me, i, summary, drop=False):
    summary = (summary or '').strip()
    if not summary:
        raise Stop('写一段小结（不超过 10 行）：做成了什么，留下了什么。')
    if len(summary.splitlines()) > 10:
        raise Stop('小结超过 10 行了，只留结论。')
    with tx(db):
        t = task(db, i)
        if drop and not t['owner'] and t['creator'] == me['id'] and t['state'] == 'open':
            pass
        else:
            _own(db, me, i)
        kids = rows(db, "SELECT id FROM tasks WHERE parent = ? AND state NOT IN"
                        " ('closed', 'dropped')", i)
        if kids:
            raise Stop('还有没关闭的子任务：%s' % '、'.join(str(k[0]) for k in kids))
        left = [] if drop else missing(db, t)
        whole = one(db, 'SELECT 1 FROM tasks WHERE parent = ?', i)
        if whole and left == ['还没交付']:      # all of its work was done in the parts
            left = []
        if left:
            raise Stop('还不能关闭：%s' % '；'.join(left))
        db.execute('UPDATE tasks SET state = ?, closed = ?, summary = ? WHERE id = ?',
                   ('dropped' if drop else 'closed', now(), summary, i))
        mail.finish_jobs(db, me['id'], i, ('close', 'fix'))
        mail.drop_jobs(db, i)
        base.note(db, me['id'], '%s任务 %s：%s' % ('不做' if drop else '完成', i,
                                              summary.splitlines()[0]))


# ---- items: issues, to-dos, features, roadmap, decisions

def parse_issue(text):
    head, sep, rest = text.replace(':', '：', 1).partition('：')
    if sep and head.strip() in SEVERITY and rest.strip():
        return SEVERITY[head.strip()], rest.strip()
    raise Stop('问题要写成「挡住：…」「一般：…」或「小：…」，收到的是：%s' % text)


def _item(db, me, kind, title, body, i, severity=None, by_user=False):
    if i:
        task(db, i)
    return db.execute(
        'INSERT INTO items (kind, severity, title, body, task, raiser, by_user, state, created)'
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)",
        (kind, severity, title, body, i, me['id'], int(by_user), now())).lastrowid


def add_item(db, me, kind, title, body=None, i=None, by_user=False):
    kind = key(KIND, kind, '类别')
    severity = None
    if kind == 'issue':
        severity, title = parse_issue(title)
    with tx(db):
        return _item(db, me, kind, title, body, i, severity, by_user)


def item(db, n):
    row = one(db, 'SELECT * FROM items WHERE id = ?', n)
    if not row:
        raise Stop('没有条目 #%s' % n)
    if row['state'] == 'closed':
        raise Stop('#%s 已经关闭' % n)
    return row


def say(db, me, n, text):
    db.execute('INSERT INTO says (item, agent, body, created) VALUES (?, ?, ?, ?)',
               (n, me['id'], text, now()))


def fixed(db, me, n, text):
    with tx(db):
        if item(db, n)['state'] != 'open':
            raise Stop('#%s 已经标成修好了，等提出的人确认' % n)
        db.execute("UPDATE items SET state = 'fixed' WHERE id = ?", (n,))
        say(db, me, n, '修好了：%s' % text)


def bounce(db, me, n, text):
    """Not fixed after all. Returns how often this happened."""
    with tx(db):
        row = item(db, n)
        if row['state'] != 'fixed':
            raise Stop('#%s 还没标成修好' % n)
        if not people.stands_for(db, me['id'], row['raiser']):
            raise Stop('#%s 由提出的人确认：%s' % (n, people.name_of(db, row['raiser'])))
        db.execute("UPDATE items SET state = 'open', bounced = bounced + 1 WHERE id = ?", (n,))
        say(db, me, n, '没修好：%s' % text)
    return row['bounced'] + 1


def dispute(db, me, n, text):
    with tx(db):
        item(db, n)
        db.execute('UPDATE items SET disputed = 1 WHERE id = ?', (n,))
        say(db, me, n, text)


def close_item(db, me, n, why, by_user=False):
    """Whoever raised an issue confirms it is gone; a user's decision only ends by the user."""
    row = item(db, n)
    if row['by_user'] and not by_user:
        raise Stop('#%s 是用户的决定，只有用户说了才能关（加 --user）' % n)
    if row['kind'] == 'issue' and not by_user \
            and not people.stands_for(db, me['id'], row['raiser']):
        raise Stop('#%s 由提出的人确认关闭：%s' % (n, people.name_of(db, row['raiser'])))
    db.execute("UPDATE items SET state = 'closed', closed = ? WHERE id = ?", (now(), n))
    if why:
        say(db, me, n, why)


def replace_item(db, me, n, title):
    """Items are never edited: a new one takes the place of the old."""
    with tx(db):
        row = item(db, n)
        severity = row['severity']
        if row['kind'] == 'issue':
            severity, title = parse_issue(title)
            if not people.stands_for(db, me['id'], row['raiser']):
                raise Stop('#%s 只有提出的人能改写：%s' % (n, people.name_of(db, row['raiser'])))
        if row['by_user']:
            raise Stop('#%s 是用户的决定，不能替用户改写' % n)
        new = _item(db, me, row['kind'], title, row['body'], row['task'], severity)
        db.execute("UPDATE items SET state = 'closed', closed = ?, replaced_by = ? WHERE id = ?",
                   (now(), new, n))
    return new
