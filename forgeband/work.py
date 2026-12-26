"""Tasks, delivered versions, reviews, and the items that must not get lost."""
import os
import re
import subprocess

from . import base, mail, people, quota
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
    risk = key(RISK, risk, '风险')
    if parent:      # closing the parts can close the whole: they need no fewer reviews than it
        risk = max(risk, task(db, parent)['risk'], key=NEEDED.get)
    with tx(db):
        cur = db.execute(
            'INSERT INTO tasks (title, body, risk, files, parent, role, state, creator, created)'
            " VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
            (title, body, risk, '\n'.join(files or []) or None, parent,
             people.role_key(role) if role else None, me['id'], now()))
        base.note(db, me['id'], '新任务 %d：%s' % (cur.lastrowid, title))
    return cur.lastrowid


def tell(db, me, i, text):
    """A note that stays with the task: the plan, what is half done, where the work lies."""
    db.execute('INSERT INTO says (task, agent, body, created) VALUES (?, ?, ?, ?)',
               (i, me['id'], text, now()))


def settle(db, me, i):
    """The last obstacle may just have gone: then the owner has to hear that it can finish."""
    t = task(db, i)
    if t['state'] == 'delivered' and not missing(db, t) and t['owner'] != me['id'] and not one(
            db, "SELECT 1 FROM letters l JOIN messages m ON m.id = l.message WHERE m.job = 'close'"
                " AND m.task = ? AND l.state IN ('stored', 'notified', 'read')", i):
        mail.post(db, me['id'], [t['owner']], 'ask', None, task=i,
                  candidate=live(db, i)['id'], job='close')


def _take(db, me, i, workdir, old=None):
    was = task(db, i)['workdir']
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
            mail.post(db, me['id'], [old['id']], 'info', '我接手了任务 %d，你先停下。' % i, task=i)
            tell(db, me, i, '从 %s 接手。它的工作目录：%s，先看里面有没有没提交的改动。'
                 % (old['name'], was))
    if done:
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?, ?)', (i, me['id'], now()))
        base.note(db, me['id'], '接了任务 %d' % i + ('（原来是 %s 的）' % old['name'] if old else ''))
    return bool(done)


def claim(db, me, i, workdir):
    running(db, me)
    t = task(db, i)
    if t['state'] in ('closed', 'dropped'):
        raise Stop('任务 %s %s' % (i, STATE[t['state']]))
    if t['owner'] == me['id']:      # said again from another folder: that is where it works now
        db.execute('UPDATE tasks SET workdir = ? WHERE id = ?', (workdir, i))
        return task(db, i)
    old = None
    if t['owner']:
        old = one(db, 'SELECT * FROM agents WHERE id = ?', t['owner'])
        if not mail.gone(db, old):
            raise Stop('任务 %s 是 %s 的，%s。先做别的，或发信问它：一小时没回就能接。' % (
                i, old['name'], '它在等：%s' % old['waiting'] if people.expected(old)
                else '%s前动过' % base.ago(people.idle(db, old))))
        if not old['left_at']:
            people.still_working(db, [t])
    with tx(db):
        if not _take(db, me, i, workdir, old):
            who = people.name_of(db, task(db, i)['owner'])
            raise Stop('任务 %s 刚被 %s 拿走了' % (i, who) if not old else '原来的负责人刚刚又动了，先不接')
    return task(db, i)


def claim_next(db, me, workdir):
    """The oldest task without an owner in the team that fits my roles. Only one gets it."""
    running(db, me)
    with tx(db):
        t = one(db, "SELECT id, owner FROM tasks WHERE (state = 'open' OR state = 'doing' AND"
                    ' owner IN (SELECT id FROM agents WHERE left_at IS NOT NULL))'
                    ' AND (role IS NULL OR role IN (SELECT role FROM roles WHERE agent = ?)) AND'
                    ' NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent = tasks.id AND c.state'
                    " NOT IN ('closed', 'dropped')) ORDER BY id LIMIT 1", me['id'])
        if t:
            _take(db, me, t['id'], workdir, t['owner'] and one(
                db, 'SELECT * FROM agents WHERE id = ?', t['owner']))
    return task(db, t['id']) if t else None


def release(db, me, i, why, wrote=True):
    with tx(db):
        mine = task(db, i)['owner'] == me['id']
        if not wrote:      # only takes back this claim, not what was written in an earlier one
            if one(db, 'SELECT 1 FROM candidates WHERE task = ? AND author = ?', i, me['id']):
                raise Stop('你交付过这个任务，不能说没写过')
            db.execute('DELETE FROM authors WHERE task = ? AND agent = ? AND at >= ?',
                       (i, me['id'], task(db, i)['claimed'] if mine else 0))
        if not (mine or wrote):
            return tell(db, me, i, '声明没写过这个任务：%s' % why)
        _own(db, me, i)
        db.execute("UPDATE tasks SET owner = NULL, state = 'open' WHERE id = ?", (i,))
        tell(db, me, i, '交出来时说：%s（工作目录 %s）' % (why, task(db, i)['workdir']))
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


def commit_of(folders, text):
    """(folder, full number). A name like HEAD must mean the same commit wherever it is known."""
    found = {}
    for d in folders:
        code, sha = git(d, 'rev-parse', '--verify', '--quiet', '%s^{commit}' % text)
        if not code and len(sha) >= 40:
            found.setdefault(sha, d)
    if not found:
        raise Stop('%s 里没有提交 %s' % ('、'.join(folders), text))
    if len(found) > 1:
        raise Stop('%s 在两个文件夹里不是同一个提交：\n%s\n写完整的提交号。' % (text, '\n'.join(
            '%s %s（%s）' % (sha, git(d, 'log', '-1', '--format=%s', sha)[1], d)
            for sha, d in found.items())))
    sha, folder = found.popitem()
    here = [d for d in folders if git(d, 'rev-parse', 'HEAD')[1] == sha]
    return here[0] if here else folder, sha


def deliver(db, me, i, commit, folder, note=None, to=None, answers=()):
    """Record a version and ask for the reviews it needs. The same commit twice is one delivery."""
    running(db, me)
    t = _own(db, me, i)
    root = os.path.dirname(os.path.dirname(db.execute('PRAGMA database_list').fetchone()[2]))
    folders = [folder] if base.find_root(folder)[0] == root else []
    if t['workdir'] and os.path.isdir(t['workdir']) and t['workdir'] not in folders:
        folders.append(t['workdir'])
    if not commit and t['risk'] != 'low':
        raise Stop('要写 --commit：审查要绑定一个完整的提交。')
    folder, sha = commit_of(folders or [root], commit) if commit else (t['workdir'], None)
    dirty = git(folder, 'status', '--porcelain')[1] if commit else ''
    picked = pick_reviewers(db, me, t)
    if to:
        first = people.find(db, to)
        if not may_review(db, first['id'], i):
            raise Stop('%s 写过这个任务，不能审它。' % first['name'])
        picked = [first] + [a for a in picked if a['id'] != first['id']]
    with tx(db):
        running(db, one(db, 'SELECT * FROM agents WHERE id = ?', me['id']))
        t = _own(db, me, i)
        if one(db, "SELECT 1 FROM letters l JOIN messages m ON m.id = l.message WHERE m.job ="
                   " 'fix' AND m.task = ? AND l.recipient = ? AND l.state IN ('stored',"
                   " 'notified')", i, me['id']):
            raise Stop('有人要求修改任务 %s，你还没看。先运行 band inbox，看完再交付。' % i)
        mail.handle(db, me['id'], answers)
        old = live(db, i)
        if sha and old and old['version'] == sha:      # said twice: at most ask one more person
            ask = [a for a in picked[:1] if to and may_review(db, a['id'], i)
                   and not one(db, "SELECT 1 FROM letters l JOIN messages m ON m.id = l.message"
                                   " WHERE m.candidate = ? AND m.job = 'review' AND"
                                   " l.recipient = ? AND l.state NOT IN ('dropped', 'handled')",
                                   old['id'], a['id'])]
            _ask_review(db, me, i, old['id'], ask, note)
            return old, ask, dirty
        db.execute('UPDATE candidates SET live = 0 WHERE task = ? AND live = 1', (i,))
        mail.finish_jobs(db, me['id'], i, 'fix', 'close')
        mail.drop_jobs(db, i)
        db.execute("UPDATE items SET state = 'fixed' WHERE task = ? AND severity = 'block'"
                   " AND state = 'open' AND raiser != ?", (i, me['id']))
        db.execute('UPDATE agents SET waiting = NULL, waiting_until = NULL WHERE id = ?',
                   (me['id'],))
        cur = db.execute('INSERT INTO candidates (task, author, version, note, live, created)'
                         ' VALUES (?, ?, ?, ?, 1, ?)', (i, me['id'], sha, note, now()))
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?, ?)', (i, me['id'], now()))
        db.execute("UPDATE tasks SET state = 'delivered', workdir = ? WHERE id = ?", (folder, i))
        base.note(db, me['id'], '交付任务 %s：%s' % (i, t['title']))
        need = max(NEEDED[t['risk']], 1 if to else 0)
        raised = {people.heir(db, b['raiser']) for b in blockers(db, i)}
        ask = [a for a in picked if may_review(db, a['id'], i)]
        ask = [a for n, a in enumerate(ask) if n < need or a['id'] in raised]
        _ask_review(db, me, i, cur.lastrowid, ask, note)
        return live(db, i), ask, dirty


def _ask_review(db, me, i, candidate, who, note):
    if who:
        mail.post(db, me['id'], [a['id'] for a in who], 'ask', note, task=i,
                  candidate=candidate, job='review')


def wrote(db, agent_id, i):
    return bool(one(db, 'SELECT 1 FROM authors WHERE task = ? AND agent = ?', i, agent_id))


def may_review(db, agent_id, i):
    """Not what it wrote. A part of the whole does not count: others have reviewed that part."""
    return task(db, i)['owner'] != agent_id and not wrote(db, agent_id, i)


def pick_reviewers(db, me, t):
    """Best first: able to answer now, raised something, no share in it, another vendor, role."""
    if not NEEDED[t['risk']]:
        return []
    scored, raised = [], {people.heir(db, b['raiser']) for b in blockers(db, t['id'])}
    for a in people.team(db):
        if a['id'] == me['id'] or not may_review(db, a['id'], t['id']):
            continue
        away = bool(quota.until(db, a)) or mail.paused(db, a) or mail.gone(db, a)
        part = bool(one(db, 'SELECT 1 FROM authors a JOIN tasks t ON t.id = a.task WHERE'
                            ' t.parent = ? AND a.agent = ?', t['id'], a['id']))
        scored.append((away, a['id'] not in raised, part, a['provider'] == me['provider'],
                       'review' not in people.roles_of(db, a['id']), a['id'], a))
    return [s[-1] for s in sorted(scored, key=lambda s: s[:-1])]


# ---- reviews

def verdicts(db, candidate):
    """The latest word of each reviewer on this exact version (or of who speaks for it now)."""
    last = {people.heir(db, r['reviewer']): r for r in rows(
        db, 'SELECT * FROM reviews WHERE candidate = ? ORDER BY id', candidate['id'])}
    return sorted(last.values(), key=lambda r: r['id'])


def blockers(db, i, raiser=None):
    sql = "SELECT * FROM items WHERE task = ? AND kind = 'issue' AND severity = 'block'" \
          " AND state != 'closed'"
    found = rows(db, sql + ' ORDER BY id', i)
    return [b for b in found if not raiser or people.heir(db, b['raiser']) == raiser]


def objects(db, t, r):
    """A demand for changes holds as long as something that reviewer raised is still open."""
    return r['verdict'] == 'change' and any(
        people.heir(db, i['raiser']) == people.heir(db, r['reviewer']) for i in rows(
            db, "SELECT raiser FROM items WHERE task = ? AND kind = 'issue' AND state != 'closed'",
            t['id']))


def asked(db, t):
    """Whose review of the present version is still to come."""
    c = live(db, t['id'])
    return [r[0] for r in rows(
        db, 'SELECT DISTINCT a.name FROM letters l JOIN messages m ON m.id = l.message JOIN agents'
            " a ON a.id = l.recipient WHERE m.candidate = ? AND m.job = 'review' AND a.left_at IS"
            " NULL AND l.state IN ('stored', 'notified', 'read')", c['id'] if c else 0)]


def missing(db, t):
    """What still stands between this task and being accepted, in words; empty means nothing."""
    c = live(db, t['id'])
    said, out = verdicts(db, c) if c else [], [] if c else ['还没交付']
    if any(objects(db, t, r) for r in said):
        out.append('%s 要求修改' % '、'.join(people.name_of(db, r['reviewer']) for r in said
                                       if objects(db, t, r)))
    short = NEEDED[t['risk']] - sum(1 for r in said if r['verdict'] == 'ok')
    if c and short > 0:
        who = '、'.join(asked(db, t))
        out.append('还欠 %d 份审查（%s）' % (short, '在等 ' + who if who else '没人在审'))
    stuck = blockers(db, t['id'])
    if stuck:
        out.append('没解决的挡路问题：%s' % '、'.join('#%d' % b['id'] for b in stuck))
        lost = [b['id'] for b in stuck if mail.gone(db, one(
            db, 'SELECT * FROM agents WHERE id = ?', people.heir(db, b['raiser'])))]
        if lost:
            out.append('提出 #%d 的人不在了，由没写过它的人确认：band item close %d "怎么确认的"'
                       % (lost[0], lost[0]))
    return out


def review(db, me, i, version, ok, body=None, issues=(), closes=(), angle=None):
    running(db, me)
    t = task(db, i)
    if t['risk'] == 'high' and not angle:
        raise Stop('高风险的任务要写 --angle：你从哪个角度审的（两位审查要不同）')
    if not ok and not issues and not blockers(db, i, me['id']):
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
        if t['risk'] == 'high' and any(r['angle'] == angle and people.heir(
                db, r['reviewer']) != me['id'] for r in verdicts(db, c)):
            raise Stop('已经有人从「%s」审过了，换一个角度。' % angle)
        for n in closes:
            _close(db, me, n, None)
        if ok and blockers(db, i, me['id']):
            raise Stop('你提的挡路问题还没关：%s。确认修好了就加 --close 编号'
                       % '、'.join('#%d' % b['id'] for b in blockers(db, i, me['id'])))
        if ok and any(s == 'block' for s, _ in parsed):
            raise Stop('有挡住的问题就不能通过，去掉 --ok')
        for b in blockers(db, i, me['id']):      # still there although it was said to be fixed
            db.execute("UPDATE items SET state = 'open', bounced = bounced + 1 WHERE id = ?"
                       " AND state = 'fixed'", (b['id'],))
        for severity, text in parsed:
            _item(db, me, 'issue', text, None, i, severity)
        db.execute('INSERT INTO reviews (candidate, reviewer, verdict, angle, body, created)'
                   ' VALUES (?, ?, ?, ?, ?, ?)',
                   (c['id'], me['id'], 'ok' if ok else 'change', angle, body, now()))
        mail.finish_jobs(db, me['id'], i, 'review')
        base.note(db, me['id'], '审了任务 %s：%s' % (i, '通过' if ok else '要改'))
        left = missing(db, t)
        if not ok:
            mail.post(db, me['id'], [t['owner']], 'ask', body, task=i,
                      candidate=c['id'], job='fix')
        settle(db, me, i)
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
        if one(db, "SELECT 1 FROM tasks WHERE parent = ? AND state = 'closed' AND NOT EXISTS"
                   ' (SELECT 1 FROM candidates WHERE task = ?)', i, i):
            left = [x for x in left if x != '还没交付']      # all of it was reviewed in the parts
        if left:
            raise Stop('还不能关闭：%s' % '；'.join(left))
        db.execute('UPDATE tasks SET state = ?, closed = ?, summary = ? WHERE id = ?',
                   ('dropped' if drop else 'closed', now(), summary, i))
        mail.finish_jobs(db, me['id'], i, 'close', 'fix')
        mail.drop_jobs(db, i)
        db.execute('UPDATE agents SET waiting = NULL, waiting_until = NULL WHERE id = ?',
                   (me['id'],))
        base.note(db, me['id'], '%s任务 %s：%s' % ('不做' if drop else '完成', i,
                                              summary.splitlines()[0]))
        whole = one(db, "SELECT * FROM tasks WHERE id = ? AND state = 'doing' AND NOT EXISTS"
                        ' (SELECT 1 FROM tasks c WHERE c.parent = tasks.id AND c.state NOT IN'
                        " ('closed', 'dropped'))", t['parent'])
        if whole and whole['owner'] != me['id']:
            mail.post(db, me['id'], [whole['owner']], 'ask', '子任务都关了，接着把任务 %d 收尾。'
                      % whole['id'], task=whole['id'])


# ---- items: issues, to-dos, features, roadmap, decisions

def parse_issue(text):
    head, *rest = re.split('[:：]', text, 1)
    if head.strip() in SEVERITY and rest and rest[0].strip():
        return SEVERITY[head.strip()], rest[0].strip()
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


def may_confirm(db, me, row):
    """Who may say that an issue is gone: who raised it. If that chat is no longer there, anyone
    who may review the task; never the author, not even in the place of the one who raised it."""
    who, i = people.heir(db, row['raiser']), row['task']
    able = who == row['raiser'] or not i or not wrote(db, who, i)
    if who == me['id']:
        return able
    return (not able or mail.gone(db, one(db, 'SELECT * FROM agents WHERE id = ?', who))) and (
        not i or may_review(db, me['id'], i))


def confirm(db, me, row):
    if not may_confirm(db, me, row):
        raise Stop('#%s 由提出的人确认：%s。它不在了的话，由另一个没写过这个任务的来确认。' % (
            row['id'], people.name_of(db, people.heir(db, row['raiser']))))


def bounce(db, me, n, text):
    """Not fixed after all. Returns how often this happened."""
    with tx(db):
        row = item(db, n)
        confirm(db, me, row)
        db.execute("UPDATE items SET state = 'open', bounced = bounced + 1 WHERE id = ?", (n,))
        say(db, me, n, '没修好：%s' % text)
    return row['bounced'] + 1


def dispute(db, me, n, text):
    with tx(db):
        row = item(db, n)
        db.execute('UPDATE items SET disputed = 1 WHERE id = ?', (n,))
        say(db, me, n, text)
        owner = row['task'] and task(db, row['task'])['owner']
        other = {people.heir(db, i) for i in (row['raiser'], owner) if i} - {me['id']}
        silent = [i for i in other if not one(
            db, 'SELECT 1 FROM says WHERE item = ? AND agent = ?', n, i)]
        if silent:
            mail.post(db, me['id'], silent, 'ask', '#%d 有分歧：%s\n你也写一句：band item dispute %d'
                      ' "…"' % (n, text, n), task=row['task'])


def decide(db, me, n, why):
    """Both sides have written: the owner settles what can be undone. High risk is the user's."""
    with tx(db):
        row = item(db, n)
        t = row['task'] and task(db, row['task'])
        if not t or t['risk'] == 'high' or row['by_user']:
            raise Stop('#%s 要由用户定。' % n)
        if t['owner'] != me['id']:
            raise Stop('由任务负责人定：%s' % people.name_of(db, t['owner']))
        if one(db, 'SELECT count(DISTINCT agent) FROM says WHERE item = ?', n)[0] < 2 \
                or not row['disputed']:
            raise Stop('先各写一句：band item dispute %s "…"。双方都写了才能定。' % n)
        db.execute("UPDATE items SET state = 'closed', closed = ? WHERE id = ?", (now(), n))
        say(db, me, n, '负责人定了：%s' % why)
        c, who = live(db, t['id']), people.heir(db, row['raiser'])
        if c and missing(db, t) and who in [a['id'] for a in people.team(db)] \
                and may_review(db, who, t['id']):
            _ask_review(db, me, t['id'], c['id'], [one(db, 'SELECT * FROM agents WHERE id = ?',
                        who)], '#%d 有分歧，负责人定了：%s。别的没问题就通过。' % (n, why))


def close_item(db, me, n, why, by_user=False):
    with tx(db):
        _close(db, me, n, why, by_user)
        i = one(db, 'SELECT task FROM items WHERE id = ?', n)[0]
        if i:
            settle(db, me, i)


def _close(db, me, n, why, by_user=False):
    """Whoever raised an issue confirms it is gone; a user's decision only ends by the user."""
    row = item(db, n)
    if row['by_user'] and not by_user:
        raise Stop('#%s 是用户的决定，只有用户说了才能关（加 --user）' % n)
    if row['kind'] == 'issue' and not by_user:
        confirm(db, me, row)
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
            confirm(db, me, row)
        if row['by_user']:
            raise Stop('#%s 是用户的决定，不能替用户改写' % n)
        new = _item(db, me, row['kind'], title, row['body'], row['task'], severity)
        db.execute("UPDATE items SET state = 'closed', closed = ?, replaced_by = ? WHERE id = ?",
                   (now(), new, n))
        if row['task']:
            settle(db, me, row['task'])
    return new
