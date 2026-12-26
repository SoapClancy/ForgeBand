"""What a closed task leaves behind. Files are deleted only in .forgeband/tmp/<number of the task>,
and only what exists elsewhere too or was never kept in Git. Everything else stays and is named."""
import os
import shutil
import subprocess

from . import base, mail, people, work
from .base import now, rows, tx

DAYS = 30              # after this long only the summary of a closed task stays
BIG = 10 * 1024 ** 2   # kB: a project folder that needs a word to the user
LONG = 100000          # tokens in a chat that makes every further word expensive
# All that Git keeps for a checkout with nothing half done. It deletes the rest without a word.
DONE = set('HEAD ORIG_HEAD FETCH_HEAD REBASE_HEAD COMMIT_EDITMSG MERGE_RR AUTO_MERGE logs refs'
           ' index sharedindex commondir gitdir info config locked modules fsmonitor--daemon'
           ' NOTES_MERGE_WORKTREE'.split())


def checkouts(folder):
    """Everything of Git's in there, also a bare repository, which has no .git."""
    return [d for d, below, names in os.walk(folder) if '.git' in below + names
            or 'HEAD' in names and 'objects' in below]


def only_here(d):
    """Why this checkout must stay, or None if Git keeps all of it without this folder."""
    if not os.path.isfile(os.path.join(d, '.git')):
        return '是一个单独的 Git 仓库'
    failed, dirty = work.git(d, 'status', '--porcelain', '-unormal', '--ignore-submodules=none')
    if failed:
        return 'Git 读不了它'
    _, marked = work.git(d, 'ls-files', '-v')      # status is silent about what is not H here
    half = {n.split('.')[0] for n in os.listdir(work.git(
        d, 'rev-parse', '--absolute-git-dir')[1])} - DONE
    if dirty or {x[0] for x in marked.splitlines()} - {'H'} or half:
        return '有没提交的改动，或做了一半的合并、rebase 之类' + ''.join(sorted(half))
    failed, lost = work.git(d, 'rev-list', '-n1', 'HEAD', '--not', '--branches', '--tags',
                            '--remotes')
    return '有不在任何分支上的提交' if failed or lost else None


def remove(path, busy):
    """Delete one thing. Returns why it is still there, or None."""
    if os.path.islink(path) or not os.path.isdir(path):
        return os.remove(path)
    if any((w + os.sep).startswith(base.real(path) + os.sep) for w in busy):
        return '别的任务在用，或有人还没审完，别动'
    found = checkouts(path)
    for d in found:
        if only_here(d):
            return '%s %s' % (os.path.relpath(d, os.path.dirname(path)), only_here(d))
    for d in reversed(found):      # Git looks once more, and refuses what it would lose
        entry = work.git(d, 'rev-parse', '--absolute-git-dir')[1]      # deleted last, or not at all
        if not os.access(os.path.dirname(entry), os.W_OK) or work.git(
                os.path.dirname(entry), 'worktree', 'remove', d)[0] and os.path.isdir(entry):
            return 'Git 不肯删 %s（锁着、有子模块，或沙盒里写不了 .git）' % os.path.basename(d)
    if os.path.isdir(path):
        shutil.rmtree(path)


def files(db, root, i, here):
    """Clean up after task i. Returns what the agent has to know."""
    os.chdir(root)      # Git does nothing in a folder that is gone
    tmp = os.path.join(base.real(root), base.BOX, 'tmp')
    top, kept = os.path.join(tmp, str(i)), []
    active = rows(db, "SELECT id, workdir FROM tasks WHERE state NOT IN ('closed', 'dropped')")
    busy = [base.real(t['workdir']) for t in active if t['workdir']]
    busy += [base.real(top) for _ in rows(      # somebody was not done reviewing
        db, "SELECT 1 FROM letters JOIN messages ON id = message WHERE task = ? AND read AND"
            " job = 'review' AND state = 'dropped' AND candidate IN (SELECT id FROM candidates"
            ' WHERE live)', i)]
    if os.path.isdir(top) and base.real(top) != top:
        kept.append('- %s：它或它上面有链接，通到别处，没动' % top)
    elif os.path.isdir(top):
        whole = base.real(top) in busy or top in checkouts(top)      # not only its parts
        for path in [top] if whole else [os.path.join(top, n) for n in sorted(os.listdir(top))]:
            try:
                why = remove(path, busy)
            except (OSError, base.Stop) as e:
                why = '没删成：%s' % e
            if why:
                kept.append('- %s：%s' % (path, why))
        with base.contextlib.suppress(OSError):      # something is left, or was just written there
            os.rmdir(top)
    out = ['这些没删，看看要不要：'] + kept if kept else []
    other = sorted(set(os.listdir(tmp) if os.path.isdir(tmp) else ())
                   - {str(t['id']) for t in active} - {str(i), '.DS_Store'}
                   - {os.path.relpath(w, base.real(tmp)).split(os.sep)[0] for w in busy})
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
    return [] if not sizes or sizes[0][0] < BIG else [
        '项目文件夹有 %d GB 了，告诉用户。最大的：%s' % (sizes[0][0] >> 20, '、'.join(
            '%s %.1f GB' % (os.path.relpath(p, root), k / 1024.0 ** 2) for k, p in sizes[1:4]))]


OLD = """CREATE TEMP VIEW old AS SELECT id FROM tasks t WHERE state IN ('closed', 'dropped')
  AND closed < %f AND NOT EXISTS (SELECT 1 FROM items WHERE task = t.id AND state != 'closed')
  AND NOT EXISTS (SELECT 1 FROM tasks x WHERE x.state NOT IN ('closed', 'dropped')
    AND (x.parent = t.id OR x.id = t.parent));
CREATE TEMP VIEW gone AS SELECT id FROM items WHERE state = 'closed' AND by_user = 0
  AND closed < %f;
UPDATE tasks SET body = NULL WHERE id IN old; UPDATE candidates SET note = NULL WHERE task IN old;
UPDATE reviews SET body = NULL WHERE candidate IN (SELECT id FROM candidates WHERE task IN old);
UPDATE messages SET body = NULL WHERE task IN old AND id NOT IN (SELECT message FROM letters WHERE
  state IN ('stored', 'notified') OR state = 'read' AND messages.kind != 'info');
DELETE FROM says WHERE (task IN old OR item IN gone) AND created < %f;
UPDATE items SET body = NULL WHERE id IN gone; DELETE FROM events WHERE at < %f;
DROP VIEW old; DROP VIEW gone"""


def words(db):
    """Of what was closed long ago only titles, summaries, versions and verdicts stay."""
    with tx(db):
        for text in (OLD % ((now() - DAYS * 86400,) * 4)).split(';'):
            db.execute(text)


def handover(root, me):
    """What to say when a chat has become long: a new one goes on for a fraction of the tokens."""
    about = me['session'] and people.adapter(me).ask('about', me['session'].split(':', 1)[1]) or {}
    used, share = about.get('context_tokens') or 0, about.get('context') or 0
    if used < LONG and share < 50:
        return []
    return ['这个聊天很长了（上下文 %s），每一句都要全部重读。问用户：要不要开一个新聊天接着做，省额度。'
            % ('%d%%' % share if share else '%d 万 token' % (used // 10000)),
            '不换就照旧，以后不用再问。说好，你先 band leave "做到哪、下一步、没提交的在哪"，再请用户贴：',
            '  在 %s 里运行 %s join --takeover %s，接着做。' % (root, mail.command(), me['name'])]
