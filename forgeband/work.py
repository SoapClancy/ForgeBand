"""Tasks, delivered versions, reviews, and the items that must not get lost."""
import contextlib
import glob
import os
import re
import shlex
import subprocess
import urllib.parse

from . import base, mail, people, quota
from .base import Stop, now, one, rows, tr, tx

RISK = {'低': 'low', '一般': 'normal', '高': 'high'}
SEVERITY = {'挡住': 'block', '一般': 'normal', '小': 'minor'}
KIND = {'问题': 'issue', '待办': 'todo', '功能': 'feature', '路线图': 'roadmap', '决定': 'decision'}
NEEDED = {'low': 0, 'normal': 1, 'high': 2}      # reviewers who did not write it
STATE = {'open': '没人接', 'doing': '在做', 'delivered': '已交付', 'closed': '已关闭', 'dropped': '不做了'}
ASIDE = '先放着（等%s）：%s'      # what a note says that sets a task aside
FOR_USER = '等你定', '接着在改，有空看一眼'      # how a note for the user begins


def key(table, text, what):
    if text.lower() in table.values():
        return text.lower()
    if text not in table:
        raise Stop(tr('%s只能写：%s') % (what, tr('、').join(map(tr, table))))
    return table[text]


def label(table, value):
    return tr(next(k for k, v in table.items() if v == value))


def running(db, me):
    if mail.paused(db, one(db, 'SELECT * FROM agents WHERE id = ?', me['id'])):
        raise Stop(tr('用户叫停了。手上的先放下，不认领也不交付；用户点「继续」后会叫醒你。'))


def task(db, i):
    row = one(db, 'SELECT * FROM tasks WHERE id = ?', i)
    if not row:
        raise Stop(tr('没有任务 %s') % i)
    return row


def live(db, i):
    return one(db, 'SELECT * FROM candidates WHERE task = ? AND live = 1', i)


# ---- tasks

def add(db, me, title, body=None, risk='normal', files=None, parent=None, role=None):
    risk = key(RISK, risk, tr('风险'))
    if parent:      # closing the parts can close the whole: they need no fewer reviews than it
        risk = max(risk, task(db, parent)['risk'], key=NEEDED.get)
    with tx(db):
        cur = db.execute('INSERT INTO tasks (title, body, risk, files, parent, role, state,'
                         " creator, created) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)", (
                             title, body, risk, '\n'.join(files or []) or None, parent,
                             people.role_key(role) if role else None, me['id'], now()))
        base.note(db, me['id'], tr('新任务 %d：%s') % (cur.lastrowid, title))
    return cur.lastrowid


def tell(db, me, i, text, about='task'):
    """A note that stays with the task: the plan, what is half done, where the work lies."""
    db.execute('INSERT INTO says (%s, agent, body, created) VALUES (?, ?, ?, ?)' % about,
               (i, me['id'], text, now()))


def noted(db, t, i, since=0):
    """What this one last wrote on the task."""
    said = one(db, 'SELECT body FROM says WHERE task = ? AND item IS NULL AND agent = ? AND'
                   ' created >= ? ORDER BY id DESC', t, i, since)
    return said and said[0]


def _waits(db, t):
    """What a task was set aside for: (in words, why, kind of row, its number)."""
    note = t['owner'] and noted(db, t['id'], t['owner']) or ''
    for form in (ASIDE, base.english().get(ASIDE, ASIDE)):
        m = re.fullmatch(re.escape(form).replace('%s', '(.*?)'), note, re.S)
        if m:
            n = re.search(r'(#?)(\d+)', m[1])
            return m[1].strip(), m[2], n and ('items' if n[1] else 'tasks'), n and int(n[2])


def aside(db, t):
    """Its owner set it aside, until its next note: (what for, why, why that holds no more). Looked
    up each time, as what waits for what can change behind it."""
    what = _waits(db, t)
    if not what or not what[2]:
        return what and (what[0], what[1], '')
    at, seen, over = what[2:], [], ''
    if one(db, "SELECT 1 FROM %s WHERE id = ? AND state IN ('closed', 'dropped')" % at[0], at[1]):
        over = tr('%s 关了，接着做任务 %d。') % (what[0], t['id'])
    while at[1] and at not in seen and not over:
        seen.append(at)
        if at == ('tasks', t['id']):
            over = tr('%s 也在等它，谁都不会先动：接着做任务 %d。') % (what[0], t['id'])
        at = ('tasks', one(db, 'SELECT %s FROM items WHERE id = ?' % DOES, at[1])[0]) \
            if at[0] == 'items' else (_waits(db, task(db, at[1])) or (0, 0, None, None))[2:]
    return what[0], what[1], over


def set_aside(db, me, i, why, on_task=None, on_item=None, on_user=False):
    if not why or bool(on_task) + bool(on_item) + bool(on_user) != 1:
        raise Stop(tr('写明在等什么，再选一个：--task 编号、--item 编号，要用户说话的用 --user'))
    with tx(db):
        _own(db, me, i)
        if task(db, i)['state'] != 'doing':
            raise Stop(tr('任务 %d 不能先放着') % i)
        if not on_user:
            task(db, on_task) if on_task else item(db, on_item)
        tell(db, me, i, tr(ASIDE) % (tr('你一句话') if on_user else tr('任务 %d') % on_task
                                     if on_task else ' #%d' % on_item, why))
        if over := aside(db, task(db, i))[2]:
            raise Stop(over)


def go_on(db, me):
    """What a task was set aside for may just have ended: then its owner hears that, once."""
    for t in rows(db, "SELECT * FROM tasks WHERE state = 'doing' AND owner IS NOT NULL"):
        text = (aside(db, t) or [0, 0, ''])[2]
        if text and not one(db, 'SELECT 1 FROM messages WHERE task = ?1 AND body = ?2 AND created'
                            ' >= (SELECT max(created) FROM says WHERE task = ?1 AND item IS NULL'
                            ' AND agent = ?3)', t['id'], text, t['owner']):
            tell_owner(db, me, t['id'], text)


def ripe(db, i):
    """Tasks of this one that wait for nothing but its own closing: (task, since, why not yet).
    Why is what it noted on the task after the last approval."""
    out = []
    for t in rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'delivered' ORDER BY id", i):
        if not missing(db, t):
            c = live(db, t['id'])
            since = max([r['created'] for r in verdicts(db, c)] + [c['created']])
            out.append((t['id'], since, noted(db, t['id'], i, since)))
    return out


def settle(db, me, i):
    """The last obstacle may just have gone: then the owner has to hear that it can finish."""
    t = task(db, i)
    if t['state'] == 'delivered' and not missing(db, t) and t['owner'] != me['id'] and not one(
            db, "SELECT 1 FROM mailbox WHERE job = 'close' AND task = ? AND fresh", i):
        mail.post(db, me['id'], [t['owner']], 'ask', tr('关闭会删它的临时文件夹：审查的测试、没关的问题'
                  '要用的，先收走'), task=i, candidate=live(db, i)['id'], job='close')


def tell_owner(db, me, i, text):
    owner = task(db, i)['owner']
    if owner and owner != me['id']:
        mail.post(db, me['id'], [owner], 'ask', text, task=i)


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
        if done:      # what the old owner still had to do about the version is mine now
            db.execute("UPDATE OR IGNORE letters SET recipient = ?, state = 'read' WHERE"
                       ' recipient = ? AND message IN (SELECT id FROM mailbox WHERE task = ?'
                       " AND job IN ('fix', 'close') AND open)", (me['id'], old['id'], i))
            mail.drop_jobs(db, i, old['id'])
            mail.post(db, me['id'], [old['id']], 'info', tr('我接手了任务 %d，你先停下。') % i, task=i)
            tell(db, me, i, tr('从 %s 接手。它的工作目录：%s，先看里面有没有没提交的改动。') % (old['name'], was))
    if done:
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?, ?)', (i, me['id'], now()))
        base.note(db, me['id'], tr('接了任务 %d') % i + (tr('（原来是 %s 的）') % old['name'] if old else ''))
    return bool(done)


def claim(db, me, i, workdir):
    t = running(db, me) or task(db, i)
    if t['state'] in ('closed', 'dropped'):
        raise Stop(tr('任务 %s %s') % (i, tr(STATE[t['state']])))
    if t['owner'] == me['id']:      # said again from another folder: that is where it works now
        db.execute('UPDATE tasks SET workdir = ? WHERE id = ?', (workdir, i))
        return task(db, i)
    old = None
    if me['id'] in requested(db, i) and may_review(db, me['id'], i):
        raise Stop(tr('任务 %s 在等你审，接了就不能审了。先审完再接。') % i)
    if t['owner']:
        old = one(db, 'SELECT * FROM agents WHERE id = ?', t['owner'])
        if not mail.gone(db, old):
            raise Stop(tr('任务 %s 是 %s 的，%s。先做别的，或发信问它：一小时没动也没回信，就能接。') % (
                i, old['name'], tr('它在等：%s') % old['waiting'] if people.expected(old)
                else tr('%s前动过') % base.ago(people.idle(db, old))))
        if not old['left_at']:
            people.still_working(db, [t])
    with tx(db):
        running(db, me)
        if not _take(db, me, i, workdir, old):
            who = people.name_of(db, task(db, i)['owner'])
            raise Stop(tr('任务 %s 刚被 %s 拿走了') % (i, who) if not old else tr('原来的负责人刚刚又动了，先不接'))
    return task(db, i)


def spare(db, me, any_=True):
    """The tasks without an owner in the team that fit my roles, the oldest first. `any_`: also
    those that name no role."""
    return rows(db, "SELECT id, owner FROM tasks WHERE (state = 'open' OR state = 'doing' AND"
                    ' owner IN (SELECT id FROM agents WHERE left_at IS NOT NULL))'
                    ' AND (role IS NULL AND ? OR role IN (SELECT role FROM roles WHERE agent = ?))'
                    ' AND'
                    ' NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent = tasks.id AND c.state'
                    " NOT IN ('closed', 'dropped')) ORDER BY id", any_, me['id'])


def claim_next(db, me, workdir):
    """Only one gets it."""
    with tx(db):
        t = running(db, me) or next(iter(spare(db, me)), None)
        if t:
            _take(db, me, t['id'], workdir, t['owner'] and one(
                db, 'SELECT * FROM agents WHERE id = ?', t['owner']))
    return task(db, t['id']) if t else None


def release(db, me, i, why, wrote=True):
    with tx(db):
        mine = task(db, i)['owner'] == me['id']
        if not wrote:      # only takes back this claim, not what was written in an earlier one
            if one(db, 'SELECT 1 FROM candidates WHERE task = ? AND author = ?', i, me['id']):
                raise Stop(tr('你交付过这个任务，不能说没写过'))
            db.execute('DELETE FROM authors WHERE task = ? AND agent = ? AND at >= ?',
                       (i, me['id'], task(db, i)['claimed'] if mine else 0))
        if not (mine or wrote):
            return tell(db, me, i, tr('声明没写过这个任务：%s') % why)
        _own(db, me, i)
        db.execute("UPDATE tasks SET owner = NULL, state = 'open' WHERE id = ?", (i,))
        tell(db, me, i, tr('交出来时说：%s（工作目录 %s）') % (why, task(db, i)['workdir']))
        db.execute('UPDATE candidates SET live = 0 WHERE task = ?', (i,))
        mail.drop_jobs(db, i)
        base.note(db, me['id'], tr('交出任务 %s：%s') % (i, why))


def _own(db, me, i):
    t = task(db, i)
    if t['owner'] != me['id']:
        raise Stop(tr('任务 %s 现在%s，你不能交付或关闭它。')
                   % (i, tr('由 %s 负责') % people.name_of(db, t['owner']) if t['owner'] else
                      tr('没人负责')))
    if t['state'] in ('closed', 'dropped'):
        raise Stop(tr('任务 %s %s') % (i, tr(STATE[t['state']])))
    return t


# ---- versions

def git(folder, *args):
    env = {k: v for k, v in os.environ.items()      # or it would look at another repository
           if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')}
    spot = folder if base.SPOT.match(folder) else base.far(folder)
    host, _, there = spot.partition(':')
    run = ['git', '-C', there or folder] + list(args)
    if spot:      # never a question: nobody could answer it
        run = [os.environ.get('BAND_SSH', 'ssh'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
               host, ' '.join(map(shlex.quote, run))]
    try:
        r = subprocess.run(run, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Stop(tr('git 没跑成：%s') % e)
    if spot and r.returncode == 255:      # ssh itself; Git has other numbers
        raise Stop(tr('连不上 %s：%s\n先单独运行 ssh %s true 试试：要能不问密码就连上。在沙盒里就申请联网再试。') % (
            host, r.stderr.decode('utf-8', 'replace').strip()[-300:], host))
    return r.returncode, r.stdout.decode('utf-8', 'replace').strip()


def near(folder, joins=False, another=False):
    """The folder on this computer that stands for one on a server. `join` makes it."""
    if os.path.exists(folder) or not re.match(r'[^\s/]+:', folder):
        return folder
    if not base.SPOT.match(folder):
        raise Stop(tr('服务器上的项目写成 主机:/完整路径，主机就是 ssh 后面写的那个名字：%s') % folder)
    shelf = os.path.join(base.local(), 'far')
    stands = lambda s: os.path.join(shelf, urllib.parse.quote(s, safe=''), os.path.basename(s))
    folder = os.path.normpath(folder)
    if base.far(stands(folder)):
        return stands(folder)
    failed, said = git(folder, 'rev-parse', '--show-toplevel', '--git-common-dir')
    if failed:
        raise Stop(tr('%s 不是 Git 项目，或没有这个文件夹。') % folder)
    top, common = said.split('\n')[-2:]      # of a worktree: the main checkout, as on this computer
    if common.startswith('/') and common.endswith('/.git'):
        top = common[:-len('/.git')]
    spot = '%s:%s' % (folder.split(':')[0], top)
    if base.far(stands(spot)):
        return stands(spot)
    if not joins:
        raise Stop(tr('%s 里还没有团队，先运行 band join') % spot)
    same = [s for s in map(base.far, glob.glob(glob.escape(shelf) + '/*/*'))
            if s.partition(':')[2] == top]
    if same and not another:
        raise Stop(tr('已经有一个团队的代码在 %s。\n是同一台服务器：band -C %s join\n是另一台：再加 --here')
                   % (same[0], shlex.quote(same[0])))
    try:
        base.private(os.path.join(stands(spot), base.BOX))
        with open(os.path.join(stands(spot), base.BOX, 'far'), 'w', encoding='utf-8') as f:
            f.write(spot)
    except OSError as e:
        raise base.failed(stands(spot), e)
    return stands(spot)


def commit_of(folders, text):
    """(folder, full number). A name like HEAD must mean the same commit wherever it is known."""
    found = {}
    for d in folders:
        code, sha = git(d, 'rev-parse', '--verify', '--quiet', '%s^{commit}' % text)
        if not code and len(sha) >= 40:
            found.setdefault(sha, d)
    if not found:
        raise Stop(tr('%s 里没有提交 %s') % (tr('、').join(folders), text))
    if len(found) > 1:
        raise Stop(tr('%s 在两个文件夹里不是同一个提交：\n%s\n写完整的提交号。') % (text, '\n'.join(
            tr('%s %s（%s）') % (sha, git(d, 'log', '-1', '--format=%s', sha)[1], d)
            for sha, d in found.items())))
    sha, folder = found.popitem()
    here = [d for d in folders if git(d, 'rev-parse', 'HEAD')[1] == sha]
    return here[0] if here else folder, sha


def deliver(db, me, i, commit, folder, note=None, to=None, answers=()):
    """Record a version and ask for the reviews it needs. The same commit twice is one delivery."""
    running(db, me)
    t = _own(db, me, i)
    root = os.path.dirname(os.path.dirname(db.execute('PRAGMA database_list').fetchone()[2]))
    folders = [folder] if base.find_root(folder)[0] == root and not base.far(root) else []
    known = t['workdir'] or ''
    if (os.path.isdir(known) or base.SPOT.match(known)) and known not in folders:
        folders.append(known)
    if not commit and t['risk'] != 'low':
        raise Stop(tr('要写 --commit：审查要绑定一个完整的提交。'))
    folder, sha = commit_of(folders or [root], commit) if commit else (t['workdir'], None)
    dirty = git(folder, 'status', '--porcelain')[1] if commit else ''
    first = people.find(db, to)['id'] if to else None
    if to and not may_review(db, first, i):
        raise Stop(tr('%s 写过这个任务，不能审它。') % to)
    with tx(db):
        running(db, me)
        t = _own(db, me, i)
        if one(db, "SELECT 1 FROM mailbox WHERE (job = 'fix' OR job IS NULL AND kind = 'ask') AND"
                   ' task = ? AND recipient = ? AND fresh', i, me['id']):
            raise Stop(tr('任务 %s 有封信你还没看，可能要改。先运行 band inbox，看完再交付。') % i)
        mail.handle(db, me['id'], answers)
        old = live(db, i)
        if sha and old and old['version'] == sha:      # said twice
            return old, ask(db, i, first), dirty
        db.execute('UPDATE candidates SET live = 0 WHERE task = ? AND live = 1', (i,))
        mail.finish_jobs(db, me['id'], i, 'fix', 'close')
        mail.drop_jobs(db, i)
        db.execute("UPDATE items SET state = 'fixed' WHERE task = ? AND severity = 'block'"
                   " AND state = 'open' AND raiser != ?", (i, me['id']))
        db.execute('UPDATE agents SET waiting = NULL, waiting_until = NULL WHERE id = ? AND id NOT'
                   " IN (SELECT owner FROM tasks WHERE state = 'doing' AND id != ?)", (me['id'], i))
        db.execute('INSERT INTO candidates (task, author, version, note, live, created)'
                   ' VALUES (?, ?, ?, ?, 1, ?)', (i, me['id'], sha, note, now()))
        db.execute('INSERT OR IGNORE INTO authors VALUES (?, ?, ?)', (i, me['id'], now()))
        db.execute("UPDATE tasks SET state = 'delivered', workdir = ? WHERE id = ?", (folder, i))
        base.note(db, me['id'], tr('交付任务 %s：%s') % (i, t['title']))
        return live(db, i), ask(db, i, first), dirty


# ---- who reviews

def wrote(db, agent_id, i):
    return bool(one(db, 'SELECT 1 FROM authors WHERE task = ? AND agent = ?', i, agent_id))


def may_review(db, agent_id, i):
    """Not what it wrote. A part of the whole does not count: others have reviewed that part."""
    return task(db, i)['owner'] != agent_id and not wrote(db, agent_id, i) and not people.apart(
        db, agent_id)


def lacking(db, t):
    return NEEDED[t['risk']] - sum(r['verdict'] == 'ok' for r in verdicts(db, live(db, t['id'])))


def requested(db, i):
    return [r[0] for r in rows(db, 'SELECT DISTINCT recipient FROM mailbox WHERE task = ? AND'
                                   " job = 'review' AND open", i)]


def asked(db, t):
    """Whose review of the present version is still to come."""
    return [a['name'] for a in people.team(db) if a['id'] in requested(db, t['id'])
            and may_review(db, a['id'], t['id']) and not mail.gone(db, a) and not mail.parked(a)]


def in_hand(db, i):
    """How much somebody has to do: tasks, and letters that wait for it."""
    return one(db, "SELECT (SELECT count(*) FROM tasks WHERE owner = ?1 AND state = 'doing') + ("
                   "SELECT count(*) FROM mailbox WHERE recipient = ?1 AND open AND kind != 'info')",
               i)[0]


def helper(db, me, role, i=None):
    """Whom to ask, if anybody of that role will do, and why. Best first: may be woken, had to do
    with this task, has least in hand, was here first."""
    key, some, no = people.role_key(role), [], []
    for a in people.team(db):
        if a['id'] == me or key not in people.roles_of(db, a['id']):
            continue
        why = tr('用户叫停了') if mail.paused(db, a) else tr('额度到线了') if quota.until(db, a) else (
            tr('好久没动静了') if mail.gone(db, a) else '')
        if why:
            no.append(tr('%s（%s）') % (a['name'], why))
            continue
        knows = bool(i and one(db, 'SELECT 1 FROM authors WHERE task = ?1 AND agent = ?2 UNION'
                                   ' SELECT 1 FROM reviews r JOIN candidates c ON c.id ='
                                   ' r.candidate WHERE c.task = ?1 AND r.reviewer = ?2',
                          i, a['id']))
        n, deaf = in_hand(db, a['id']), not mail.reachable(db, a)
        some.append((deaf, not knows, n, a['id'], tr('做过或审过这个任务，') * knows + (
            tr('手上有 %d 件事') % n if n else tr('手上没事')) + tr('。现在叫不醒，等它自己收信') * deaf))
    if not some:
        raise Stop(tr('没发：现在没有能找的「%s」%s。band who 看都有谁，或告诉用户') % (
            role, tr('：') + tr('、').join(no) if no else tr('，一个都没有')))
    return min(some)[3:]


def reviewers(db, t, first=None):
    """Who can still review the present version. Best first: free now, spoke on it before, no share
    in the parts, another vendor, the role, least in hand. Not who closed the request without a
    review."""
    c, scored = live(db, t['id']), []
    said = {people.heir(db, r['reviewer']): r['verdict'] for r in verdicts(db, c)}
    said.update({people.heir(db, b['raiser']): 'raised' for b in blockers(db, t['id'])})
    owner = one(db, 'SELECT provider FROM agents WHERE id = ?', t['owner'])
    for a in people.team(db):
        no = one(db, "SELECT (SELECT count(*) FROM mailbox WHERE candidate = ?1 AND recipient = ?2"
                     " AND job = 'review' AND state = 'handled') > (SELECT count(*) FROM reviews"
                     ' WHERE candidate = ?1 AND reviewer = ?2)', c['id'], a['id'])[0]
        if said.get(a['id']) == 'ok' or not may_review(db, a['id'], t['id']) or (
                a['id'] != first and (no or mail.parked(a))):
            continue
        away = bool(quota.until(db, a)) or mail.paused(db, a) or mail.gone(db, a)
        part = bool(one(db, 'SELECT 1 FROM authors a JOIN tasks t ON t.id = a.task WHERE'
                            ' t.parent = ? AND a.agent = ?', t['id'], a['id']))
        scored.append((a['id'] != first, away, a['id'] not in said, part, a['provider'] ==
                       owner['provider'], 'review' not in people.roles_of(db, a['id']), in_hand(
                           db, a['id']), a['id'], a))
    return [s[-1] for s in sorted(scored, key=lambda s: s[:-1])]


def ask(db, i, first=None):
    """Ask for the reviews still owed, and whoever has to see that its issue is gone."""
    t, c, stuck = task(db, i), live(db, i), blockers(db, i)
    if t['state'] != 'delivered' or any(objects(db, t, r) for r in verdicts(db, c)) or any(
            b['state'] == 'open' and b['raiser'] != t['owner'] for b in stuck):
        return []      # first the owner has to do something
    must = {people.heir(db, b['raiser']) for b in stuck} | {first}
    short, has = lacking(db, t) - len(asked(db, t)), requested(db, i)
    for a in has:
        if not may_review(db, a, i):      # it became an author since
            mail.finish_jobs(db, a, i, 'review')
    who = [a for n, a in enumerate(a for a in reviewers(db, t, first) if a['id'] not in has)
           if n < short or a['id'] in must]
    if who:
        mail.post(db, t['owner'], [a['id'] for a in who], 'ask', c['note'], task=i,
                  candidate=c['id'], job='review')
    return who


FOCUS = '两个人审，各审各的。开审前先运行 band task note %d "主攻：…"，只写查哪里，不写结论；再用 band task show %d ' \
        '看另一位写了没有，撞上了就换一处。别处也照样看。'


def since_review(db, me_id, candidate):
    """For who is asked: the version it saw last, what changed since, what it has to confirm."""
    i, version = candidate['task'], candidate['version']
    pending = ['#%d' % r['id'] for r in rows(db, "SELECT * FROM items WHERE task = ? AND"
               " state = 'fixed' AND kind = 'issue'", i) if confirmer(db, r) == me_id or (
                   confirmer(db, r) is None and may_review(db, me_id, i))]
    pending = [tr('等你确认：') + tr('、').join(pending)] if pending else []
    old = one(db, 'SELECT version FROM candidates c JOIN reviews r ON c.id = r.candidate'
                  ' WHERE c.task = ? AND r.reviewer = ? AND c.id < ? ORDER BY r.id DESC LIMIT 1',
              i, me_id, candidate['id'])
    if not old or not old[0]:
        return '\n'.join(pending + [tr(FOCUS) % (i, i)] * (task(db, i)['risk'] == 'high'))
    out, code = [tr('你上次审的是 ') + old[0]], 1
    with contextlib.suppress(Stop):
        if version and not db.in_transaction:
            code, text = git(base.get(db, 'root'), '-c', 'core.quotePath=false', 'diff',
                             '--name-only', '--no-renames', old[0], version, '--')
    if not code:
        files = text.splitlines()
        out.append(tr('改动 %d 个文件：%s') % (len(files), tr('、').join(
            files[:5] + ['…'] * (len(files) > 5))))
    return '\n'.join(out + pending)


def chase(db):
    """No review stays owed while somebody could do it: ask whoever may by now."""
    for t in rows(db, "SELECT * FROM tasks WHERE state = 'delivered'"):
        if lacking(db, t) > len(asked(db, t)) or blockers(db, t['id']) or not all(
                may_review(db, a, t['id']) for a in requested(db, t['id'])):
            with tx(db):
                ask(db, t['id'])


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
        people.heir(db, i['raiser']) == people.heir(db, r['reviewer']) for i in rows(db, "SELECT"
            " raiser FROM items WHERE task = ? AND kind = 'issue' AND state != 'closed'", t['id']))


def parts(db, i):
    return tr('、').join(str(p[0]) for p in rows(
        db, "SELECT id FROM tasks WHERE parent = ? AND state NOT IN ('closed', 'dropped')", i))


def missing(db, t):
    """What still stands between this task and being accepted: {what: in words}."""
    c = live(db, t['id'])
    no = [people.name_of(db, r['reviewer']) for r in verdicts(db, c) if objects(db, t, r)] \
        if c else []
    out = {} if c else {'commit': tr('还没交付')}
    if no:
        out['change'] = tr('%s 要求修改') % tr('、').join(no)
    if c and lacking(db, t) > 0:
        who = tr('、').join(asked(db, t))
        out['review'] = tr('还欠 %d 份审查（%s）') % (
            lacking(db, t), tr('在等 ') + who if who else tr('没人在审'))
    if parts(db, t['id']):
        out['parts'] = tr('还有没关闭的子任务：%s') % parts(db, t['id'])
    for b in blockers(db, t['id']):
        who = confirmer(db, b)
        out['#%d' % b['id']] = tr('没解决的挡路问题：#%d') % b['id'] + ('' if b['state'] == 'open' else (
            tr('（说是修好了，由 %s 确认）') % people.name_of(db, who) if who else
            tr('（说是修好了，由没写过它的人确认：band item close %d "怎么确认的"）') % b['id']))
    return out


def sent_back(db):
    """How many versions of each task."""
    return dict(rows(db, 'SELECT task, count(DISTINCT candidate) FROM reviews JOIN candidates c ON'
                         " c.id = candidate WHERE verdict = 'change' GROUP BY task"))


def returned(db, i):
    return sent_back(db).get(i, 0)


def again(db, i):
    """What both sides hear when another version was sent back."""
    n = returned(db, i)
    if n == 2:
        return tr('已经有 2 版被退回了。同一类毛病就先别补：换做法，还是砍小？要用户定的现在就问。')
    return n > 2 and tr(
        '已经有 %d 版被退回了，网页上会告诉用户。写的人用大白话写给他看：band task note %d "…"，开头要写「%s：」或「%s：」，'
        '再写卡在哪、试过什么、建议怎么办。还是同一类毛病，就停这一件等他定，别的照做；不然接着改，收尾时也在聊天里'
        '告诉他。') % (n, i, *map(tr, FOR_USER))


def review(db, me, i, version, ok, body=None, issues=(), closes=(), angle=None):
    running(db, me)
    t = task(db, i)
    if t['risk'] == 'high' and not angle:
        raise Stop(tr('高风险的任务要写 --angle：你从哪个角度审的（两位审查要不同）'))
    if not ok and not issues and not blockers(db, i, me['id']):
        raise Stop(tr('要求修改就得写清问题：--issue "挡住：什么情况下会怎样，怎么重现"'))
    parsed = [parse_issue(x) for x in issues]
    with tx(db):
        t, c = task(db, i), live(db, i)
        if not c or t['state'] in ('closed', 'dropped'):
            raise Stop(tr('任务 %s 现在没有等审查的版本') % i)
        if not may_review(db, me['id'], i):
            raise Stop(tr('你写过这个任务，不能审它。'))
        if not c['version'] and version and version.lower() != 'none':
            raise Stop(tr('任务 %s 这次交付没有提交号，审查也不用写 --commit') % i)
        if c['version'] and not version:
            raise Stop(tr('要写 --commit：你审的是哪个提交'))
        if c['version'] and (len(version) < 7 or not c['version'].startswith(version.lower())):
            raise Stop(tr('你审的版本已经不是现在这个了。现在是 %s，请重新看过再下结论。') % c['version'])
        if t['risk'] == 'high' and any(r['angle'] == angle and people.heir(
                db, r['reviewer']) != me['id'] for r in verdicts(db, c)):
            raise Stop(tr('已经有人从「%s」审过了，换一个角度。') % angle)
        for n in closes:
            _close(db, me, n, None)
        if ok and blockers(db, i, me['id']):
            raise Stop(tr('你提的挡路问题还没关：%s。确认修好了就加 --close 编号')
                       % tr('、').join('#%d' % b['id'] for b in blockers(db, i, me['id'])))
        if ok and any(s == 'block' for s, _ in parsed):
            raise Stop(tr('有挡住的问题就不能通过，去掉 --ok'))
        for b in blockers(db, i, me['id']):      # still there although it was said to be fixed
            if b['state'] == 'fixed':
                reopen(db, b['id'])
        for severity, text in parsed:
            _item(db, me, 'issue', text, None, i, severity)
        db.execute('INSERT INTO reviews (candidate, reviewer, verdict, angle, body, created)'
                   ' VALUES (?, ?, ?, ?, ?, ?)',
                   (c['id'], me['id'], 'ok' if ok else 'change', angle, body, now()))
        mail.finish_jobs(db, me['id'], i, 'review')
        base.note(db, me['id'], tr('审了任务 %s：%s') % (i, tr('通过') if ok else tr('要改')))
        left = missing(db, t)
        if not ok:
            mail.post(db, me['id'], [t['owner']], 'ask', '\n'.join(filter(None, (
                body, again(db, i)))), task=i, candidate=c['id'], job='fix')
        settle(db, me, i)
    return left


def hidden(db, me, t):
    """High risk: each reviewer writes before reading the other."""
    c = live(db, t['id'])
    return bool(c and t['risk'] == 'high' and may_review(db, me['id'], t['id'])
                and not any(r['reviewer'] == me['id'] for r in verdicts(db, c)))


def close(db, me, i, summary, drop=False):
    summary = running(db, me) or (summary or '').strip()
    if not summary:
        raise Stop(tr('写一段小结（不超过 10 行）：做成了什么，留下了什么。'))
    if len(summary.splitlines()) > 10:
        raise Stop(tr('小结超过 10 行了，只留结论。'))
    with tx(db):
        t = task(db, i)
        if not (drop and t['state'] == 'open' and t['creator'] == me['id']):
            _own(db, me, i)
        left = {k: x for k, x in missing(db, t).items() if not drop or k == 'parts'}
        if one(db, "SELECT 1 FROM tasks WHERE parent = ? AND state = 'closed' AND NOT EXISTS"
                   ' (SELECT 1 FROM candidates WHERE task = ?)', i, i):
            left.pop('commit', None)      # all of it was reviewed in the parts
        if left:
            raise Stop(tr('还不能关闭：%s') % tr('；').join(left.values()))
        db.execute('UPDATE tasks SET state = ?, closed = ?, summary = ? WHERE id = ?',
                   ('dropped' if drop else 'closed', now(), summary, i))
        mail.finish_jobs(db, me['id'], i, 'close', 'fix')
        mail.drop_jobs(db, i)
        db.execute('UPDATE agents SET waiting = NULL, waiting_until = NULL WHERE id = ? AND id NOT'
                   " IN (SELECT owner FROM tasks WHERE state = 'doing' AND id != ?)", (me['id'], i))
        base.note(db, me['id'], (tr('不做任务 %s：%s') if drop else tr('完成任务 %s：%s')) % (
            i, summary.splitlines()[0]))
        whole = t['parent'] and task(db, t['parent'])
        if whole and whole['state'] == 'doing' and not parts(db, whole['id']):
            tell_owner(db, me, whole['id'], tr('子任务都关了，接着把任务 %d 收尾。') % whole['id'])
        elif whole:
            settle(db, me, whole['id'])
        done, left = ([], []) if drop else finish(db, me, i)
        tell_raisers(db, me, rows(db, "SELECT * FROM items WHERE state = 'fixed' AND ? IN (task, "
                                  + DOES + ')', i))
        go_on(db, me)
        return done, left


def approved(db, i, since):
    """Was a version that was delivered after that approved, and is it the one that counts?"""
    return bool(one(db, "SELECT 1 FROM candidates c JOIN reviews r ON r.candidate = c.id WHERE"
                        " verdict = 'ok' AND task = ? AND live AND c.created >= ?", i, since))


# ---- which task does an item: a note on both says so, and the last one counts

DOES = '(SELECT s.task FROM says s WHERE s.item = items.id AND s.task IS NOT NULL ORDER BY s.id' \
       ' DESC LIMIT 1)'
RUNS = "EXISTS (SELECT 1 FROM tasks t WHERE t.id = %s AND t.state IN ('doing', 'delivered'))" % DOES


def does(db, i):
    return rows(db, 'SELECT * FROM items WHERE %s = ? ORDER BY id' % DOES, i)


def links(db):
    """The same for all items at once, without those that were put in other words."""
    return dict(rows(db, 'SELECT s.item, s.task FROM says s JOIN items i ON i.id = s.item WHERE'
                         ' s.task AND i.replaced_by IS NULL ORDER BY s.id'))


def reopen(db, n):
    """Turned down, so it is to do again. The page does not call the task done that did it."""
    t = doer(db, n)
    if t and t['state'] == 'closed':
        base.put(db, 'undone-%d' % t['id'], str(n))
    db.execute("UPDATE items SET state = 'open', bounced = bounced + 1 WHERE id = ?", (n,))


def doer(db, n):
    return one(db, 'SELECT * FROM tasks WHERE id = (SELECT %s FROM items WHERE id = ?)' % DOES, n)


def take_on(db, me, numbers, i):
    with tx(db):
        t = task(db, i)
        if t['state'] in ('closed', 'dropped'):
            raise Stop(tr('任务 %s %s') % (i, tr(STATE[t['state']])))
        for n in numbers:
            row = item(db, n)
            if row['kind'] == 'decision' or row['state'] != 'open':
                raise Stop(tr('#%s 不是还没做的事。用户的决定一直有效，要做什么另记一条待办。') % n)
            db.execute('INSERT INTO says (item, task, agent, body, created) VALUES (?, ?, ?, ?, ?)',
                       (n, i, me['id'], tr('任务 %d 来做 #%d：%s') % (i, n, row['title']), now()))


def put_back(db, me, n, why):
    with tx(db):
        if item(db, n)['state'] != 'open' or not doer(db, n):
            raise Stop(tr('#%s 现在没有任务在做') % n)
        db.execute('UPDATE says SET task = NULL WHERE item = ?', (n,))
        tell(db, me, n, tr('这次没做：%s') % why, 'item')


def finish(db, me, i):
    """What a task was to do is done with it, if that was reviewed since the last word on it. Else
    it waits for a confirmation, as does what only the user or who raised it may call done."""
    done, left = [], []
    for row in does(db, i):
        n = row['id']
        if row['state'] == 'closed' or row['disputed']:
            continue
        last = one(db, 'SELECT * FROM says WHERE item = ? ORDER BY id DESC', n)
        # who said that it is fixed named the task: so it is in what was delivered there
        seen = approved(db, i, 0 if row['state'] == 'fixed' else last['created'])
        try:
            other = seen and _close(db, me, n, tr('任务 %d 做完了，也审过了') % i,
                                    own=last['agent'] == row['raiser'])
        except Stop:
            seen = False
        if seen:
            done.append(n)
            if other:
                settle(db, me, other)
            continue
        if row['state'] == 'open':
            db.execute("UPDATE items SET state = 'fixed' WHERE id = ?", (n,))
            tell(db, me, n, tr('任务 %d 做完了') % i, 'item')
        left.append(n)
    return done, left


def answered(db, n, good, text):
    """The user looked at what it had asked for: it is done, or what is still wrong with it. That
    goes to who did it, and no task does it until one says so again."""
    user, row = {'id': None}, item(db, n)
    if row['state'] != 'fixed' or not row['by_user']:
        raise Stop(tr('#%d 现在不是在等你确认，刷新看看') % n)
    if good:
        other = _close(db, user, n, tr('：').join(x for x in (tr('看过了，做好了'), text) if x), True)
        if other:
            settle(db, user, other)
        return
    who = people.heir(db, one(db, 'SELECT agent FROM says WHERE item = ? ORDER BY id DESC', n)[0])
    reopen(db, n)
    db.execute('UPDATE says SET task = NULL WHERE item = ?', (n,))
    there = who in [a['id'] for a in people.team(db)]
    tell(db, user, n, tr('没做好：%s') % text + (
        '' if there else '\n' + tr('（做它的 AI 已经不在，没人收到这句话）')), 'item')
    if there:
        mail.post(db, None, [who], 'user', tr(
            '「%s」没做好：%s\n（#%d 放回待办了，接着做：band item do %d --task 编号）') % (
                row['title'], text, n, n))


# ---- items: issues, to-dos, features, roadmap, decisions

def parse_issue(text):
    head, *rest = re.split('[:：]', text, 1)
    head = head.strip().lower()
    if (head in SEVERITY or head in SEVERITY.values()) and rest and rest[0].strip():
        return SEVERITY.get(head, head), rest[0].strip()
    raise Stop(tr('问题要写成「挡住：…」「一般：…」或「小：…」，收到的是：%s') % text)


def _item(db, me, kind, title, body, i, severity=None, by_user=False):
    if i:
        task(db, i)
    return db.execute('INSERT INTO items (kind, severity, title, body, task, raiser, by_user,'
                      " state, created) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)", (
                          kind, severity, title, body, i, me['id'], int(by_user), now())).lastrowid


def add_item(db, me, kind, title, body=None, i=None, by_user=False):
    kind = key(KIND, kind, tr('类别'))
    severity, title = parse_issue(title) if kind == 'issue' else (None, title)
    with tx(db):
        n = _item(db, me, kind, title, body, i, severity, by_user)
        if i and severity == 'block':
            tell_owner(db, me, i, tr('又有一个挡路的问题：#%d %s') % (n, title))
    return n


def item(db, n):
    row = one(db, 'SELECT * FROM items WHERE id = ?', n)
    if not row:
        raise Stop(tr('没有条目 #%s') % n)
    if row['state'] == 'closed':
        raise Stop(tr('#%s 已经被 #%s 取代') % (n, row['replaced_by']) if row['replaced_by'] else tr(
            '#%s 已经关闭') % n)
    return row


def fixed(db, me, n, text, i=None):
    """Says in which task it was fixed, so that it is closed with that one. Returns the task, and
    whether it is closed already. Nobody works that out from what was in hand at the time."""
    with tx(db):
        row = item(db, n)
        if row['state'] != 'open':
            raise Stop(tr('#%s 已经标成修好了，等提出的人确认') % n)
        mine = [t['id'] for t in rows(db, "SELECT id FROM tasks WHERE owner = ? AND state IN"
                                          " ('doing', 'delivered')", me['id'])]
        t = task(db, i) if i else doer(db, n)
        if t and (t['state'] == 'dropped' or i and not wrote(db, me['id'], i)):
            raise Stop(tr('任务 %d 不是你做的，或者没做成') % t['id'])
        named, its = i, row['task'] and task(db, row['task'])
        i = t['id'] if t else row['task'] if row['task'] in mine else mine[0] if len(
            mine) == 1 and (not its or its['state'] in ('closed', 'dropped')) else None
        c = i and task(db, i)['state'] == 'delivered' and live(db, i)
        if c and not named and not any(r['verdict'] == 'change' for r in verdicts(db, c)):
            raise Stop(tr('任务 %d 已经交付了 %s：里面已经有它，就加 --task %d；还没有，就先交付新的') % (
                i, (c['version'] or '')[:7], i))
        if not i and not row['by_user'] and len(mine) > 1:
            raise Stop(tr('你手上有任务 %s：写明在哪个里改好的，加 --task 编号') % tr('、').join(
                map(str, mine)))
        db.execute("UPDATE items SET state = 'fixed' WHERE id = ?", (n,))
        db.execute('INSERT INTO says (item, task, agent, body, created) VALUES (?, ?, ?, ?, ?)',
                   (n, i, me['id'], tr('修好了：%s') % text, now()))
        if i and task(db, i)['state'] == 'closed':
            finish(db, me, i)
        row = one(db, 'SELECT * FROM items WHERE id = ?', n)
        tell_raisers(db, me, [row])
        return i, row['state'] == 'closed', i and (live(db, i) or {'version': None})['version']


def tell_raisers(db, me, found):
    """Once no review will show it to them any more: one letter each."""
    some = {}
    for row in found:
        by = {row['task'], (doer(db, row['id']) or {'id': None})['id']} - {None}
        who = confirmer(db, row)
        if row['state'] == 'fixed' and not row['by_user'] and who and who != me['id'] and all(
                task(db, i)['state'] in ('closed', 'dropped') for i in by):
            some.setdefault(who, []).append(row)
    for who, found in some.items():
        said = [one(db, 'SELECT body FROM says WHERE item = ? ORDER BY id DESC', r['id'])[0]
                for r in found]
        mail.post(db, me['id'], [who], 'ask', tr(
            '你提的，说是修好了，看一眼：\n%s\n对就 band item close 编号 "怎么核对的"，不对就 band item'
            ' bounce 编号 "还差什么"') % '\n'.join('#%d %s\n%s' % (
                r['id'], r['title'], x) for r, x in zip(found, said)))


def to_check(db, me):
    """What waits for this one to say that it is done, and what no task will close any more."""
    def its(r):
        who = confirmer(db, r)
        return who == me['id'] or who is None and (
            not r['task'] or may_review(db, me['id'], r['task']))
    return [r['id'] for r in rows(db, "SELECT * FROM items WHERE state = 'fixed' AND NOT by_user"
                                      ' AND NOT disputed AND NOT ' + RUNS) if its(r)]


def confirmer(db, row):
    """Who says that an issue is gone: whoever raised it. None, which is anyone who may review
    the task, if that chat is no longer there, or is an author in the place of who raised it."""
    who, i = people.heir(db, row['raiser']), row['task']
    a = one(db, 'SELECT * FROM agents WHERE id = ?', who)
    if who != row['raiser'] and i and wrote(db, who, i) or mail.gone(db, a) or mail.parked(
            a) or people.apart(db, who):
        return None
    return who


def confirm(db, me, row):
    who, i = confirmer(db, row), row['task']
    if who != me['id'] if who else i and not may_review(db, me['id'], i):
        raise Stop(tr('#%s 由提出的人确认：%s。它不在了的话，由另一个没写过这个任务的来确认。') % (
            row['id'], people.name_of(db, people.heir(db, row['raiser']))))


def bounce(db, me, n, text):
    """Not fixed after all. Returns how often this happened."""
    with tx(db):
        row = item(db, n)
        confirm(db, me, row)
        reopen(db, n)
        tell(db, me, n, tr('没修好：%s') % text, 'item')
        if row['task']:
            tell_owner(db, me, row['task'], tr('#%d 没修好：%s') % (n, text))
    return row['bounced'] + 1


def dispute(db, me, n, text):
    with tx(db):
        row = item(db, n)
        db.execute('UPDATE items SET disputed = 1 WHERE id = ?', (n,))
        tell(db, me, n, text, 'item')
        owner = row['task'] and task(db, row['task'])['owner']
        other = {people.heir(db, i) for i in (row['raiser'], owner) if i} - {me['id']}
        silent = [i for i in other if not one(
            db, 'SELECT 1 FROM says WHERE item = ? AND agent = ?', n, i)]
        if silent:
            mail.post(db, me['id'], silent, 'ask', tr('#%d 有分歧：%s\n你也写一句：band item dispute %d'
                      ' "…"') % (n, text, n), task=row['task'])
        elif owner and task(db, row['task'])['risk'] != 'high':
            tell_owner(db, me, row['task'], tr('#%d 双方都写过了：%s\n由你定：band item decide %d "理由"')
                       % (n, text, n))


def decide(db, me, n, why):
    """Both sides have written: the owner settles what can be undone. High risk is the user's."""
    with tx(db):
        row = item(db, n)
        t = row['task'] and task(db, row['task'])
        if not t or t['risk'] == 'high' or row['by_user']:
            raise Stop(tr('#%s 要由用户定。') % n)
        if t['owner'] != me['id']:
            raise Stop(tr('由任务负责人定：%s') % people.name_of(db, t['owner']))
        both = {people.heir(db, s[0]) for s in rows(db, 'SELECT agent FROM says WHERE item = ?', n)}
        if not row['disputed'] or not both >= {me['id'], people.heir(db, row['raiser'])}:
            raise Stop(tr('先各写一句：band item dispute %s "…"。双方都写了才能定。') % n)
        db.execute("UPDATE items SET state = 'closed', closed = ? WHERE id = ?", (now(), n))
        tell(db, me, n, tr('负责人定了：%s') % why, 'item')
        mail.post(db, me['id'], [people.heir(db, row['raiser'])], 'info',
                  tr('#%d 有分歧，负责人定了：%s。别的没问题就通过。') % (n, why), task=t['id'])


def close_item(db, me, n, why, by_user=False):
    with tx(db):
        if i := _close(db, me, n, why, by_user):
            settle(db, me, i)


def _close(db, me, n, why, by_user=False, own=False):
    """Whoever raised an issue confirms it is gone; a user's decision only ends by the user."""
    row = item(db, n)
    if row['by_user'] and not by_user:
        raise Stop(tr('#%s 是用户的决定，只有用户说了才能关（加 --user）') % n)
    if row['kind'] == 'issue' and not by_user and not own:
        confirm(db, me, row)
    db.execute("UPDATE items SET state = 'closed', closed = ?, by_user = ? WHERE id = ?",
               (now(), by_user, n))
    if why:
        tell(db, me, n, why, 'item')
    go_on(db, me)
    return row['task']


def replace_item(db, me, n, title, body=None, by=None, by_user=False):
    """Items are never edited: a new one takes the place of the old, or for a decision one that is
    there already. What the user decided gives way only to what the user said later."""
    title, body = ((x or '').strip() for x in (title, body))      # blanks are no words
    if bool(title) == bool(by):
        raise Stop(tr('写上新的说法；新的那条已经记过了，就只写 --by 它的编号'))
    with tx(db):
        row, new = item(db, n), by
        severity, title = parse_issue(title) if row['kind'] == 'issue' and title else (None, title)
        if severity:
            confirm(db, me, row)
        if row['by_user'] and not (by_user and (by or body)):
            raise Stop(tr('#%s 是用户的决定，不能替用户改写。用户自己改了主意，才加 --user，用 --body 写他的原话') % n)
        if by and (by <= n or not item(db, by)['kind'] == row['kind'] == 'decision'
                   or item(db, by)['by_user'] < row['by_user']):
            raise Stop(tr('#%s 不能取代 #%s：两条都得是决定，新的记得更晚，用户定的只能由用户定的取代') % (by, n))
        new = by or _item(db, me, row['kind'], title, body or row['body'], row['task'], severity,
                          by_user or row['by_user'])
        db.execute("UPDATE items SET state = 'closed', closed = ?, replaced_by = ? WHERE id = ?",
                   (now(), new, n))
        if row['task']:
            settle(db, me, row['task'])
        go_on(db, me)
    return new, row
