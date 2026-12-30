"""Clock, places and the database. Nothing here knows any AI vendor."""
import contextlib
import ctypes
import datetime
import fcntl
import functools
import json
import os
import re
import shlex
import sqlite3
import struct
import threading
import time
import uuid
import zoneinfo

VERSION = '0.7.2'
SCHEMA = 1
BOX = '.forgeband'
CODE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class Stop(Exception):
    """A plain refusal: the text is shown as it is, without a traceback."""


def numbers(version):
    return [int(n) for n in (version or '0').split('.')]


def now():
    fake = os.environ.get('BAND_CLOCK')
    if fake:
        with open(fake) as f:
            return float(f.read())
    return time.time()


def woke():
    """When this computer last woke from sleep, or 0 where that is unknown."""
    if os.environ.get('BAND_CLOCK'):
        return 0
    try:
        out, size = ctypes.create_string_buffer(16), ctypes.c_size_t(16)
        failed = ctypes.CDLL(None).sysctlbyname(b'kern.waketime', out, ctypes.byref(size), None, 0)
        return 0 if failed else struct.unpack('ll', out.raw)[0]
    except (AttributeError, OSError):
        return 0


def clock(t):
    if not t:
        return tr('未知')
    there, today = (datetime.datetime.fromtimestamp(x, zone()) for x in (t, now()))
    return there.strftime('%H:%M' if there.date() == today.date() else '%m-%d %H:%M')


def ago(seconds):
    m = int(max(0, seconds) // 60)
    n, words = (m, tr('%d 分钟')) if m < 60 else (m // 60, tr('%d 小时')) if m < 2880 else (
        m // 1440, tr('%d 天'))
    return words % n


def read(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return ''


def local():
    """Machine-wide state: inside the tool's own repository, never elsewhere."""
    if os.environ.get('BAND_LOCAL'):
        return os.environ['BAND_LOCAL']
    above, name = os.path.split(os.path.dirname(CODE))
    return above if name == 'versions' else os.path.join(CODE, '.local')


def door():
    """The folder to call this tool by: `current` is whichever of the copies is in use."""
    fixed = re.sub('/versions/[^/]+$', '/current', CODE)
    beside = os.path.dirname(os.path.realpath(fixed)) == os.path.dirname(CODE)
    return fixed if beside and os.access(fixed + '/band', os.X_OK) else CODE


# ---- what the user chose on the page, for this whole computer: the language and the time zone

LANGUAGES = {'zh': 'zh-CN', 'en': 'en'}      # and what a browser calls them
HERE = os.path.dirname(os.path.realpath(__file__))
here = threading.local()


def chosen():
    path = os.path.join(local(), 'settings.json')
    try:
        there = os.stat(path)
    except OSError:
        return {}
    return _chosen(path, there.st_ino, there.st_mtime_ns)


@functools.lru_cache(4)
def _chosen(path, *version):
    try:
        with open(path, encoding='utf-8') as f:
            return {k: v for k, v in json.load(f).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}


def choose(name, value):
    if value and value not in {'language': LANGUAGES, 'zone': zoneinfo.available_timezones()}[name]:
        raise Stop(tr('没有「%s」可以选') % value)
    path = os.path.join(local(), 'settings.json')
    with open('%s.%d' % (path, os.getpid()), 'w', encoding='utf-8') as f:
        json.dump(dict(chosen(), **{name: value}), f)
    os.replace(f.name, path)


def language():
    return 'en' if chosen().get('language') == 'en' else 'zh'


@contextlib.contextmanager
def zoned():
    """In here times are for the page, in the zone the user chose. Those in letters are not: an AI
    compares them with its own clock."""
    here.zoned = True
    try:
        yield
    finally:
        here.zoned = False


def zone():
    with contextlib.suppress(KeyError, ValueError, OSError):      # or else as this computer has it
        return zoneinfo.ZoneInfo(chosen()['zone']) if getattr(here, 'zoned', False) else None


@functools.lru_cache(1)
def english():
    with open(os.path.join(HERE, 'en', 'words.json'), encoding='utf-8') as f:
        return json.load(f)


def tr(text):
    """What the tool says is written in Chinese in the code, and in English in en/words.json. What
    people and AIs write never comes here: it stays as it is."""
    return english().get(text, text) if language() == 'en' else text


def page(name, tongue=None):
    """One of the texts of this tool, such as rules.md."""
    return read(os.path.join(HERE, *['en'] * ((tongue or language()) == 'en'), name))


def begins(*patterns):
    """SQL: notes and letters stay in the language they were written in, so look for both."""
    heads = {x.partition('%')[0] for p in patterns for x in (p, english().get(p, p))}
    return '(%s)' % ' OR '.join("substr(body, 1, length('%s')) = '%s'" % (x, x) for x in sorted(
        h.replace("'", "''") for h in heads))


# ---- where the project is

def parents(path):
    """The folder and those above it, up to but without the home folder or the disk itself."""
    home = real(os.path.expanduser('~'))
    while path != home and path != os.path.dirname(path):
        yield path
        path = os.path.dirname(path)


def ask(folder, what, arg=0):
    """One request to the system about a folder. None if it cannot be done there."""
    with contextlib.suppress(OSError):
        there = os.open(folder, os.O_RDONLY)
        try:
            return fcntl.fcntl(there, what, arg)
        finally:
            os.close(there)


def real(path):
    """The one spelling of a folder: no links, and upper and lower case as the disk has it."""
    path = os.path.realpath(path)
    found = ask(path, fcntl.F_GETPATH, bytes(1024))
    return os.fsdecode(found.rstrip(b'\0')) if found else path


def git_root(start):
    """Main checkout around `start`, also from a linked worktree or from inside a submodule."""
    inner = None
    for d in parents(start):
        dot = os.path.join(d, '.git')
        if os.path.isdir(dot):
            return d
        if os.path.isfile(dot):
            link = os.path.normpath(os.path.join(d, read(dot)[len('gitdir:'):].strip()))
            common = read(os.path.join(link, 'commondir'))
            if common:
                main = os.path.normpath(os.path.join(link, common))
                main = main.split('/.git/modules/')[0]      # a worktree made from a submodule
                if os.path.isdir(os.path.join(main, '.git')):
                    return main
                return os.path.dirname(main) if os.path.basename(main) == '.git' else main
            inner = inner or d
    return inner


SPOT = re.compile(r'(?!-)[^\s/:]+:/')      # a folder on a server: host:/path


def home():
    """Where the tool itself is made, and in it what is shared, also the teams of far projects."""
    return real(os.path.dirname(local()))


def far(root):
    """Where the code is, if it is on a server: then this folder holds nothing but the team."""
    return read(os.path.join(root, BOX, 'far'))


def find_root(start):
    """(project folder, already has a box, the git repository or None). The box may be further up:
    several repositories can belong to one team."""
    start = real(start)
    for d in parents(start):
        if far(d):
            return d, True, d
    git = git_root(start)
    git = git and real(git)
    for d in parents(git or start):
        if os.path.isdir(os.path.join(d, BOX)):
            return d, True, git
    return git or start, False, git


def check_new_place(root, is_git, here):
    if not is_git and not here:
        raise Stop(tr('%s 不是 Git 项目，也没有找到已有的团队。\n如果你本来要去别的项目：请用户在那个项目的文件夹里新开一个聊天。\n'
                   '代码在服务器上、你用 ssh 去改的：band -C 主机:/完整路径 join\n'
                   '如果就是要在这里新建：band join --here') % root)
    below = []
    with contextlib.suppress(OSError):
        below = [n for n in os.listdir(root) if os.path.isfile('%s/%s/%s/band.db' % (root, n, BOX))]
    if below and not here:
        raise Stop(tr('子文件夹里已经有团队：%s\n加入它：band -C %s join\n确实要另建一个：band join --here')
                   % (tr('、').join(below), shlex.quote(os.path.join(root, below[0]))))


def elsewhere(root, git):
    return Stop(tr('%s 是单独的 Git 项目，但上层的 %s 里已经有一个团队。\n要给它单独建一个团队：band join --here\n'
                '要加入上层那个：band -C %s join\n说不准就问用户。') % (git, root, shlex.quote(root)))


# ---- the database

TABLES = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE agents (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, provider TEXT NOT NULL,
  adapter TEXT NOT NULL, session TEXT UNIQUE, secret TEXT, address TEXT, cwd TEXT,
  joined REAL NOT NULL, seen REAL NOT NULL, left_at REAL,
  successor INTEGER REFERENCES agents(id), paused REAL,
  waiting TEXT, waiting_until REAL, rules TEXT,
  wake_claim REAL, wake_by INTEGER, wake_sent REAL, wake_count INTEGER NOT NULL DEFAULT 0,
  wake_error TEXT, wake_ok REAL);
CREATE TABLE roles (agent INTEGER REFERENCES agents(id), role TEXT, PRIMARY KEY (agent, role));
CREATE TABLE listeners (
  agent INTEGER PRIMARY KEY, pid INTEGER, beat REAL NOT NULL,      -- 0: the dashboard
  hands TEXT NOT NULL, version TEXT);
CREATE TABLE tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT,
  risk TEXT NOT NULL CHECK (risk IN ('low', 'normal', 'high')),
  files TEXT, parent INTEGER REFERENCES tasks(id), role TEXT,
  owner INTEGER REFERENCES agents(id),
  state TEXT NOT NULL CHECK (state IN ('open', 'doing', 'delivered', 'closed', 'dropped')),
  workdir TEXT, creator INTEGER REFERENCES agents(id), created REAL NOT NULL,
  claimed REAL, closed REAL, summary TEXT);
CREATE INDEX tasks_by_state ON tasks(state, id);
CREATE INDEX tasks_by_parent ON tasks(parent);
CREATE TABLE authors (
  task INTEGER REFERENCES tasks(id), agent INTEGER REFERENCES agents(id), at REAL NOT NULL,
  PRIMARY KEY (task, agent));
CREATE TABLE candidates (
  id INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER NOT NULL REFERENCES tasks(id),
  author INTEGER NOT NULL REFERENCES agents(id), version TEXT, note TEXT,
  live INTEGER NOT NULL, created REAL NOT NULL);
CREATE UNIQUE INDEX one_live ON candidates(task) WHERE live = 1;
CREATE TABLE reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT, candidate INTEGER NOT NULL REFERENCES candidates(id),
  reviewer INTEGER NOT NULL REFERENCES agents(id),
  verdict TEXT NOT NULL CHECK (verdict IN ('ok', 'change')),
  angle TEXT, body TEXT, created REAL NOT NULL);
CREATE TABLE items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('issue', 'todo', 'feature', 'roadmap', 'decision')),
  severity TEXT CHECK (severity IN ('block', 'normal', 'minor')),
  title TEXT NOT NULL, body TEXT, task INTEGER REFERENCES tasks(id),
  raiser INTEGER REFERENCES agents(id), by_user INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL CHECK (state IN ('open', 'fixed', 'closed')),
  bounced INTEGER NOT NULL DEFAULT 0, disputed INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL, closed REAL, replaced_by INTEGER REFERENCES items(id));
CREATE TABLE says (
  id INTEGER PRIMARY KEY AUTOINCREMENT, item INTEGER REFERENCES items(id),
  task INTEGER REFERENCES tasks(id), agent INTEGER REFERENCES agents(id),
  body TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, sender INTEGER REFERENCES agents(id),
  kind TEXT NOT NULL CHECK (kind IN ('ask', 'user', 'info', 'test')),
  job TEXT CHECK (job IN ('review', 'fix', 'close')),
  body TEXT, task INTEGER REFERENCES tasks(id), candidate INTEGER REFERENCES candidates(id),
  reply_to INTEGER REFERENCES messages(id), created REAL NOT NULL);
CREATE TABLE letters (
  message INTEGER REFERENCES messages(id), recipient INTEGER REFERENCES agents(id),
  state TEXT NOT NULL CHECK (state IN ('stored', 'notified', 'read', 'handled', 'dropped')),
  notified REAL, read REAL, handled REAL, nudges INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (message, recipient));
CREATE INDEX letters_by_recipient ON letters(recipient, state);
CREATE VIEW mailbox AS SELECT m.*, l.recipient, l.state, l.nudges,
  l.state IN ('stored', 'notified') AS fresh, l.state IN ('stored', 'notified', 'read') AS open
  FROM messages m JOIN letters l ON l.message = m.id;
CREATE TABLE readings (
  account TEXT, minutes INTEGER, used REAL, resets REAL, at REAL NOT NULL,
  PRIMARY KEY (account, minutes));
CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
  agent INTEGER REFERENCES agents(id), body TEXT NOT NULL);

CREATE TRIGGER messages_fixed BEFORE UPDATE ON messages
  WHEN NEW.body IS NOT NULL OR NEW.sender IS NOT OLD.sender OR NEW.kind IS NOT OLD.kind
  BEGIN SELECT RAISE(ABORT, '发出的内容不能改，只能发新的'); END;
CREATE TRIGGER reviews_fixed BEFORE UPDATE ON reviews
  WHEN NEW.verdict IS NOT OLD.verdict OR NEW.candidate IS NOT OLD.candidate
  OR NEW.reviewer IS NOT OLD.reviewer
  BEGIN SELECT RAISE(ABORT, '审查结论不能改，只能发新的'); END;
CREATE TRIGGER candidates_fixed BEFORE UPDATE ON candidates
  WHEN NEW.version IS NOT OLD.version OR NEW.task IS NOT OLD.task OR NEW.live > OLD.live
  BEGIN SELECT RAISE(ABORT, '交付过的版本不能改，只能交新的'); END;
CREATE TRIGGER items_fixed BEFORE UPDATE ON items
  WHEN NEW.title IS NOT OLD.title OR NEW.kind IS NOT OLD.kind
  OR (NEW.body IS NOT NULL AND NEW.body IS NOT OLD.body)
  BEGIN SELECT RAISE(ABORT, '条目的内容不能改，只能用新的替代'); END;
CREATE TRIGGER items_kept BEFORE DELETE ON items WHEN OLD.state != 'closed' OR OLD.by_user = 1
  BEGIN SELECT RAISE(ABORT, '没关闭的条目和用户的决定不能删'); END;
CREATE TRIGGER tasks_kept BEFORE DELETE ON tasks WHEN OLD.state NOT IN ('closed', 'dropped')
  BEGIN SELECT RAISE(ABORT, '没关闭的任务不能删'); END;
"""


@contextlib.contextmanager
def tx(db):
    """Afterwards a change is on the disk itself: a Mac's SQLite leaves it in the drive's cache,
    whatever `fullfsync` says, and a power cut empties that. Writes elsewhere (seen, waiting,
    heartbeats) may get lost. Opening and closing the file itself would drop SQLite's locks."""
    before = db.total_changes
    db.execute('BEGIN IMMEDIATE')
    try:
        yield db
    except BaseException:
        db.execute('ROLLBACK')
        raise
    db.execute('COMMIT')
    if db.total_changes > before:
        ask(os.path.dirname(one(db, 'PRAGMA database_list')[2]), fcntl.F_FULLFSYNC)


def one(db, sql, *args):
    return db.execute(sql, args).fetchone()


def rows(db, sql, *args):
    return db.execute(sql, args).fetchall()


def get(db, key):
    r = one(db, 'SELECT value FROM meta WHERE key = ?', key)
    return r[0] if r else None


def put(db, key, value):
    db.execute('INSERT OR REPLACE INTO meta VALUES (?, ?)', (key, value))


def note(db, agent, text):
    db.execute('INSERT INTO events (at, agent, body) VALUES (?, ?, ?)', (now(), agent, text))


def shelf(root=None):
    """Where the copies go and what they are called: a team's, or those of what all share."""
    return (os.path.join(root, BOX, 'backup'), 'band') if root else (
        os.path.join(local(), 'backup'), 'machine')


def backups(folder, what):
    """The copies this tool made, oldest first. By their number, not by any clock: that may be put
    back, and the newest would go as the oldest. One without comes from an older version of this
    tool, after the last that has one: `backup` gives them all their numbers."""
    out = []
    with contextlib.suppress(OSError):
        for name in os.listdir(folder):
            made = re.fullmatch(what + r'-(?:(\d{6,})-)?\d{8}-\d{6}-\d{3}\.db', name)
            with contextlib.suppress(OSError):
                if made:
                    out.append((int(made[1]), 0, name) if made[1] else (float('inf'), os.lstat(
                        os.path.join(folder, name)).st_mtime, name))
    return [name for _, _, name in sorted(out)]


def backup(db, root=None, keep=10):
    """Put a whole copy into backup/, also while others write. It is checked first, or a quietly
    damaged database would push out the good copies. Only a complete one gets a real name.
    Returns what went wrong, if anything."""
    (folder, what), t = shelf(root), time.time()
    date, n = '%s-%03d.db' % (time.strftime('%Y%m%d-%H%M%S', time.localtime(t)), t % 1 * 1000), 0
    part = os.path.join(folder, 'part-%d-%s' % (os.getpid(), uuid.uuid4().hex))      # nobody has it
    if os.path.islink(folder):      # another project may use it too, and lose its copies here
        return tr('%s 是通到别处的链接，别的项目可能也在用。换成真的文件夹才备份') % folder
    try:
        os.makedirs(folder, exist_ok=True)
        for old in backups(folder, what):
            made = re.match(what + r'-(\d{6,})-\d{8}-', old)
            n = int(made[1]) if made else n + 1
            if not made:
                with contextlib.suppress(OSError):      # another chat was faster
                    os.rename(os.path.join(folder, old), os.path.join(folder, '%s-%06d-%s' % (
                        what, n, old[len(what) + 1:])))
        with contextlib.closing(sqlite3.connect(part)) as copy:
            db.backup(copy)
            found = copy.execute('PRAGMA integrity_check').fetchone()[0]
        if found != 'ok':
            return tr('数据库里有坏的地方（%s），这次没有备份，以前的都留着') % found
        os.replace(part, os.path.join(folder, '%s-%06d-%s' % (what, n + 1, date)))
        for old in backups(folder, what)[:-keep]:
            with contextlib.suppress(OSError):      # another chat was faster, or the user locked it
                os.remove(os.path.join(folder, old))
    except (OSError, sqlite3.Error) as e:
        return str(e)
    finally:
        with contextlib.suppress(OSError):
            for left in os.scandir(folder):      # ours, or of somebody killed long ago
                made = re.fullmatch(r'part-\d+(-[\da-f]{32})?(-journal|-wal|-shm)?', left.name)
                with contextlib.suppress(OSError):      # its owner was faster
                    if left.path.startswith(part) or made and t - os.lstat(left).st_mtime > 3600:
                        os.remove(left.path)


def backup_shared(every=4 * 3600):
    """The same for what all projects share, but not for every task: ten copies of one hour are no
    better than one. Who may not write it leaves it to the next. Returns what the user must hear."""
    folder, what = shelf()
    try:
        os.makedirs(folder, exist_ok=True)
        hold = os.open(local(), os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(hold, fcntl.LOCK_EX | fcntl.LOCK_NB)      # or another project is at it
        ages = [time.time() - os.path.getmtime(os.path.join(folder, n))
                for n in backups(folder, what)[-1:]]      # below 0: the clock was put back
        if ages and 0 <= ages[0] < every or not os.access(folder, os.W_OK):
            return None
        with contextlib.closing(machine()) as db:
            found = one(db, 'PRAGMA integrity_check')[0]
            if found != 'ok':      # only a part of it: most commands do not notice
                raise sqlite3.DatabaseError(found.split('\n')[-1])
            return backup(db)
    except (OSError, sqlite3.OperationalError):
        return None
    except sqlite3.DatabaseError as e:
        return tr('坏的是') + damaged(e)
    finally:
        os.close(hold)


def damaged(why):
    """What to say of the one that all projects share. In a copy, who holds what is out of date."""
    folder, what = shelf()
    saved = [os.path.join(folder, n) for n in backups(folder, what)[-1:]]
    return tr('几个项目共用的 %s（%s）。把它挪走就行（有 machine.db-journal 也一起挪），会自己重建，但留言板从头来%s。占着设备的要重新登记') % (
        os.path.join(local(), 'machine.db'), why, tr('；想找回留言，挪走以后再把一份备份复制成 machine.db（可能'
        '已经自动建了个空的，直接覆盖），最新的是 %s，用哪份由用户决定') % saved[0] if saved else '')


def broken(root, why):
    box = os.path.join(root, BOX)
    saved = backups(*shelf(root))[::-1]
    return Stop(tr('团队数据库打不开：%s\n位置：%s\n不要新建空的。%s') % (
        why, os.path.join(box, 'band.db'), tr('没有备份，怎么办由用户决定。') if not saved else
        tr('备份在 %s，从新到旧：%s\n恢复哪一份由用户决定。恢复时先让所有聊天停下，把 band.db、'
        'band.db-wal、band.db-shm 都挪走，再把那一份复制成 band.db。%s 里的编号文件夹先改名：编号会重新用。')
        % (os.path.join(box, 'backup'), tr('、').join(saved), os.path.join(box, 'tmp'))))


def raw(path, wait=30):
    db = sqlite3.connect(path, timeout=wait, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    db.execute('PRAGMA synchronous = FULL')
    return db


def failed(root, e):
    """What to say when the records could not be read or written. Only damage asks for a copy: what
    was written since is not in it, and would be lost for a full disk or a busy moment."""
    text, box = str(e), os.path.join(root, BOX)
    if isinstance(e, Stop):
        return e
    if re.search('malformed|not a database', text):
        with contextlib.suppress(sqlite3.Error), \
                contextlib.closing(raw(os.path.join(box, 'band.db'), 3)) as db:
            if one(db, 'PRAGMA integrity_check')[0] == 'ok':      # then it is the other one
                return Stop(tr('团队数据库是好的，坏的是%s。请用户决定，别自己动。') % damaged(e))
        return broken(root, e)
    if isinstance(e, PermissionError) or re.search(
            'readonly|unable to open|not permitted|authorization denied', text):
        return Stop(tr('写不了 %s。\n这个聊天没有这个文件夹的写权限。请用户在 %s 新开一个聊天。\n（%s）') % (
            box, home() if far(root) else root, e))
    why = tr('正被别的程序占着，过一会儿再试。') if 'locked' in text else tr('硬盘可能满了或断开了：先腾出地方、接好，再试。') \
        if re.search('full|disk I/O|No space', text) else ''
    return Stop(tr('出错了：%s（%s）。%s') % (e, type(e).__name__, why and why + tr('记录多半没坏，先别恢复备份。')))


def private(folder):
    """A folder of ours, kept out of Git by a file of its own."""
    os.makedirs(folder, exist_ok=True)
    ignore = os.path.join(folder, '.gitignore')
    if not os.path.isfile(ignore):
        with open(ignore, 'w') as f:
            f.write('*\n')


def one_place(db, root):
    """A copied folder brings its database along: two teams would wake the same chats."""
    was = get(db, 'root')
    if was != root:
        if was and real(was) != root and read(os.path.join(was, BOX, 'id')) == get(db, 'project'):
            raise Stop(tr('%s 是从 %s 复制来的，团队的记录也一起复制了，两边会串。\n去原来的团队：band -C %s join\n'
                       '要在这里另建一个：请用户把 %s 挪走，再 band join')
                       % (root, was, shlex.quote(was), os.path.join(root, BOX)))
        put(db, 'root', root)


def open_box(root, create=False, wait=30):
    """Open the project's database, one caller at a time, since the first one has to make it.
    Nobody replaces a lost one."""
    box = os.path.join(root, BOX)
    path, mark = os.path.join(box, 'band.db'), os.path.join(box, 'id')
    if not create and not os.path.isfile(mark):
        raise Stop(tr('%s 里还没有团队，先运行 band join') % root)
    hold = None
    try:
        if create:
            private(box)
        hold = os.open(box, os.O_RDONLY)
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(hold, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > end:
                    raise Stop(tr('%s 一直被别的程序占着，过一会儿再试。') % box)
                time.sleep(0.02)
        if os.path.isfile(mark) and not (os.path.isfile(path) and os.path.getsize(path)):
            raise broken(root, tr('文件不见了或是空的'))
        db = raw(path, wait)
        found = one(db, 'PRAGMA user_version')[0]
        if not found and create:
            db.execute('PRAGMA journal_mode = WAL')
            with tx(db):
                for part in TABLES.strip().split(';\n'):
                    db.execute(part)
                put(db, 'project', uuid.uuid4().hex)
                db.execute('PRAGMA user_version = %d' % SCHEMA)
            found = SCHEMA
        if not found:
            raise broken(root, tr('里面是空的'))
        if found > SCHEMA:
            raise Stop(tr('这个项目的数据库是新版工具写的（格式 %d），你运行的是旧版 %s。请运行新版的 band join。') % (found, VERSION))
        if not os.path.isfile(mark):
            with open(mark, 'w') as f:
                f.write(get(db, 'project') or '')
        one_place(db, real(root))
        return db
    except (OSError, sqlite3.DatabaseError) as e:
        raise failed(root, e)
    finally:
        if hold is not None:
            os.close(hold)


def machine():
    """What all projects on this computer share. Whoever opens it must be able to do without it:
    in a sandbox it cannot be written, and a copy of it may be hours old."""
    path = os.path.join(local(), 'machine.db')
    private(local())
    db = raw(path, 3)
    if not os.access(path, os.W_OK):      # SQLite opens it all the same, only to read
        db.close()
        raise PermissionError(tr('没有写权限'))
    with tx(db):
        for table in ('projects (root TEXT PRIMARY KEY, added REAL)',
                      'readings (account TEXT, minutes INTEGER, used REAL, resets REAL,'
                      ' at REAL NOT NULL, PRIMARY KEY (account, minutes))',
                      'probes (account TEXT PRIMARY KEY, who TEXT, at REAL)',
                      'bills (account TEXT PRIMARY KEY, used REAL, most REAL, unit TEXT, at REAL)'):
            db.execute('CREATE TABLE IF NOT EXISTS ' + table)
    return db


def register(shared, root):
    if not one(shared, 'SELECT 1 FROM projects WHERE root = ?', root):
        shared.execute('INSERT OR IGNORE INTO projects VALUES (?, ?)', (root, now()))


known = {}


def projects():
    """The folders on this computer's list, and what is wrong with the list, if anything. What was
    seen once is not forgotten: a list that got lost must not hide a project from the user."""
    wrong = None
    try:
        with contextlib.closing(machine()) as db:
            known.update((real(r[0]), 1) for r in rows(db, 'SELECT root FROM projects'
                                                           ' ORDER BY rowid'))
    except (OSError, sqlite3.Error) as e:
        wrong = tr('项目名单读不出来，可能漏了项目。') + (
            tr('坏的是') + damaged(e) if type(e) is sqlite3.DatabaseError else      # not only busy
            tr('%s（%s）') % (os.path.join(local(), 'machine.db'), e))
    there = [r for r in dict.fromkeys(real(r) for r in list(known))      # one may be a link now
             if os.path.isdir(os.path.join(r, BOX))]
    if twice(there):
        wrong = tr('%s 里是同一个团队的几份，先不自动叫醒它们的聊天。请把不再用的那份里的 %s 文件夹挪走') % (
            tr('、').join(twice(there)), BOX)
    return there, wrong


def twice(roots):
    """Folders with one team in them: a copy was used first while the original's disk was away."""
    ids = [read(os.path.join(r, BOX, 'id')) for r in roots]
    return [r for r, i in zip(roots, ids) if i and ids.count(i) > 1]
