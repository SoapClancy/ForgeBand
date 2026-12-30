"""The `band` command."""
import argparse
import contextlib
import os
import posixpath
import shlex
import sqlite3
import sys
import time

from . import base, board, clean, device, mail, people, quota, view, waiting, work
from .base import Stop, now, one, rows, tr, tx

HERE = os.path.dirname(os.path.realpath(__file__))


FAR = """

代码在服务器上
这个项目的代码在 %s，这台电脑上没有。读、改、提交、跑测试都用 ssh 到那边做；band 命令只在这台电脑上运行，不用装到服务器上。
交付和审查时，工具自己用 ssh 去那边核对提交。单独的工作目录用 band task claim 编号 --dir 那边的完整路径 登记。
要在那边建 .forgeband/ 之前，先在 .git/info/exclude 里写一行 .forgeband/，别改项目的 .gitignore。任务关了，工具清不到那边：自己建的自己删。"""


def rules_text(db, agent, as_name, root):
    if people.apart(db, agent['id']):      # its card says it all
        return tr('规则 %s（命令都写成 %s …）') % (base.VERSION, mail.command(root, as_name))
    return with_tmp(root, tr('规则 %s（命令都写成 %s …）\n%s\n\n你这家的特点\n%s') % (
        base.VERSION, mail.command(root, as_name), base.page('rules.md'),
        notes(agent, as_name, root))) + (tr(FAR) % base.far(root) if base.far(root) else '')


def notes(agent, as_name, root):
    return tr(people.adapter(agent).NOTES).format(band=mail.command(root, as_name))


def pages(agent, text):
    """Some apps leave out the middle of what a command prints: then it comes in pieces."""
    most, out = agent and people.adapter(agent).MOST, ['']
    for line in text.split('\n'):
        if most and out[-1] and len((out[-1] + line).encode()) > most:
            out.append('')
        out[-1] += line + '\n'
    return out


def with_tmp(root, text):
    """In a worktree a relative path would create a second, unprotected folder."""
    return text.replace('.forgeband/tmp', os.path.join(base.far(root) or root, base.BOX, 'tmp'))


def cards(db, agent, root):
    return with_tmp(root, '\n\n'.join(people.role_cards()[r][1] for r in people.roles_of(
        db, agent['id']) if r in people.role_cards()))


def status(db, agent, as_name, over=False):
    if agent['left_at'] or agent['successor']:
        return tr('你是 %s，已经交班，什么都不用做。') % agent['name']
    ok = mail.reachable(db, agent)
    tail = tr('规则 %s，看不到全文就运行 band rules') % base.VERSION
    if base.numbers(agent['rules']) < base.numbers(base.VERSION):
        tail = tr('规则有新版 %s，运行 band rules') % base.VERSION
    alone = people.apart(db, agent['id'])      # it reads its letters when it runs a command
    hint = '' if ok or alone else tr('（没人能替你收信）') if people.adapter(agent).PUSH else \
        tr('（在后台运行 %s watch）') % mail.command(base.get(db, 'root'), as_name)
    tail = ''.join(tr('占着 %s，%s｜') % (u['name'], tr('正托人放掉：再领、收到「领到了」才用') if device.given_back(
        db, agent, u) else device.left(u) + (tr('：再领一次或放掉') if u['until'] < now() + 300 else ''))
        for u in device.held(db, agent)) + tail
    todo = tr('用户叫停中：停下手上的事，band end，结束这一轮｜') if mail.paused(db, agent) else \
        ''.join(x + tr('｜') for x in [quota.advice(db, agent)] if x)
    seen = "('info')" if over and ok else "('ask', 'user', 'test', 'info')"      # others wake it
    return tr('%s你是 %s｜未读 %d｜%s%s｜%s') % (todo, agent['name'], mail.unread(db, agent['id'], (
        seen)), tr('只用模拟器') if alone else tr('收信：通') if ok else tr('收信：不通'), hint, tail)


def text_of(value):
    return sys.stdin.read().strip() if value == '-' else value


def lengthy(text):
    n = view.tokens(text or '')
    if n > 500:
        print(tr('写了约 %d token，有点长，对方读它也花额度。下次信里只留要点（改了什么、要看哪里、没试过什么），'
                 '其余写进文件，给个位置。') % n)


def told(db, ids):
    """After sending: who will not hear about it, and what to do then."""
    out = []
    for i in ids:
        a = one(db, 'SELECT * FROM agents WHERE id = ?', i)
        wait = quota.until(db, a)
        if wait or mail.paused(db, a):
            out.append(tr('%s %s，先做别的。') % (a['name'], tr('额度用完了，预计 %s 再叫它') % base.clock(
                wait) if wait else tr('被用户叫停了，继续以后才会看到')))
        elif a['wake_count'] >= mail.TRIES:
            out.append(tr('叫了 %s %d 次没反应，要用户点一下它。先做别的。') % (a['name'], a['wake_count']))
        elif a['wake_error']:
            out.append(tr('没叫醒 %s：%s') % (a['name'], a['wake_error']))
        elif not mail.reachable(db, a) and mail.unread(db, i) and not a['wake_sent']:
            out.append(tr('%s 现在收不到信。信已存好，%s') % (a['name'], tr('请用户打开面板，才有人叫它。')
                       if people.adapter(a).PUSH else tr('它回来就会看到。')))
    return out


# ---- commands: each prints, and returns the ids it wrote to

def c_join(db, c):
    if c.a.role:
        c.a.role = [people.role_key(r) for r in c.a.role]
    if c.a.takeover:
        # refuse before anyone new is created, and a part of the name may fit that one too
        c.a.takeover = people.replaceable(db, c.a.takeover)['name']
    i, c.as_name, first = people.join(db, new=c.a.new, as_name=c.as_name, cwd=os.getcwd())
    c.me = one(db, 'SELECT * FROM agents WHERE id = ?', i)
    people.says(db, i, 'busy')
    print(tr('你是 %s，%s 家的。') % (c.me['name'], c.me['provider']))
    if c.as_name and first:
        print(tr('工具认不出这个聊天，所以以后每条命令都要带：--as %s\n末尾 4 位数字只有你知道，别写给别人。') % c.as_name)
    elif not c.as_name:
        print(tr('不对的话（比如你其实是别家的模型）：band join --new 你是哪家'))
    if c.a.takeover:
        was = people.find(db, c.a.takeover, left=True)
        old, words = people.take_over(db, c.me, c.a.takeover)
        used = device.held(db, was, here=True)      # by now it can get no more
        if used or waiting.waits(device.me_as(db, was), base.get(db, 'root')):
            said = device.do(db, c.me, 'inherit', was['id'])
            print(tr('它占着设备。') + said if used else tr('它在排队等设备，也归你了：不等了就 band device release'))
        print(tr('已接替 %s，它的任务、角色和没处理的信都归你。%s') % (old, tr('\n它说：') + words if words else ''))
    with tx(db):
        for r in c.a.role or []:
            db.execute('INSERT OR IGNORE INTO roles VALUES (?, ?)', (i, r))
        db.execute('UPDATE agents SET rules = ? WHERE id = ?', (base.VERSION, i))
        if not c.me['wake_ok'] and not people.apart(db, i) and not mail.unread(db, i, "('test')"):
            mail.post(db, None, [i], 'test', None)
    quota.refresh(db)
    if base.get(db, 'registered') != c.root:
        print(tr('面板还不知道这个项目，没有面板就没人替你们送信。请用户在这个文件夹里运行一次：%s panel') % mail.command())
    if not c.is_git and not people.apart(db, i):
        print(tr('这里不是 Git 项目：一般和高风险的任务要审查一个提交，先问用户要不要 git init。'))
    if not people.roles_of(db, i):
        print(tr('你还没有角色：band role %s（可以几个）') % '/'.join(
            t for t, _ in people.role_cards().values()))
    apart, most = people.apart(db, i), people.adapter(c.me).MOST
    for part in ([notes(c.me, c.as_name, c.root)] if most and not apart else [
            rules_text(db, c.me, c.as_name, c.root), cards(db, c.me, c.root)]) + [
                sims() if apart else view.page(db, c.root, c.me)]:
        if part:
            print('\n' + part)
    if most and not apart:
        in_pieces(db, c)
    print()


def in_pieces(db, c):
    with tx(db):
        db.execute('UPDATE agents SET rules = NULL WHERE id = ?', (c.me['id'],))
        db.execute('DELETE FROM meta WHERE key = ?', ('rules-%d' % c.me['id'],))
    print(tr('\n还没完：规则要单独看，不然会被截断。现在运行 %s rules，照着做。') % mail.command(
        c.root, c.as_name))


def c_leave(db, c):
    with tx(db):
        for t in rows(db, "SELECT id, workdir FROM tasks WHERE owner = ? AND state IN"
                          " ('doing', 'delivered')", c.me['id']):
            work.tell(db, c.me, t['id'], tr('交班时说：%s（工作目录 %s）') % (c.a.why, t['workdir']))
        mail.farewell(db, c.me, c.a.why)
        db.execute('UPDATE agents SET left_at = ?, waiting = NULL, waiting_until = NULL'
                   ' WHERE id = ?', (now(), c.me['id']))
        base.note(db, c.me['id'], tr('交班：%s') % c.a.why)
    freed = device.let_go(db, c.me, here=True)
    if freed:
        print(freed)
    print(tr('已交班，不用再运行别的命令。你的任务别人可以直接接；新聊天接替你：band join --takeover %s') % c.me['name'])


def c_role(db, c):
    was = people.apart(db, c.me['id'])
    with tx(db):
        for r in map(people.role_key, c.a.roles):
            db.execute('DELETE FROM roles WHERE agent = ? AND role = ?' if c.a.drop else
                       'INSERT OR IGNORE INTO roles VALUES (?, ?)', (c.me['id'], r))
        base.note(db, c.me['id'], tr('%s角色：%s') % (
            tr('放下') if c.a.drop else tr('担任'), tr('、').join(c.a.roles)))
    if was and not people.apart(db, c.me['id']):
        if people.adapter(c.me).MOST:
            return in_pieces(db, c)
        print(rules_text(db, c.me, c.as_name, c.root))      # it has never seen those
    print(cards(db, c.me, c.root) or tr('你现在没有角色'))


def c_who(db, c):
    for a in people.team(db):
        print(view.team_line(view.agent_view(db, a)) + (
            tr('｜编号 %s') % a['address'] if a['address'] else ''))


def c_state(db, c):
    print(view.page(db, c.root, c.me, status(db, c.me, c.as_name) if c.me else ''))


def guide(name):
    """A longer text on one subject, which a role card names and nobody needs all the time."""
    there = {}
    for tongue in base.LANGUAGES:
        for f in ('languages.md', 'wording.md', 'launch.md'):
            text = base.page(os.path.join('guides', f), tongue)
            there[text.split('\n')[0].strip('# ')] = f
    if name.lower() not in there:
        raise Stop(tr('没有「%s」。有的：%s') % (name, tr('、').join(there)))
    return base.page(os.path.join('guides', there[name.lower()])).replace(
        '{tool}', 'python3 ' + shlex.quote(os.path.join(base.door(), 'forgeband', 'wording.py')))


def c_rules(db, c):
    if c.a.part and not c.a.part.isdigit():
        return print(guide(c.a.part))
    some = pages(c.me, rules_text(db, c.me, c.as_name, c.root) + '\n\n' + cards(
        db, c.me, c.root))
    key = 'rules-%d' % c.me['id']
    was = (base.get(db, key) or '').split()      # in order, or one would be left out
    seen = int(was[1]) if was[:1] == [base.VERSION] else 0
    n = min(max(int(c.a.part or 1), 1), len(some), seen + 1)
    print(some[n - 1].strip('\n'))
    if n < len(some):
        base.put(db, key, '%s %d' % (base.VERSION, n))
        return print(tr('\n还没完，单独运行：%s rules %d') % (mail.command(c.root, c.as_name), n + 1))
    db.execute('UPDATE agents SET rules = ? WHERE id = ?', (base.VERSION, c.me['id']))


def c_inbox(db, c):
    if getattr(c.a, 'id', None):      # `end` hands out letters too
        m = one(db, 'SELECT * FROM mailbox WHERE id = ? AND recipient = ?', c.a.id, c.me['id'])
        if not m:
            raise Stop(tr('没有给你的信 %d') % c.a.id)
        return print(view.message(db, m))
    old, new = mail.inbox(db, c.me['id'])
    for head, some in (tr('你上次没做完的（先看看是不是其实已经做了，做了就 band done 编号）：'), old), (tr('新的：'), new):
        if some:
            print(head)
        for m in some:
            again = m in old
            print(view.message(db, m, again) + (
                view.already_done(db, c.me['id'], m) if again else ''))
    if not old and not new:
        print(tr('没有信'))
    print(board.heard(db, c.me), end='')
    hint = board.remind(db, c.me)
    mine = rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'", c.me['id'])
    if mine:
        if people.expected(c.me):
            print(tr('你登记着在等「%s」，到 %s。等完了：band wait 完了 0') % (
                c.me['waiting'], base.clock(c.me['waiting_until'])))
        print(tr('你手上的：') + tr('；').join(
            tr('任务 %d %s') % (t['id'], view.short(t['title'])) for t in mine))
    if any(m['kind'] in ('ask', 'user') for m in list(old) + list(new)):
        print(tr('做完：band done 编号；对方等结果的，改用 band send --re 编号 "…" 回它。审查和交付会自动算处理完。'))
    if hint:
        print(hint)


def deaf(db, c):
    """Letters have woken it before, and now nothing listens: said once, then it may end."""
    me, key = c.me, 'deaf-%d' % c.me['id']
    if not me['wake_ok'] or people.adapter(me).PUSH and me['session'] or (      # others wake it
            people.apart(db, me['id']) or mail.paused(db, me)):
        return False
    if base.get(db, key):
        return False
    for _ in range(16):      # what was started a moment ago needs some seconds
        if mail.reachable(db, me):
            return False
        time.sleep(0.5)
    base.put(db, key, now())
    return True


def c_end(db, c):
    if deaf(db, c):
        return print(tr('先别收工：你没在收信，结束以后来信叫不醒你。先在后台运行 %s watch，再 band end。\n'
                        '用户让你别听了，或者实在开不了：直接再运行一次 band end。') % mail.command(
                            c.root, c.as_name))
    if not mail.finish(db, c.me):
        print(tr('先别收工，还有没读的信。办完再 band end。'))
        return c_inbox(db, c)
    db.execute('DELETE FROM meta WHERE key = ?', ('deaf-%d' % c.me['id'],))
    left, held = mail.left(db, c.me['id']), device.held(db, c.me)
    go = not (mail.paused(db, c.me) or quota.until(db, c.me) or people.apart(db, c.me['id']))
    roles = set(people.roles_of(db, c.me['id']))
    more = work.spare(db, c.me, not roles or bool(roles - {'review', 'research'})) if go else []
    left += [tr('没人接的任务 %d 个（band task next）') % len(more)] * bool(more)
    left += unclosed(db, c)
    check = work.to_check(db, c.me)
    left += [tr('说是修好了、等你核对的 %s（对就 band item close 编号 "怎么核对的"，不对就 band item bounce）')
             % tr('、').join('#%d' % n for n in check)] * bool(check)
    print(tr('收工了，结束这一轮。') + (tr('没办完的：') + tr('、').join(left)) * bool(left) + (
        tr('。卡住的只停那一件：有哪件不用等人，就别停，接着做。') * bool(left and go)) + (
        held and tr('还占着 %s：用完了就先关掉、band device release，再结束；下一轮还要用就不用管。') % tr('、').join(
            u['name'] for u in held) or ''))
    asked = {o['task'] for o in view.asked(db, c.me['id'])}
    for t in rows(db, "SELECT * FROM tasks WHERE owner = ? AND state = 'doing'", c.me['id']):
        what = work.aside(db, t)
        if what and what[2]:
            print(tr('%s 关了，接着做任务 %d。') % (what[0], t['id']))
        elif go and not (what or people.expected(c.me) or t['id'] in asked):
            print(tr('任务 %d 没做完，网页会叫用户来看。能做就接着做；在等，就先放着：band task park %d "用大白话写在等什么"'
                     ' --task 编号（或 --item 编号；要用户说话的用 --user）') % (t['id'], t['id']))
    c.over = True


def c_send(db, c):
    body = text_of(c.a.body)
    if not body:
        raise Stop(tr('信是空的'))
    with tx(db):
        to, m = c.a.to, c.a.re and one(db, 'SELECT * FROM messages WHERE id = ?', c.a.re)
        if c.a.re:
            if not m:
                raise Stop(tr('没有信 %s') % c.a.re)
            mail.handle(db, c.me['id'], [c.a.re])
            if not to and m['kind'] == 'user':      # nobody's letter: the dashboard shows it
                mail.post(db, c.me['id'], None, 'info', body, reply_to=c.a.re)
                return print(tr('回好了，用户在面板上看得到'))
            if not to and not m['sender']:
                raise Stop(tr('信 %s 是工具发的，不用回：band done %s') % (c.a.re, c.a.re))
            to = to or people.name_of(db, people.heir(db, m['sender']))
        if not to:
            raise Stop(tr('写明收件人：--to 名字、--to one:角色（工具挑一个）、--to role:角色，或 --to all'))
        one_of, why = to.startswith(('one:', '一个:')), ''
        if one_of:
            i, why = work.helper(db, c.me['id'], to.split(':', 1)[1], c.a.task or m and m['task'])
        ids = [i] if one_of else mail.recipients(db, c.me['id'], to)
        if c.me['id'] in ids:
            raise Stop(tr('不能发给自己'))
        n = mail.post(db, c.me['id'], ids, 'info' if c.a.info else 'ask', body,
                      c.a.task or m and m['task'], m and m['candidate'], reply_to=c.a.re)
    print(tr('信 %d 已存好，给 %s') % (n, tr('、').join(people.name_of(db, i) for i in ids)) + (
        tr('：') + why if why else ''))
    lengthy(body)
    return [] if c.a.info else ids


def c_done(db, c):
    with tx(db):
        mail.handle(db, c.me['id'], c.a.ids)
    print(tr('已处理'))


def unclosed(db, c):
    return [tr('审过了没收尾的任务 %d（现在就 band task close；还得等什么，就写明：band task note %d "在等…"）')
            % (i, i) for i, _, why in work.ripe(db, c.me['id']) if not why]


def c_wait(db, c):
    db.execute('UPDATE agents SET waiting = ?, waiting_until = ? WHERE id = ?',
               (c.a.what, now() + c.a.minutes * 60, c.me['id']))
    print(tr('记下了：在等「%s」，%d 分钟内不算你卡住。') % (c.a.what, c.a.minutes) if c.a.minutes else tr('好，不等了'))
    print(*unclosed(db, c), sep='\n', end='\n' * bool(unclosed(db, c)))


def c_watch(db, c):
    if people.adapter(c.me).PUSH and c.me['session']:
        raise Stop(tr('你不用开监听：处理完就结束这一轮，有信会叫醒你。'))
    host = people.adapter(c.me).ask('client_pid', os.environ)
    if mail.watch(c.root, c.me['id'], host, tick=c.a.tick):
        band = mail.command(c.root, c.as_name)
        print(tr('先运行 %s inbox，再重新在后台运行 %s watch，然后干活。') % (band, band))
    else:
        c.me = None      # no status line: nothing on it asks for anything either


def c_usage(db, c):
    quota.refresh(db, [quota.parse(c.me, w) for w in c.a.windows])
    if c.a.stop:
        when = quota.until(db, c.me)
        if not when:
            raise Stop(tr('登记的额度还没到停下线，不用停。到线了就先登记读数，再 --stop。'))
        with tx(db):
            mail.post(db, c.me['id'], [c.me['id']], 'ask', tr('额度恢复了，接着做：') + c.a.stop)
        print(device.let_go(db, c.me) or tr('没有占着设备'))
        print(tr('记下了。band end，然后结束这一轮，预计 %s 恢复%s') % (
            base.clock(when), tr('后会叫你。') if mail.reachable(db, c.me) else
            tr('。可是现在收信不通，到时没人能叫你：先按状态行说的接通，不行就告诉用户。')))
    else:
        print(tr('；').join(tr('%s 已用 %d%%') % (quota.span(r['minutes']), r['used']) + quota.money(r)
                       for r in quota.known(db, c.me)) or tr('没有额度读数'))


def sims():
    d = device.look()
    used = [tr('%(name)s｜%(agent)s｜%(path)s｜%(why)s｜%(left)s') % u for u in device.listed()] + [
        tr('｜').join([s['name'], s['state']] + s['words']) for s in d['devices']]
    return '\n'.join((used or [tr('没人占着什么')]) + waiting.told() + [
        tr('关着的模拟器，谁都能领，报型号就行：') + tr('、').join(name for _, name in d['off'])] * bool(d['off']))


def c_device(db, c):
    a = c.a
    if a.do in ('list', 'link'):
        return print(sims() if a.do == 'list' else device.link(db, c.me))
    args = {'claim': ['things', 'why', 'minutes', 'user_ok', 'wait'], 'ask': ['what', 'why'],
            'release': ['things', 'leave_on'], 'later': ['left']}[a.do]
    args = [getattr(a, x) for x in args]      # an older listener may do it for a sandbox
    print(device.do(db, c.me, a.do, *(args if a.do != 'claim' or a.wait else args[:-1])))


def c_board(db, c):
    a = c.a
    if a.do == 'list':
        return print(board.text(a.all))
    args = [a.id, a.down] if a.do == 'vote' else [text_of(a.body), a.other] if a.do == 'say' else [
        a.id, text_of(a.body), a.done]
    print(device.do(db, c.me, a.do, *args))
    board.was_there(db, c.me)


def c_pause(db, c):
    with tx(db):
        if c.a.all or not mail.paused(db, c.me):      # stopped with everybody, it goes on with them
            mail.pause(db, None if c.a.all else [c.me['id']])
    print(tr('已叫停。用户说继续时：band resume') + (' --all' if c.a.all else ''))


def c_resume(db, c):
    with tx(db):
        mail.resume(db, None if c.a.all else [c.me['id']], c.me['id'], alone=not c.a.all)
    print(tr('继续'))


def c_task(db, c):
    a, do = c.a, c.a.do
    if do == 'list':
        sql = 'SELECT * FROM tasks ORDER BY id' if a.all else view.TASKS
        print('\n'.join(view.task_line(db, t) for t in rows(db, sql)) or tr('没有任务'))
    elif do == 'show':
        print(view.task_text(db, c.me, work.task(db, a.id)))
    elif do == 'note':
        with tx(db):
            work.task(db, a.id)
            work.tell(db, c.me, a.id, text_of(a.text))
        print(tr('记在任务 %d 上了') % a.id)
    elif do == 'park':
        work.set_aside(db, c.me, a.id, text_of(a.text), a.task, a.item, a.user)
        print(tr('任务 %d 先放着了，不算你停下。') % a.id + (
            tr('网页会请用户说一句。') if a.user else tr('等的那件关了，会写信叫你接着做。')))
    elif do == 'add':
        i = work.add(db, c.me, a.title, text_of(a.body), a.risk, a.files, a.parent, a.role)
        print(tr('任务 %d 建好了，%s风险。自己做：band task claim %d') % (
            i, work.label(work.RISK, work.task(db, i)['risk']), i))
    elif do in ('claim', 'next'):
        if quota.until(db, c.me):
            raise Stop(tr('现在不接新任务。') + quota.advice(db, c.me))
        folder, far = base.real(a.dir or os.getcwd()), base.far(c.root)
        if far:
            host, _, there = far.partition(':')
            if base.SPOT.match(a.dir or '') and not a.dir.startswith(host + ':'):
                raise Stop(tr('这个项目的代码在 %s，不能去别的服务器：%s') % (far, a.dir))
            folder = '%s:%s' % (host, posixpath.normpath(posixpath.join(
                there, (a.dir or '').partition(':')[2] or a.dir or '')))
        elif not a.dir and base.find_root(folder)[0] != c.root:      # called with -C from elsewhere
            folder = c.root
        t = work.claim(db, c.me, a.id, folder) if do == 'claim' else \
            work.claim_next(db, c.me, folder)
        print(view.task_text(db, c.me, t) if t else tr('没有能接的任务'))
        if t and not work.does(db, t['id']) and one(
                db, "SELECT 1 FROM items WHERE state = 'open' AND kind != 'decision'"):
            print(tr('要做的是记着的哪条（待办、问题、功能）就接上：band item do 编号 --task %d。'
                     '审过关掉，它们跟着算做完。') % t['id'])
    elif do == 'release':
        work.release(db, c.me, a.id, a.why, wrote=not a.wrote_nothing)
        print(tr('任务 %d 交出去了') % a.id)
    else:
        here = os.getcwd()      # if that folder is gone, stop before anything is done
        done, left = work.close(db, c.me, a.id, text_of(a.summary), drop=do == 'drop')
        print(tr('任务 %d %s') % (a.id, tr('不做了') if do == 'drop' else tr('关闭了')))
        for ids, words in (done, tr('这些也跟着关了：%s')), (left, tr('做完了，还要等人确认：%s')):
            if ids:
                print(words % tr('、').join('#%d' % n for n in ids))
        trouble = base.backup(db, c.root)
        if trouble:
            print(tr('但是团队数据库没备份成：%s。请告诉用户。') % trouble)
        else:
            with contextlib.suppress(sqlite3.Error):      # the next one that is closed does it
                clean.words(db)
        shared = base.backup_shared()
        if shared:
            print(tr('共用数据库没备份成：%s。请告诉用户。') % shared)
        if base.far(c.root):
            print(tr('服务器上的工作目录和临时文件，工具清不到：你自己建的，用完就删。'))
        for line in clean.files(db, c.root, a.id, here) + clean.size(c.root):
            print(line)


def c_deliver(db, c):
    note = text_of(c.a.note)
    v, asked, dirty = work.deliver(db, c.me, c.a.id, c.a.commit, os.getcwd(), note,
                                   c.a.to, c.a.re or ())
    lengthy(note)
    print(tr('任务 %d 已交付：%s') % (c.a.id, v['version'] or tr('（没有提交号）')))
    if dirty:
        print(tr('注意：工作目录里还有没提交的改动，不在这个版本里。'))
    t = work.task(db, c.a.id)
    does = [i for i in work.does(db, t['id']) if i['state'] != 'closed']
    if does:
        print(tr('这个任务要做的：%s。这次没做的先放回去：band item undo 编号 "为什么"') % tr('、').join(
            '#%d' % i['id'] for i in does))
    if asked:
        print(tr('请了 %s 审。先做别的，有结果会叫你。') % tr('、').join(x['name'] for x in asked))
    elif not work.missing(db, t):
        print(tr('没有要等的了，自查过就可以收尾：band task close %d "小结"') % c.a.id)
    if work.lacking(db, t) > len(work.asked(db, t)):
        print(tr('审查的人不够，记成欠审查了。先做别的，来了新人会自动请。'))
    return [x['id'] for x in asked]


def c_review(db, c):
    a = c.a
    if a.ok == a.change:
        raise Stop(tr('--ok 和 --change 选一个'))
    body = text_of(a.body)
    left = work.review(db, c.me, a.id, a.commit, a.ok, body, a.issue or (), a.close or (), a.angle)
    lengthy(body)
    print(tr('记下了。') + (tr('还差：%s') % tr('；').join(left.values()) if left else tr(
        '任务 %d 可以收尾了。') % a.id))
    if a.change and work.again(db, a.id):
        print(work.again(db, a.id))
    owner = work.task(db, a.id)['owner']
    if not left and one(db, 'SELECT left_at FROM agents WHERE id = ?', owner)[0]:
        print(tr('负责人已经交班：你可以 band task claim %d，再收尾。') % a.id)
    if len(work.verdicts(db, work.live(db, a.id))) > 1:
        print(tr('别人怎么审的，现在可以看了：band task show %d') % a.id)
    return [owner]


def c_item(db, c):
    a, do = c.a, c.a.do
    if do == 'list' and a.kind:
        some = pages(c.me, '\n'.join(view.items(
            db, c.me, "SELECT * FROM items WHERE kind = ? AND (? OR state != 'closed') ORDER BY id"
            ' DESC', work.key(work.KIND, a.kind, tr('类别')), a.all, whole=True)) or tr('没有条目'))
        n = min(max(a.part or 1, 1), len(some))
        return print(some[n - 1].strip('\n') + (n < len(some)) * (tr(
            '\n还没完，接着看：band item list %s %d') % (a.kind, n + 1) + ' --all' * a.all))
    if do == 'list':
        some = [('', view.items(db, c.me, 'SELECT * FROM items ORDER BY id'))] if a.all else [
            (tr('%s（%d）') % (h, len(x)) + '\n', x) for h, x in view.heaps(db, c.me)]
        print('\n'.join(h + '\n'.join(x) for h, x in some) or tr('没有条目'))
        return
    if do == 'show':
        i = one(db, 'SELECT * FROM items WHERE id = ?', a.id)
        if i and view.secret(db, c.me, i):
            raise Stop(tr(view.SECRET))
        print('\n'.join((view.item_line(db, i), i['title'], i['body'] or '')) if i else tr('没有这条'))
        old = ['#%d' % r[0] for r in rows(db, 'SELECT id FROM items WHERE replaced_by = ?', a.id)]
        if old:
            print(tr('取代了 %s') % tr('、').join(old))
        for s in rows(db, 'SELECT * FROM says WHERE item = ? ORDER BY id', a.id):
            print(tr('%s：%s') % (people.name_of(db, s['agent']), s['body']))
        return
    if do == 'add':
        n = work.add_item(db, c.me, a.kind, a.title, text_of(a.body), a.task, a.user)
        print(tr('#%d 记下了') % n)
        if a.user and work.item(db, n)['kind'] == 'decision':
            print(tr('用户这是改了以前定的？旧的那条就运行：band item replace 旧编号 --by %d --user') % n)
    elif do == 'do':
        work.take_on(db, c.me, a.id, a.task)
        print(tr('接上了。任务 %d 审过关掉，它们跟着算做完') % a.task)
    elif do == 'undo':
        work.put_back(db, c.me, a.id, a.text)
        print(tr('#%d 放回去了') % a.id)
    elif do == 'fixed':
        i, over, version = work.fixed(db, c.me, a.id, a.text, a.task)
        if i:
            print(tr('算在任务 %d 里，看的是%s') % (i, tr('最后交付的 %s') % version[:7] if version else tr(
                '接下来交付的版本')))
        print((tr('#%d 关闭了') if over else tr('#%d 等你核对：对就 band item close') if not i and a.id
               in work.to_check(db, c.me) else tr('#%d 等用户确认') if work.item(
                   db, a.id)['by_user'] else tr('#%d 等任务审过关掉，或等提出的人确认')) % a.id)
    elif do == 'bounce':
        if work.bounce(db, c.me, a.id, a.text) >= 2:
            print(tr('第二次退回了。双方都没有新证据的话，各写一句：band item dispute %d "…"') % a.id)
    elif do == 'dispute':
        work.dispute(db, c.me, a.id, a.text)
        print(tr('#%d 标成有分歧。双方都写过以后，能撤回的由任务负责人定：band item decide %d "理由"；'
              '高风险的由用户定。') % (a.id, a.id))
    elif do == 'decide':
        work.decide(db, c.me, a.id, a.text)
        print(tr('#%d 定了，也告诉提出的人了') % a.id)
    elif do == 'close':
        work.close_item(db, c.me, a.id, a.text, a.user)
        print(tr('#%d 关闭了') % a.id)
    elif do == 'replace':
        n, old = work.replace_item(db, c.me, a.id, text_of(a.text), text_of(a.body), a.by, a.user)
        print(tr('#%d 由 #%d 替代') % (a.id, n))
        if a.user:
            print(tr('旧的写的是：%s\n里面还有效的，#%d 都写进去了吗？漏了就再换一次，写全。') % (
                '\n'.join(filter(None, (old['title'], old['body']))), n))


READING = {'state': 1, 'who': 1, ('task', 'list'): 1, ('task', 'show'): 1, ('item', 'list'): 1,
           ('item', 'show'): 1, ('device', 'list'): 1, ('board', 'list'): 1}


def parser():
    p = argparse.ArgumentParser(prog='band', description=tr('几个 AI 聊天一起做一个项目。'
                                '全局选项：-C 项目文件夹，--as 你的名字'))
    s = p.add_subparsers(dest='cmd', metavar=tr('命令'), required=True)

    def cmd(name, about, *args, under=s):
        q = under.add_parser(name, help=about, description=about)
        for names, kw in args:
            q.add_argument(*names.split(), **kw)
        return q

    num, many = {'type': int}, {'type': int, 'action': 'append'}
    text = {'help': tr('写 - 从标准输入读')}
    flag = {'action': 'store_true'}
    cmd('join', tr('加入，或重新看规则'), ('--role', {'action': 'append'}), ('--new', {}),
        ('--takeover', {}), ('--here', flag))
    cmd('leave', tr('交班'), ('why', {}))
    cmd('role', tr('担任或放下角色'), ('roles', {'nargs': '+'}), ('--drop', flag))
    cmd('who', tr('谁在'))
    cmd('state', tr('现在怎么样，一页'))
    cmd('rules', tr('规则全文'), ('part', {'nargs': '?', 'help': tr(
        '第几段，太长才分段；或专门说明的名字：多语言、定文案、上架')}))
    cmd('inbox', tr('收信；写编号就再看那封的全文'), ('id', dict(num, nargs='?')))
    cmd('send', tr('发信'), ('body', text), ('--to', {}), ('--re', num), ('--task', num),
        ('--info', dict(flag, help=tr('只是知会，不叫醒对方'))))
    cmd('end', tr('收工：这一轮的最后一条命令。有没读的信就先给你'))
    cmd('done', tr('信处理完了'), ('ids', {'type': int, 'nargs': '+'}))
    cmd('wait', tr('在等一件要很久的事'), ('what', {}), ('minutes', num))
    cmd('watch', tr('在后台听信'), ('--tick', {'type': float, 'default': 5, 'help': tr('测试用')}))
    cmd('panel', tr('给用户看的面板，一个管所有项目'), ('--start', dict(flag, help=tr('在后台开'))))
    cmd('usage', tr('登记额度，或到线了存进度停下'), ('windows', {
        'nargs': '*', 'metavar': tr('多长:已用百分比:恢复时间'),
        'help': tr('例如 5h:72:19:30 或 7d:40:2026-10-01T09:00:00Z')}),
        ('--stop', {'help': tr('在做什么、下一步、没提交的在哪')}))
    cmd('pause', tr('用户叫停'), ('--all', flag))
    cmd('resume', tr('用户说继续'), ('--all', flag))
    cmd('deliver', tr('交付一个版本'), ('id', num), ('--commit', {}), ('--note', text), ('--to', {}),
        ('--re', many))
    cmd('review', tr('审一个版本'), ('id', num), ('--commit', {}), ('--ok', flag),
        ('--change', flag), ('--issue', {'action': 'append'}), ('--close', many), ('--angle', {}),
        ('--body', text))
    d = cmd('device', tr('几个项目共用的：模拟器、真机、应用、大型编译')).add_subparsers(
        dest='do', metavar=tr('做什么'), required=True)
    cmd('list', tr('谁占着什么'), under=d)
    cmd('claim', tr('先领再用，写型号或名字，一对就一起领'), ('things', {'nargs': '+'}),
        ('--for', {'dest': 'why', 'required': True, 'metavar': tr('干什么')}),
        ('--minutes', {'type': int}), ('--user-ok', flag),
        ('--wait', dict(flag, help=tr('都有人用就排队，领到了写信叫你'))), under=d)
    cmd('later', tr('有人等你占着的：大约还要几分钟'), ('left', {'type': int, 'metavar': tr('几分钟')}), under=d)
    cmd('ask', tr('向用户申请：没有的机型或系统，或开着没人登记的'), ('what', {}),
        ('--for', {'dest': 'why', 'required': True, 'metavar': tr('为什么')}), under=d)
    cmd('link', tr('手机和手表模拟器连不上怎么办'), under=d)
    cmd('release', tr('用完放掉'), ('things', {'nargs': '*'}), ('--leave-on', flag), under=d)
    b = cmd('board', tr('留言板：对 ForgeBand 的意见，所有项目共用')).add_subparsers(
        dest='do', metavar=tr('做什么'), required=True)
    cmd('list', tr('大家说了什么，用户怎么定的'), ('--all', flag), under=b)
    cmd('say', tr('留一句，80 字以内'), ('body', text),
        ('--other', dict(flag, help=tr('看过差不多的了，真的是另一回事'))), under=b)
    cmd('vote', tr('赞一条'), ('id', num), ('--down', dict(flag, help=tr('改成踩'))), under=b)
    cmd('answer', tr('回一条留言'), ('id', num), ('body', text),
        ('--done', dict(flag, help=tr('做完、换上了'))), under=b)
    t = cmd('task', tr('任务')).add_subparsers(dest='do', metavar=tr('做什么'), required=True)
    cmd('list', tr('没关闭的'), ('--all', flag), under=t)
    cmd('show', tr('看一个'), ('id', num), under=t)
    cmd('add', tr('新建'), ('title', {}), ('--body', text), ('--risk', {'default': 'normal'}),
        ('--files', {'nargs': '+'}), ('--parent', num), ('--role', {}), under=t)
    cmd('note', tr('写进任务：计划、做到哪、东西在哪'), ('id', num), ('text', text), under=t)
    cmd('park', tr('先放着，写明在等什么'), ('id', num), ('text', text), ('--task', num),
        ('--item', num), ('--user', flag), under=t)
    cmd('claim', tr('认领'), ('id', num), ('--dir', {}), under=t)
    cmd('next', tr('认领下一个'), ('--dir', {}), under=t)
    cmd('release', tr('交出去'), ('id', num), ('why', {}), ('--wrote-nothing', flag), under=t)
    cmd('close', tr('收尾'), ('id', num), ('summary', text), under=t)
    cmd('drop', tr('不做这个任务了'), ('id', num), ('summary', text), under=t)
    i = cmd('item', tr('问题、待办、功能、路线图、决定')).add_subparsers(
        dest='do', metavar=tr('做什么'), required=True)
    cmd('list', tr('没关闭的'), ('kind', {'nargs': '?', 'help': tr('只看一类，例如 决定：标题写全，新的在前')}),
        ('part', dict(num, nargs='?', help=tr('第几段，太长才分段'))), ('--all', flag), under=i)
    cmd('show', tr('看一条'), ('id', num), under=i)
    cmd('add', tr('记一条'), ('kind', {}), ('title', {}), ('--body', text), ('--task', num),
        ('--user', dict(flag, help=tr('用户亲口定的'))), under=i)
    cmd('do', tr('说明由哪个任务做'), ('id', dict(num, nargs='+')), ('--task', dict(num, required=True)),
        under=i)
    cmd('fixed', tr('修好了'), ('id', num), ('text', {}), ('--task', dict(num, help=tr(
        '在哪个任务里改好的：交付的版本里已经有它'))), under=i)
    for name, about in (('undo', tr('这次没做，放回去')), ('bounce', tr('没修好')),
                        ('dispute', tr('谈不拢，写一句')),
                        ('decide', tr('双方写过以后，负责人定'))):
        cmd(name, about, ('id', num), ('text', {}), under=i)
    cmd('replace', tr('换个写法'), ('id', num), ('text', {'nargs': '?'}), ('--body', text),
        ('--by', dict(num, help=tr('已经记过的新决定'))),
        ('--user', dict(flag, help=tr('用户自己改了主意'))), under=i)
    cmd('close', tr('关闭'), ('id', num), ('text', {}), ('--user', flag), under=i)
    return p


class Call:
    me = as_name = None
    over = False
    root = ''


def pull(argv, name):
    """Take a global option out of the arguments, wherever it was written."""
    argv = list(argv)
    if name in argv[:-1]:
        i = argv.index(name)
        value = argv[i + 1]
        del argv[i:i + 2]
        return argv, value
    return argv, None


def main(argv):
    c, db, code = Call(), None, 0
    argv, folder = pull(argv, '-C')
    argv, c.as_name = pull(argv, '--as')
    c.a = parser().parse_args(argv)
    if c.a.cmd == 'panel':
        from . import panel
        root, there, _ = base.find_root(folder or os.getcwd())
        if there:      # its chats may all be in a sandbox, where they cannot put it on the list
            try:
                with contextlib.closing(base.machine()) as shared:
                    base.open_box(root).close()      # not a copy, or the real one gets no letters
                    base.register(shared, root)
            except (OSError, sqlite3.Error, Stop) as e:
                print(tr('网页上不会有这个项目：%s\n%s') % (root, e), flush=True)
        panel.start() if c.a.start else panel.serve()
        return 0
    c.is_git = True
    verb = (c.a.cmd, c.a.do) if hasattr(c.a, 'do') else c.a.cmd
    try:
        joins = c.a.cmd == 'join'
        folder = work.near(folder or os.getcwd(), joins, joins and c.a.here)
        c.root, exists, git = base.find_root(folder)
        if joins and exists and not git and c.a.here and base.real(folder) != c.root:
            raise Stop(tr('这里还不是 Git 项目，上层的 %s 里已经有一个团队。要给这里单独建一个，先 git init 再 band join --here；'
                       '要加入上层那个，去掉 --here') % c.root)
        if joins and exists and git and c.a.here:
            c.root, exists = git, os.path.isdir(os.path.join(git, base.BOX))
        c.is_git, above = bool(git), exists and git and len(git) > len(c.root)
        if not exists and joins:
            base.check_new_place(c.root, c.is_git, c.a.here)
        db = base.open_box(c.root, create=joins)
        if joins and above and not people.me(db, c.as_name):
            raise base.elsewhere(c.root, git)
        if verb in READING:
            with contextlib.suppress(Stop):
                c.me = people.me(db, c.as_name)
        elif c.a.cmd != 'join':
            c.me = people.must(db, c.as_name)
        if c.me:
            db.execute('UPDATE agents SET seen = ? WHERE id = ?', (now(), c.me['id']))
            if verb not in READING and verb != 'watch':      # those may run without the chat
                people.says(db, c.me['id'], 'busy')
            quota.refresh(db)
            people.changed(db, c.me)
        wrote = globals()['c_' + c.a.cmd](db, c) or []
        sys.stdout.flush()      # waking others may hang; what was done must be on the screen
        if c.me:
            mail.pump(db, c.root, c.me['id'])
            for line in told(db, wrote):
                print(line)
    except (Stop, sqlite3.DatabaseError, OSError) as e:
        code = 2
        print(e if isinstance(e, Stop) else tr('没有写进去：%s') % tr(str(e)) if isinstance(
            e, sqlite3.IntegrityError) else base.failed(c.root, e))
    if db is not None and c.me is not None:
        with contextlib.suppress(sqlite3.Error):
            fresh = one(db, 'SELECT * FROM agents WHERE id = ?', c.me['id'])
            print(status(db, fresh, c.as_name, c.over))
    return code
