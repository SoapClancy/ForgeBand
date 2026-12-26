"""What a closed task leaves behind: its temporary folder, and old words nobody needs any more.

Files are deleted only in .forgeband/tmp/<number of the task>, and only what exists elsewhere too
or was never kept in Git. Everything else stays and is named."""
import os
import shutil
import subprocess

from . import base, mail, people, view, work
from .base import now, rows, tx

DAYS = 30              # after this long only the summary of a closed task stays
BIG = 10 * 1024 ** 2   # kB: a project folder that needs a word to the user
LONG = 100000          # tokens in a chat that makes every further word expensive


def checkouts(folder):
    """Everything of Git's in there, also a bare repository, which has no .git."""
    return [d for d, below, names in os.walk(folder) if '.git' in below + names
            or 'HEAD' in names and 'objects' in below]


def only_here(d):
    """Why this checkout must stay, or None if Git keeps all of it without this folder."""
    if not os.path.isfile(os.path.join(d, '.git')):
        return '是一个单独的 Git 仓库'
    failed, changed = work.git(d, 'status', '--porcelain', '--untracked-files=normal',
                               '--ignore-submodules=none')
    if failed:
        return 'Git 读不了它'
    if changed:
        return '有没提交的改动'
    failed, lost = work.git(d, 'rev-list', '-n1', 'HEAD', '--not', '--branches', '--tags',
                            '--remotes')
    return '有不在任何分支上的提交' if failed or lost else None


def remove(path, busy):
    """Delete one thing. Returns why it is still there, or None."""
    if os.path.islink(path) or not os.path.isdir(path):
        os.remove(path)
        return None
    if any((w + os.sep).startswith(base.real(path) + os.sep) for w in busy):
        return '别的任务在用'
    found = checkouts(path)
    for d in found:
        why = only_here(d)
        if why:
            return why if d == path else '%s %s' % (os.path.relpath(d, path), why)
    for d in reversed(found):      # Git looks once more, and refuses what it would lose
        _, common = work.git(d, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        failed, _ = work.git(common, 'worktree', 'remove', d)
        if failed:
            return 'Git 不肯删 %s（锁着、有子模块，或沙盒里写不了 .git）' % os.path.relpath(d, path)
    if os.path.isdir(path):
        shutil.rmtree(path)
    return None


def files(db, root, i):
    """Clean up after task i. Returns what the agent has to know."""
    here, tmp = os.getcwd(), os.path.join(root, base.BOX, 'tmp')
    os.chdir(root)      # Git does nothing in a folder that is gone
    top, kept = os.path.join(tmp, str(i)), []
    active = rows(db, "SELECT id, workdir FROM tasks WHERE state NOT IN ('closed', 'dropped')")
    if os.path.isdir(top) and not os.path.islink(top):
        busy = [base.real(t['workdir']) for t in active if t['workdir']]
        whole = os.path.lexists(os.path.join(top, '.git'))      # the folder itself is a checkout
        for path in [top] if whole else [os.path.join(top, n) for n in sorted(os.listdir(top))]:
            try:
                why = remove(path, busy)
            except (OSError, base.Stop) as e:
                why = '没删成：%s' % e
            if why:
                kept.append('- %s：%s' % (path, why))
        if not kept and os.path.isdir(top):
            os.rmdir(top)
    out = ['这些没删，看看要不要：'] + kept if kept else []
    other = sorted(set(os.listdir(tmp) if os.path.isdir(tmp) else ())
                   - {str(t['id']) for t in active} - {str(i), '.DS_Store'})
    if other:
        out.append('%s 里还有没关闭的任务都不用的：%s。要不要留，问用户。' % (tmp, '、'.join(other[:9])))
    if not os.path.isdir(here):
        out.append('你刚才所在的文件夹删掉了，先 cd %s' % root)
    return out


def size(root):
    """A word about a project folder that has grown too big."""
    try:
        said = subprocess.run(['du', '-xkd', '1', root], stdout=subprocess.PIPE, timeout=15,
                              stderr=subprocess.DEVNULL).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired):
        return []
    sizes = sorted((int(k), path) for k, _, path in (
        line.partition('\t') for line in said.splitlines()) if k.isdigit())[::-1]
    if not sizes or sizes[0][0] < BIG:
        return []
    return ['项目文件夹有 %d GB 了，告诉用户。最大的：%s' % (sizes[0][0] >> 20, '、'.join(
        '%s %.1f GB' % (os.path.relpath(p, root), k / 1024.0 ** 2) for k, p in sizes[1:4]))]


OLD = """(SELECT id FROM tasks t WHERE state IN ('closed', 'dropped') AND closed < %f
  AND NOT EXISTS (SELECT 1 FROM items WHERE task = t.id AND state != 'closed')
  AND NOT EXISTS (SELECT 1 FROM tasks x WHERE x.state NOT IN ('closed', 'dropped')
    AND (x.parent = t.id OR x.id = t.parent)))"""


def words(db):
    """Of what was closed long ago only titles, summaries, versions and verdicts stay."""
    before = now() - DAYS * 86400
    old = OLD % before
    with tx(db):
        for text in ('UPDATE tasks SET body = NULL WHERE id IN ' + old,
                     'UPDATE candidates SET note = NULL WHERE task IN ' + old,
                     'UPDATE reviews SET body = NULL WHERE candidate IN'
                     ' (SELECT id FROM candidates WHERE task IN %s)' % old,
                     'DELETE FROM says WHERE task IN ' + old,
                     'UPDATE messages SET body = NULL WHERE task IN %s AND id NOT IN'
                     " (SELECT message FROM letters WHERE state IN ('stored', 'notified')"
                     " OR state = 'read' AND messages.kind != 'info')" % old):
            db.execute(text)
        gone = "SELECT id FROM items WHERE state = 'closed' AND by_user = 0 AND closed < ?"
        db.execute('DELETE FROM says WHERE item IN (%s)' % gone, (before,))
        db.execute('UPDATE items SET body = NULL WHERE id IN (%s)' % gone, (before,))
        db.execute('DELETE FROM events WHERE at < ?', (before,))


def handover(db, root, me):
    """What to say when a chat has become long: a new one goes on for a fraction of the tokens."""
    about = me['session'] and people.adapter(me).ask('about', me['session'].split(':', 1)[1]) or {}
    used, share = about.get('context_tokens') or 0, about.get('context') or 0
    if used < LONG and share < 50:
        return []
    mine = rows(db, "SELECT * FROM tasks WHERE owner = ? AND state IN ('doing', 'delivered')"
                    ' ORDER BY id', me['id'])
    return ['这个聊天很长了（上下文 %s），每一句都要全部重读。告诉用户：想省额度，可以开一个新聊天，贴这句：'
            % ('%d%%' % share if share else '%d 万 token' % (used // 10000)),
            '  在 %s 里运行 %s join --takeover %s，接着做。' % (root, mail.command(), me['name']),
            '用户说好，你就先 band leave "做到哪、下一步、没提交的在哪"。用户不换就照旧。'] + [
            '- 手上还有任务 %d %s' % (t['id'], view.short(t['title'])) for t in mine[:5]]
