"""What went wrong when others attacked the first version. Each test is one such story."""
import os
import shutil
import subprocess
import time
import unittest

from util import Case, Chat, ends, stop, until


class Rounds(Case):
    def task(self, who, *args):
        i = int(who.run('task', 'add', '活', *args).split('任务 ', 1)[1].split(' ', 1)[0])
        who.run('task', 'claim', i)
        return i

    def other(self, provider='gemini'):
        """A chat the tool does not recognize."""
        return Chat(self, {}).join('--new', provider)

    def tree(self, name):
        path = os.path.join(self.tmp, name)
        self.git('worktree', 'add', '-q', '-b', name, path)
        return path

    def letters(self, who):
        who.run('inbox')
        return self.one("SELECT count(*) FROM letters l JOIN agents a ON a.id = l.recipient WHERE"
                        " a.name = ? AND l.state = 'read'", who.name)[0]


class Loops(Rounds):
    """Nothing the tool prints may send a chat round in circles."""

    def test_a_second_listener_asks_for_nothing(self):
        a = self.chat('claude-1').join()
        a.run('inbox')
        a.watch()
        out = a.run('watch', '--tick', '0.05')
        self.assertIn('什么都不用做', out)
        self.assertNotIn('band watch', out)

    def test_leaving_ends_it_for_good_until_the_chat_joins_again(self):
        a, b = self.chat('claude-1').join(), self.other()
        for chat in (a, b):
            chat.run('inbox')
            p = chat.watch()
            chat.run('leave', '走了')
            out = ends(p)
            self.assertIn('已经交班', out)
            self.assertNotIn('band watch', out)
            self.assertIn('先运行 band join', chat.run('inbox', code=2))
            self.assertNotIn('band watch', chat.run('state'))
            chat.run('join')
            self.assertIn(chat.name, chat.run('who'))
            chat.run('inbox')

    def test_news_still_asks_to_listen_again(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        a.run('inbox')
        p = a.watch()
        b.run('send', '--to', a.name, '来')
        self.assertIn('band -C %s watch，然后干活' % self.project, ends(p))

    def test_the_listener_of_an_app_that_quit_makes_room(self):
        app = subprocess.Popen(['sleep', '60'])
        self.addCleanup(stop, app)
        a = self.chat('claude-1', CLAUDE_PID=str(app.pid)).join()
        a.run('inbox')
        old = a.watch()
        stop(app)
        a.env['CLAUDE_PID'] = str(os.getpid())
        new = a.start('watch', '--tick', '0.05')
        ends(old)
        until(lambda: self.one('SELECT count(*) FROM listeners WHERE pid = ?', new.pid)[0])
        self.assertIsNone(new.poll())


class Leaving(Rounds):
    """Work and words of a chat that is gone reach the next one."""

    WORDS = '做到一半。' * 20 + '没提交的在 stash 里'

    def test_the_last_words_are_read_in_full(self):
        a = self.chat('claude-1').join()
        self.task(a)
        a.run('leave', self.WORDS)
        b = self.chat('claude-2')
        self.assertIn(self.WORDS, b.run('join', '--takeover', a.name))
        b.join()
        self.assertIn(self.WORDS, b.run('task', 'show', 1))
        b.run('task', 'release', 1, '换人：' + self.WORDS)
        c = self.chat('claude-3').join()
        self.assertIn('换人：' + self.WORDS, c.run('task', 'claim', 1))

    def test_words_without_a_task_too(self):
        a = self.chat('claude-1').join()
        a.run('leave', self.WORDS)
        self.assertIn(self.WORDS, self.chat('claude-2').run('join', '--takeover', a.name))

    def test_handing_over_works_at_once(self):
        del self.env['BAND_CLOCK']      # real files, changed this very second
        a, b, c = (self.chat('claude-%d' % n).join() for n in range(3))
        for n, chat in ((1, a), (2, b)):
            tree = self.folder('tree-%d' % n)
            chat.run('task', 'add', '活')
            chat.run('task', 'claim', n, '--dir', tree)
            chat.run('wait', '编译', 300)
            with open(os.path.join(tree, 'new.txt'), 'w') as f:
                f.write('x')
            chat.run('leave', '走了')
        self.assertIn('已交班，可以接', c.run('task', 'list'))
        self.assertIn('tree-1', c.run('task', 'next'))
        self.chat('claude-9').run('join', '--takeover', b.name)

    def test_where_a_dead_chat_left_its_work(self):
        x, y = self.chat('acme-1').join(), self.chat('claude-1').join()
        tree = self.tree('x-tree')
        self.task(x)
        x.run('task', 'claim', 1, '--dir', tree)
        self.later(4000)
        self.assertIn(tree, y.run('task', 'claim', 1))
        self.assertIn('接手了任务 1', x.run('inbox'))

    def test_work_of_others_in_the_shared_folder_proves_nothing(self):
        x, y = self.chat('acme-1').join(), self.chat('claude-1').join()
        self.task(x)
        self.later(4000)
        os.utime(os.path.join(self.project, 'code.txt'), (self.t, self.t))
        y.run('task', 'claim', 1)

    def test_a_refused_takeover_creates_nobody(self):
        a = self.chat('acme-1').join()
        for _ in range(2):
            Chat(self, {}).run('join', '--new', 'gemini', '--takeover', a.name, code=2)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 1)

    def test_something_small_meanwhile_does_not_end_the_wait(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.task(a)
        a.run('wait', '大测试', 180)
        a.run('task', 'add', '小事', '--risk', '低')
        a.run('task', 'claim', 2)
        a.run('deliver', 2)
        a.run('task', 'close', 2, '好了')
        self.later(4000)
        self.assertIn('在等', b.run('task', 'claim', 1, code=2))

    def test_what_has_no_commit_can_be_reviewed(self):
        """Low risk needs no review, but who is asked for one must be able to give it."""
        a, b = self.chat('claude-1').join(), self.chat('chatgpt-1').join()
        for i in 1, 2:
            a.run('task', 'add', '查一查 %d' % i, '--risk', '低')
            a.run('task', 'claim', i)
            a.run('deliver', i, '--to', b.name, '--note', '结论在这里')
        self.assertIn('没有提交号', b.run('task', 'show', 1))
        self.assertIn('不用写 --commit', b.run('review', 1, '--commit', self.first, '--ok', code=2))
        self.assertIn('可以收尾', b.run('review', 1, '--ok'))
        self.assertIn('记下了', b.run('review', 2, '--commit', 'None', '--change', '--issue', '挡住：漏了一处'))
        self.task(a)
        a.run('deliver', 3, '--commit', self.first)
        self.assertIn('要写 --commit', b.run('review', 3, '--ok', code=2))

    def test_what_holds_now_comes_first_and_who_checked_it(self):
        """An old request was taken for the state of things, and who was only there for a reviewer."""
        a, b, c = (self.chat(n).join() for n in ('claude-1', 'chatgpt-1', 'acme-1'))
        a.run('task', 'add', '活', '--body', '测试还没完成')
        a.run('task', 'claim', 1)
        self.assertNotIn('谁验证过', a.run('task', 'show', 1))
        a.run('deliver', 1, '--commit', self.first, '--note', '测完了')
        self.assertIn('谁验证过：除了做的人，还没有', a.run('task', 'show', 1))
        b.run('review', 1, '--commit', self.first, '--ok')
        a.run('task', 'close', 1, '都好了')
        out = c.run('task', 'show', 1)
        self.assertIn('谁验证过：%s 通过。没列出来的' % b.name, out)
        self.assertNotIn(c.name + ' 通过', out)
        at = [out.index(x) for x in ('结论：都好了', '谁验证过', '测完了', '当初的要求')]
        self.assertEqual(at, sorted(at))
        self.assertIn('写的）：测试还没完成', out)

    def test_a_long_job_is_left_alone(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.task(a)
        a.run('wait', '跑测试', 130)
        self.assertIn('登记着在等「跑测试」', a.run('inbox'))
        self.later(7000)
        self.assertIn('在等', b.run('task', 'claim', 1, code=2))
        self.assertIn('在等', self.chat('claude-3').run('join', '--takeover', a.name, code=2))
        self.later(1000)
        b.run('task', 'claim', 1)

    def test_whoever_waits_for_an_answer_hears_that_none_will_come(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.task(a)
        a.run('deliver', 1, '--commit', 'HEAD')
        a.run('send', '--to', b.name, '查一下')
        b.run('inbox')
        b.run('leave', '额度没了')
        got = a.run('inbox')
        self.assertIn('没做完：额度没了', got)
        self.assertIn('没人在审', a.run('task', 'list'))
        c = self.chat('claude-3').join()
        self.assertIn('在等 ' + c.name, a.run('task', 'list'))


class Authors(Rounds):
    """Nobody approves what it wrote, and the version that is reviewed is the right one."""

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (self.chat(n).join() for n in ('claude-1', 'chatgpt-1', 'acme-1'))

    def test_a_successor_is_an_author(self):
        self.task(self.a)
        self.a.run('leave', '走了')
        d = self.chat('claude-2')
        d.run('join', '--takeover', self.a.name)
        d.join().run('task', 'release', 1, '写了一半')
        self.b.run('task', 'claim', 1)
        self.b.run('deliver', 1, '--commit', 'HEAD')
        self.assertIn('不能审', d.run('review', 1, '--commit', self.first, '--ok', code=2))
        self.assertIn('不能审', self.b.run('deliver', 1, '--commit', 'HEAD', '--to', d.name,
                                         code=2))

    def test_saying_that_nothing_was_written(self):
        self.task(self.a)
        self.a.run('task', 'release', 1, '写了一半')
        self.later(60)
        self.a.run('task', 'claim', 1)
        self.a.run('task', 'release', 1, '拿错了', '--wrote-nothing')
        self.b.run('task', 'claim', 1)
        self.b.run('task', 'release', 1, '先放下')
        self.c.run('task', 'claim', 1)
        self.b.run('task', 'release', 1, '其实一行没写', '--wrote-nothing')
        self.c.run('deliver', 1, '--commit', 'HEAD')
        self.assertIn('不能审', self.a.run('review', 1, '--commit', self.first, '--ok', code=2))
        self.b.run('review', 1, '--commit', self.first, '--ok')

    def test_head_must_not_mean_two_things(self):
        self.task(self.a)
        tree = self.tree('work')
        with open(os.path.join(tree, 'new.txt'), 'w') as f:
            f.write('x')
        self.git('add', '.', cwd=tree)
        self.git('commit', '-qm', 'mine', cwd=tree)
        mine = self.git('rev-parse', 'HEAD', cwd=tree)
        out = self.a.run('deliver', 1, '--commit', 'HEAD', cwd=tree, code=2)
        self.assertIn(mine, out)
        self.assertIn(self.first, out)
        self.a.run('task', 'claim', 1, cwd=tree)
        self.assertIn(mine, self.a.run('deliver', 1, '--commit', 'HEAD', cwd=tree))
        self.assertNotIn('没提交', self.a.run('deliver', 1, '--commit', mine))

    def test_parts_do_not_excuse_the_whole(self):
        whole = self.task(self.a, '--risk', '高')
        self.assertIn('高风险', self.a.run('task', 'add', '一半', '--parent', whole))
        self.a.run('task', 'claim', 2)
        self.a.run('task', 'drop', 2, '不要了')
        self.assertIn('还没交付', self.a.run('task', 'close', whole, '完', code=2))
        self.a.run('task', 'add', '另一半', '--parent', whole)
        self.b.run('task', 'claim', 3)
        self.b.run('deliver', 3, '--commit', 'HEAD')
        self.a.run('review', 3, '--commit', self.first, '--ok', '--angle', '并发')
        self.c.run('review', 3, '--commit', self.first, '--ok', '--angle', '数据')
        self.c.run('item', 'add', '问题', '挡住：整体不对', '--task', whole)
        self.b.run('task', 'close', 3, '好了')
        self.assertIn('子任务都关了', self.a.run('inbox'))
        self.assertIn('#1', self.a.run('task', 'close', whole, '完', code=2))
        self.c.run('item', 'close', 1, '看错了')
        self.a.run('task', 'close', whole, '完')

    def test_someone_without_a_share_reviews_the_whole(self):
        whole = self.task(self.a)
        self.a.run('task', 'add', '一半', '--parent', whole)
        self.b.run('task', 'claim', 2)
        self.b.run('deliver', 2, '--commit', 'HEAD')
        d = self.chat('claude-2').join()
        self.later(10)
        self.c.run('leave', '走了')
        self.assertIn(d.name, self.a.run('deliver', whole, '--commit', 'HEAD'))
        self.assertIn('还有没关闭的子任务', self.a.run('task', 'close', whole, '完', code=2))

    def test_the_whole_is_offered_once_its_parts_are_done(self):
        self.a.run('task', 'add', '整体', '--risk', '低')
        self.a.run('task', 'add', '一半', '--parent', 1, '--risk', '低')
        self.assertIn('一半', self.b.run('task', 'next'))
        self.assertIn('没有能接的', self.c.run('task', 'next'))
        self.b.run('deliver', 2)
        self.b.run('task', 'close', 2, '好了')
        self.assertIn('整体', self.c.run('task', 'next'))


class Obstacles(Rounds):
    """An issue that blocks a task always has someone who can clear it, and who hears of it."""

    def setUp(self):
        super().setUp()
        self.a, self.x = self.chat('claude-1').join(), self.chat('acme-1').join()
        self.b = self.chat('claude-2').join()
        for chat in (self.a, self.x, self.b):
            chat.run('inbox')

    def blocked(self, *args):
        i = self.task(self.a, *args)
        self.a.run('deliver', i, '--commit', self.first)
        self.x.run('review', i, '--commit', self.first, '--change', '--issue', '挡住：会崩',
                   '--angle', '并发')
        self.a.run('inbox')
        return i

    def test_who_raised_it_is_asked_again(self):
        self.blocked()
        self.later(5000)
        self.b.run('inbox')
        self.assertIn(self.x.name, self.a.run('deliver', 1, '--commit', self.commit('two')))

    def test_the_owner_hears_that_the_last_one_is_gone(self):
        self.blocked()
        second = self.commit('two')
        self.a.run('deliver', 1, '--commit', second)
        self.a.run('inbox')
        self.b.run('review', 1, '--commit', second, '--ok')
        self.assertEqual(self.letters(self.a), 0)
        self.x.run('item', 'close', 1, '好了')
        self.assertIn('请收尾', self.a.run('inbox'))

    def test_who_raised_it_is_gone(self):
        self.blocked()
        self.x.run('leave', '走了')
        second = self.commit('two')
        self.a.run('deliver', 1, '--commit', second)
        self.assertIn('由提出的人确认', self.a.run('item', 'close', 1, '好了', code=2))
        self.assertIn('band item close 1', self.b.run('review', 1, '--commit', second, '--ok'))
        self.b.run('item', 'close', 1, '重跑过，不崩')
        self.a.run('task', 'close', 1, '完')

    def test_the_author_in_the_place_of_the_reviewer(self):
        self.blocked()
        self.x.run('leave', '走了')
        self.a.run('join', '--takeover', self.x.name)
        self.a.run('deliver', 1, '--commit', self.commit('two'))
        self.assertIn('由提出的人确认', self.a.run('item', 'close', 1, '好了', code=2))
        self.a.run('item', 'replace', 1, '小：没事', code=2)
        self.b.run('item', 'close', 1, '好了')

    def test_a_successor_can_lift_the_old_objection(self):
        self.blocked()
        self.x.run('leave', '走了')
        y = self.chat('acme-2')
        y.run('join', '--takeover', self.x.name)
        y.join().run('review', 1, '--commit', self.first, '--ok', '--close', 1)
        self.a.run('task', 'close', 1, '完')

    def test_not_fixed_after_all(self):
        self.blocked()
        for text in ('two', 'three'):
            version = self.commit(text)
            self.a.run('deliver', 1, '--commit', version)
            self.x.run('review', 1, '--commit', version, '--change', '--body', '还是崩')
            self.assertIn('还是崩', self.a.run('inbox'))
        self.assertEqual(tuple(self.one('SELECT count(*), max(bounced), max(state) FROM items')),
                         (1, 2, 'open'))

    def test_a_new_version_does_not_swallow_an_unread_demand(self):
        self.task(self.a)
        self.a.run('deliver', 1, '--commit', self.first)
        self.x.run('review', 1, '--commit', self.first, '--change', '--issue', '挡住：会崩')
        second = self.commit('two')
        self.assertIn('你还没看', self.a.run('deliver', 1, '--commit', second, code=2))
        self.a.run('inbox')
        self.a.run('deliver', 1, '--commit', second)
        self.assertEqual(self.letters(self.a), 0)

    def test_the_owner_settles_a_dispute(self):
        self.blocked()
        self.a.run('item', 'dispute', 1, '不会崩')
        self.assertIn('不会崩', self.x.run('inbox'))
        self.assertIn('先各写一句', self.a.run('item', 'decide', 1, '保持', code=2))
        self.x.run('item', 'dispute', 1, '会崩')
        self.assertIn('由任务负责人定', self.b.run('item', 'decide', 1, '改', code=2))
        self.a.run('item', 'decide', 1, '保持原样')
        self.assertIn('还欠 1 份审查', self.a.run('task', 'close', 1, '完', code=2))
        self.assertIn('保持原样', self.x.run('inbox'))
        self.x.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('task', 'close', 1, '完')

    def test_the_user_settles_what_is_risky(self):
        self.blocked('--risk', '高')
        self.a.run('item', 'dispute', 1, '不会崩')
        self.x.run('item', 'dispute', 1, '会崩')
        self.assertIn('要由用户定', self.a.run('item', 'decide', 1, '保持', code=2))
        self.assertIn('定一下：#1 会崩', self.a.run('state'))

    def test_two_reviewers_do_not_copy(self):
        self.blocked('--risk', '高')
        for args in (('state',), ('item', 'list'), ('task', 'show', 1)):
            self.assertNotIn('会崩', self.b.run(*args))
        self.b.run('item', 'show', 1, code=2)
        self.assertIn('并发', self.b.run('task', 'show', 1))
        self.assertIn('换一个角度', self.b.run('review', 1, '--commit', self.first, '--ok',
                                          '--angle', '并发', code=2))
        out = self.b.run('review', 1, '--commit', self.first, '--ok', '--angle', '数据')
        self.assertIn('band task show 1', out)      # not all of it again: a chat pays for each line
        self.assertNotIn('会崩', out)
        self.assertIn('会崩', self.b.run('task', 'show', 1))

    def test_words_are_kept_as_written(self):
        title = '很长的标题' * 20
        self.a.run('task', 'add', title)
        self.x.run('item', 'add', '问题', '挡住：打开 http://localhost:3000/a 就崩', '--task', 1)
        shown = self.a.run('task', 'show', 1)
        self.assertIn(title, shown)
        self.assertIn('http://localhost:3000/a', shown)


class Bad(Rounds):
    """Bad moments: failed wake-ups, moved clocks, replaced and damaged files."""

    def test_old_failures_do_not_silence_a_new_letter(self):
        a, x = self.chat('claude-1').join(), self.chat('acme-1').join()
        x.run('inbox')
        a.run('send', '--to', x.name, '一')
        for _ in range(4):
            self.later(700)
            a.run('inbox')
        self.assertEqual(len(self.woken()), 3)
        self.later(700)
        a.run('send', '--to', x.name, '二')
        self.assertEqual(len(self.woken()), 4)

    def test_time_stopped_by_the_user_is_not_absence(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.task(a)
        b.run('pause', '--all')
        self.later(30000)
        b.run('resume', '--all')
        self.assertIn('先做别的', b.run('task', 'claim', 1, code=2))

    def test_a_clock_that_ran_ahead(self):
        a = self.chat('claude-1').join()
        a.run('inbox')
        a.watch()
        start = self.t
        awake = "SELECT CAST(value AS REAL) FROM meta WHERE key = 'awake'"
        self.later(80000)
        until(lambda: (self.one(awake) or [0])[0] > start + 70000)
        self.at(start + 5)
        until(lambda: self.one(awake)[0] < start + 100)

    def test_a_restored_database(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        a.run('inbox')
        p = a.watch()
        box = os.path.join(self.project, '.forgeband')
        db = self.db()
        db.execute('VACUUM INTO ?', (os.path.join(self.tmp, 'copy.db'),))
        db.close()
        for end in ('', '-wal', '-shm'):
            if os.path.exists(os.path.join(box, 'band.db' + end)):
                os.remove(os.path.join(box, 'band.db' + end))
        shutil.move(os.path.join(self.tmp, 'copy.db'), os.path.join(box, 'band.db'))
        b.run('send', '--to', a.name, '来')
        self.later(16)
        self.assertIn('有 1 封新信', ends(p))

    def test_a_damaged_list_of_projects(self):
        os.makedirs(os.path.join(self.tmp, 'local'))
        with open(os.path.join(self.tmp, 'local', 'machine.db'), 'w') as f:
            f.write('nonsense ' * 1000)
        self.chat('claude-1').join()

    def test_what_was_done_is_shown_before_others_are_woken(self):
        a, x = self.chat('claude-1').join(), self.chat('acme-1').join()
        x.run('inbox')
        with open(os.path.join(self.files, 'hang'), 'w'):
            pass
        began = time.monotonic()
        p = a.start('send', '--to', x.name, '来')
        self.assertIn('已存好', p.stdout.readline().decode())
        self.assertLess(time.monotonic() - began, 6)


class Folders(Rounds):
    def test_one_team_from_a_submodule_in_a_worktree(self):
        library = self.folder('library')
        self.git('init', '-q', '-b', 'main', cwd=library)
        self.git('commit', '-q', '--allow-empty', '-m', 'x', cwd=library)
        allow = ('-c', 'protocol.file.allow=always')
        self.git(*allow, 'submodule', '--quiet', 'add', library, 'sub')
        self.git('commit', '-qm', 'sub')
        tree = self.tree('t')
        self.git(*allow, 'submodule', '--quiet', 'update', '--init', cwd=tree)
        a = self.chat('claude-1').join()
        self.assertIn(a.name, self.chat('claude-2').run('join', cwd=os.path.join(tree, 'sub')))
        self.assertIn(self.project + '/.forgeband/tmp', a.run('rules'))

    def test_one_team_for_the_worktrees_of_a_bare_repository(self):
        bare = os.path.join(self.tmp, 'hub.git')
        self.git('clone', '-q', '--bare', self.project, bare)
        trees = [os.path.join(self.tmp, 'w%d' % n) for n in (1, 2)]
        for n, tree in enumerate(trees):
            self.git('worktree', 'add', '-q', '-b', 'b%d' % n, tree, cwd=bare)
        first = self.chat('claude-1').run('join', cwd=trees[0]).split('你是 ')[1].split('，')[0]
        self.assertIn(first, self.chat('claude-2').run('join', cwd=trees[1]))

    def test_a_folder_without_git_says_what_will_not_work(self):
        self.assertIn('git init', self.chat('claude-1').run(
            'join', '--here', cwd=self.folder('plain')))


if __name__ == '__main__':
    unittest.main()
