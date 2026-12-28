"""What a closed task leaves behind. Files are cleared only in .forgeband/tmp/<number of the task>,
and only what exists elsewhere too or was never kept in Git. That may still be wanted, so what is
not big waits in .forgeband/trash for a week. Everything else stays and is named."""
import os
import shlex
import shutil
import subprocess

from . import base, work
from .base import now, rows, tr, tx

DAYS = 30              # after this long only the summary of a closed task stays
WEEK, HEAVY = 7, 200 * 1024 ** 2      # days in the trash; bytes: a build, not somebody's notes
GONE = '太大，直接删了'
BIG = 10 * 1024 ** 2   # kB: a project folder that needs a word to the user
# Where a build puts what it fetches, and the file beside that: SwiftPM and Xcode, CMake
BUILT = {'checkouts': ['workspace-state.json'], '_deps': ['CMakeCache.txt'],
         'repositories': ['workspace-state.json', 'manifests/manifest.db']}      # or its cache
# What .git holds with nothing half done. Of a checkout Git deletes the rest without a word.
DONE = set('objects packed-refs shallow hooks description branches HEAD ORIG_HEAD FETCH_HEAD index'
           ' REBASE_HEAD COMMIT_EDITMSG MERGE_RR AUTO_MERGE NOTES_MERGE_WORKTREE logs refs config'
           ' sharedindex reftable commondir gitdir info locked modules lfs'
           ' fsmonitor--daemon'.split())
MADE = '^(commit|cherry|am|revert|merge|pull)'      # somebody worked: a build only checks out


def changed(d):
    """What no commit has: a change, also one that Git was told not to see, or half a merge."""
    failed, dirty = work.git(d, 'status', '--porcelain', '-unormal', '--ignore-submodules=none')
    if failed:
        return tr('Git 读不了它')
    marked = [x.split('\t', 1) for x in work.git(d, 'ls-files', '-vsz')[1].split('\0')[:-1]]
    half = {n.split('.')[0] for n in os.listdir(work.git(
        d, 'rev-parse', '--absolute-git-dir')[1])} - DONE
    # status is silent about what is not H, and about files where a submodule was not fetched
    if dirty or half or [p for x, p in marked if x[0] != 'H' and os.path.lexists(d + '/' + p)
                         or ' 160000 ' in x and '.git' not in next((
                             b + n or ['.git'] for _, b, n in os.walk(d + '/' + p)), ['.git'])]:
        return tr('有没提交的改动，或做了一半的合并、rebase 之类') + tr('（%s）') % tr('、').join(
            sorted(half)) * bool(half)


def fetched(d):
    """A build put it there, and fetches the same again: no repository in it has anything new."""
    up, name = os.path.split(os.path.dirname(d))
    return any(os.path.isfile(up + '/' + n) for n in BUILT.get(name, ())) and not any(
        os.path.ismount(x) or (work.git(x, 'config', 'remote.origin.mirror')[1] != 'true'
            or os.path.isdir(x + '/logs')) and (changed(x) or (0, '') != work.git(x, 'rev-list',
            '-n1', '--all', '--reflog', 'HEAD', '--not', '--tags', '--remotes', '--alternate-refs')
            or work.git(x, 'log', '-g', '-1', '-E', '--grep-reflog=' + MADE)[1])
        or os.path.exists(work.git(x, 'rev-parse', '--absolute-git-dir')[1] + '/locked')
        for x in {d} | {{'objects', 'refs'} <= set(below) and work.git(
                g, 'rev-parse', '--show-toplevel')[1] or g for g, below, names in os.walk(d)
            if '.git' in below + names or os.path.ismount(g)
            or {'objects', 'refs'} <= set(below) and not g.endswith('/.git')})


def checkouts(folder):
    """Everything of Git's in there, also bare or a mounted disk, but not what a build fetched."""
    found = []
    for d, below, names in os.walk(folder):
        if '.git' in below + names or 'HEAD' in names and 'objects' in below or os.path.ismount(d):
            mine = not fetched(d)
            found += [d] * mine
            below[:] = below * mine
    return found


def only_here(d, version):
    """Why this checkout must stay, or None if Git keeps all of it without this folder."""
    if not os.path.isfile(os.path.join(d, '.git')):
        return tr('是一个单独的 Git 仓库，或挂着的盘（先推出）')
    failed, lost = work.git(d, 'rev-list', '-n1', '--ignore-missing', 'HEAD', version or 'HEAD',
                            '--glob=refs/worktree', '--not', '--branches', '--tags', '--remotes')
    return changed(d) or (tr('有不在任何分支上的提交') if failed or lost else None)


def aside(path, trash):
    """Not in Git, and nobody may have looked: a list, a log. Only what is big is GONE at once."""
    if base.real(trash) != trash:
        return tr('没进 Git。本来要挪到 %s，但那里有链接，通到别处，没动') % trash
    size = sum(os.lstat(os.path.join(d, n)).st_size for d, _, names in os.walk(path) for n in (
        names)) if os.path.isdir(path) else os.lstat(path).st_size
    if 0 < size <= HEAVY and not os.path.islink(path):
        os.makedirs(trash, exist_ok=True)
        to = first = os.path.join(trash, os.path.basename(path))
        while os.path.lexists(to):      # never over what waits there already
            to = '%s-%d' % (first, int(to[len(first) + 1:] or 1) + 1)
        os.rename(path, to)
        return os.utime(trash, (now(), now()))
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)
    return GONE if size > HEAVY else None


def empty(trash):
    """Only what this tool put there: it goes by the number of a task. Never through a link."""
    for name in os.listdir(trash) if os.path.isdir(trash) and base.real(trash) == trash else ():
        path = os.path.join(trash, name)
        if name.isdigit() and os.lstat(path).st_mtime < now() - WEEK * 86400:
            shutil.rmtree(path, ignore_errors=True)


def remove(path, busy, version, trash):
    """Clear one thing away. Returns why it is still there, None, or GONE."""
    if os.path.islink(path) or not os.path.isdir(path):
        return aside(path, trash)
    if any((w + os.sep).startswith(base.real(path) + os.sep) for w in busy):
        return tr('别的任务在用，或有人还没审完、在等回话，别动')
    found = checkouts(path)
    for d, why in ((d, w) for d in found for w in [only_here(d, version)] if w):
        return '%s %s' % (os.path.relpath(d, os.path.dirname(path)), why)
    for d in reversed(found):      # Git looks once more, and refuses what it would lose
        entry = work.git(d, 'rev-parse', '--absolute-git-dir')[1]      # deleted last, or not at all
        if not os.access(os.path.dirname(entry), os.W_OK) or work.git(
                os.path.dirname(entry), 'worktree', 'remove', d)[0] and os.path.isdir(entry):
            inside = entry.split('/.git/')[-1].split('/') + os.listdir(entry)      # or it is one
            why = tr('锁着，解锁再删') if 'locked' in inside else tr('有子模块，先看它里面有没有别处没有的提交') if (
                'modules' in inside) else tr('沙盒里写不了 .git，或在用')
            return tr('Git 不肯删 %s：%s') % (os.path.basename(d), why)
    return aside(path, trash) if os.path.isdir(path) else None


def files(db, root, i, here):
    """Clean up after task i. Returns what the agent has to know."""
    os.chdir(root)      # Git does nothing in a folder that is gone
    tmp = os.path.join(base.real(root), base.BOX, 'tmp')
    top, kept, gone, live = os.path.join(tmp, str(i)), [], [], work.live(db, i)
    trash = os.path.join(base.real(root), base.BOX, 'trash')
    empty(trash)
    trash = os.path.join(trash, str(i))
    active = rows(db, "SELECT id, workdir FROM tasks WHERE state NOT IN ('closed', 'dropped')")
    # Where it was, and by the place in tmp: the project may have been moved since
    busy = [base.real(w) for t in active for w in (
        t[1] or tmp + '/none', os.path.join(tmp, str(t[1]).split('/.forgeband/tmp/')[-1]))]
    # Who waits for an answer, or began (also: whoever it replaced) and is not done. Who left will
    # not finish a review; its other work is for whoever comes after it.
    busy += [base.real(top) for _ in rows(db, '''SELECT max(m.id), state FROM letters JOIN messages
        m ON m.id = message JOIN agents a ON a.id = recipient WHERE task = ?1 AND successor IS NULL
        AND (candidate IS NULL OR left_at IS NULL) AND (kind = 'ask' AND reply_to AND state !=
        'handled' OR recipient IS NOT (SELECT owner FROM tasks WHERE id = ?1) AND (job = 'review'
        OR state NOT IN ('handled', 'dropped')) AND read) GROUP BY recipient, job
        HAVING state != 'handled' ''', i)]
    if os.path.isdir(top) and base.real(top) != top:
        kept.append(tr('- %s：它或它上面有链接，通到别处，没动') % top)
    elif os.path.isdir(top):
        whole = base.real(top) in busy or top in checkouts(top) or set(BUILT) & set(os.listdir(top))
        for path in [top] if whole else [os.path.join(top, n) for n in sorted(os.listdir(top))]:
            try:
                why = remove(path, busy, live and live['version'], trash)
            except (OSError, base.Stop) as e:
                why = tr('没删成：%s') % e
            if why:
                (gone if why == GONE else kept).append(tr('- %s：%s') % (path, tr(why)))
        with base.contextlib.suppress(OSError):      # something is left, or was just written there
            os.rmdir(top)
    out = [tr('这些没删，看看要不要：')] + kept if kept else []
    out += [tr('没进 Git，又超过 %d MB 的：') % (HEAVY >> 20)] + gone if gone else []
    if os.path.isdir(trash) and base.real(trash) == trash:
        out.append(tr('没进 Git 的挪到了 %s，%d 天后删：%s。还要用的现在搬走。') % (
            trash, WEEK, tr('、').join(sorted(os.listdir(trash))[:9])))
    other = sorted(set(os.listdir(tmp) if os.path.isdir(tmp) else ())
                   - {str(t['id']) for t in active} - {str(i), '.DS_Store'}
                   - {os.path.relpath(w, base.real(tmp)).split(os.sep)[0] for w in busy})
    if other:
        out.append(tr('%s 里还有没关闭的任务都不用的：%s。用过的 AI 都同意就删；'
                   '有没提交的改动、没合并的提交，或看不出是谁的，先问用户。') % (tmp, tr('、').join(other[:9])))
    return out if os.path.isdir(here) else out + [tr('你刚才所在的文件夹删掉了，先 cd %s') % shlex.quote(root)]


def size(root):
    """A word about a project folder that has grown too big."""
    try:
        said = subprocess.run(['du', '-xkd', '1', root], stdout=subprocess.PIPE, timeout=15,
                              stderr=subprocess.DEVNULL).stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired):
        return []
    sizes = sorted((int(k), path) for k, _, path in (
        line.partition('\t') for line in said.splitlines()) if k.isdigit())[::-1]
    return [] if not sizes or sizes[0][0] < BIG else [
        tr('项目文件夹有 %d GB 了，告诉用户。最大的：%s') % (sizes[0][0] >> 20, tr('、').join(
            '%s %.1f GB' % (os.path.relpath(p, root), k / 1024.0 ** 2) for k, p in sizes[1:4]))]


OLD = """CREATE TEMP VIEW old AS SELECT id FROM tasks t WHERE state IN ('closed', 'dropped')
  AND closed < %f AND NOT EXISTS (SELECT 1 FROM items WHERE task = t.id AND state != 'closed')
  AND NOT EXISTS (SELECT 1 FROM tasks x WHERE x.state NOT IN ('closed', 'dropped')
    AND (x.parent = t.id OR x.id = t.parent));
CREATE TEMP VIEW gone AS SELECT id FROM items WHERE state = 'closed' AND by_user = 0
  AND closed < %f AND replaced_by IS NULL;
UPDATE tasks SET body = NULL WHERE body IS NOT NULL AND id IN old;
UPDATE candidates SET note = NULL WHERE note IS NOT NULL AND task IN old;
UPDATE reviews SET body = NULL WHERE body IS NOT NULL AND candidate IN (SELECT id FROM candidates
  WHERE task IN old);
UPDATE messages SET body = NULL WHERE body IS NOT NULL AND task IN old AND NOT EXISTS (SELECT 1
  FROM letters WHERE message = messages.id AND (state IN ('stored', 'notified')
  OR state = 'read' AND messages.kind != 'info'));
DELETE FROM says WHERE (task IN old AND item IS NULL OR item IN gone AND task IS NULL)
  AND created < %f;
UPDATE items SET body = NULL WHERE body IS NOT NULL AND id IN gone; DROP VIEW old; DROP VIEW gone;
DELETE FROM events WHERE at < %f AND NOT %s"""


def words(db):
    """Of what was closed long ago only titles, summaries, versions and verdicts stay."""
    with tx(db):
        for text in (OLD % ((now() - DAYS * 86400,) * 4 + (base.begins('交班：%s'),))).split(';'):
            db.execute(text)
