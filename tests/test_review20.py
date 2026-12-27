"""From the reviews of 4a1f871 and 049474b, as the reviewers wrote them: whose unfinished files are spared when a
task is closed, and whose are not in the way any more."""
import os
import unittest

import test_page
import test_review_clean
from util import Case


class Folder(test_review_clean.Folder):
    def helping(self):
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('send', '--to', self.b.name, '--task', 1, '帮忙画图标')
        self.b.run('inbox')
        return self.put('icons', 'a.svg')

    def reviewing(self):
        self.delivered()
        return self.put('b', 'attack.py')

    def close(self, chat=None):
        return (chat or self.a).run('task', 'close', 1, '好了')


class Kept(Folder):
    def test_a_helper_left_and_is_taken_over_later(self):
        mine = self.helping()
        self.b.run('leave', '图标画了一半，没提交的在 .forgeband/tmp/1/icons，下一步画完')
        self.a.run('deliver', 1)
        out = self.close()
        c = self.chat('claude-3')
        said = c.run('join', '--takeover', self.b.name)
        self.assertIn('它说：交班：图标画了一半，没提交的在 .forgeband/tmp/1/icons', said)
        self.assertIn('帮忙画图标', c.run('inbox'))      # the work is its own now
        self.assertTrue(os.path.exists(mine), 'deleted; what the owner was told:\n' + out)

    def test_control_it_only_went_quiet(self):
        mine = self.helping()
        self.later(3 * 3600)
        self.a.run('deliver', 1)
        out = self.close()
        self.assertTrue(os.path.exists(mine), out)
        self.assertIn('别动', out)

    def taken_over(self):
        """The letters of the old chat are gone then, and the new one has not looked yet."""
        c = self.chat('claude-3').join('--takeover', self.b.name)
        self.a.run('deliver', 1)
        return c, self.close()

    def test_taken_over_after_it_left(self):
        mine = self.helping()
        self.b.run('leave', '画了一半')
        c, out = self.taken_over()
        self.assertTrue(os.path.exists(mine), out)
        self.assertIn('别动', out)
        self.assertIn('帮忙画图标', c.run('inbox'))

    def test_taken_over_because_it_was_silent(self):
        mine = self.helping()
        self.later(3 * 3600)
        out = self.taken_over()[1]
        self.assertTrue(os.path.exists(mine), out)

    def test_twice(self):
        f=self.helping()
        self.b.run('leave','图标画了一半')
        c=self.chat('claude-3').join('--takeover',self.b.name)
        c.run('leave','还没来得及接着画')
        d=self.chat('claude-4').join('--takeover',c.name)
        self.a.run('deliver',1)
        out=self.close()
        self.assertIn('帮忙画图标',d.run('inbox'))
        self.assertTrue(os.path.exists(f),out)

    def test_taken_over_by_somebody_who_was_asked_the_same(self):
        """It did its own share before, or has not looked yet."""
        for i, did in ((1, True), (2, False)):
            with self.subTest(did=did):
                old, new = self.chat('claude-%d1' % i).join(), self.chat('claude-%d2' % i).join()
                self.a.run('task', 'add', '画图', '--risk', '低')
                self.a.run('task', 'claim', i)
                self.a.run('send', '--to', 'all', '--task', i, '帮忙画图标')
                ask = self.last(self.a)
                old.run('inbox')
                if did:
                    new.run('inbox')
                    new.run('done', ask)
                mine = os.path.join(self.folder('project/.forgeband/tmp/%d/icons' % i), 'a.svg')
                with open(mine, 'w') as f:
                    f.write('half done')
                old.run('leave', '画了一半')
                new.run('join', '--takeover', old.name)
                self.a.run('deliver', i)
                out = self.a.run('task', 'close', i, '好了')
                self.assertTrue(os.path.exists(mine), out)
                self.assertIn('帮忙画图标', new.run('inbox'))

    def test_a_review_taken_over_and_not_finished(self):
        d = self.chat('claude-4').join()
        mine = self.reviewing()
        self.later(700)
        self.chat('claude-3').join('--takeover', self.b.name)
        out = self.approved(d)
        self.assertTrue(os.path.exists(mine), out)

    def test_who_helps_and_reviews_as_well_goes_on_helping(self):
        """To approve settles what was said about the review, not the rest."""
        self.a.run('task', 'add', '写字')
        self.a.run('task', 'claim', 1)
        self.a.run('send', '--to', self.b.name, '--task', 1, '帮忙画图标')
        self.b.run('inbox')
        self.b_asks_back()
        mine = self.put('icons', 'a.svg')
        self.a.run('deliver', 1, '--commit', self.first, '--to', self.b.name)
        out = self.approved(self.b)
        self.assertTrue(os.path.exists(mine), out)

    def test_who_asked_the_owner_about_the_review(self):
        """Somebody else approved. To close the task is no answer."""
        c = self.chat('claude-3').join()
        mine = self.reviewing()
        self.b.run('send', '--re', self.last(self.a), '这里要不要管？我正在写测试')
        self.a.run('inbox')
        out = self.approved(c)
        self.assertTrue(os.path.exists(mine), out)


class Better(Case):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.mine = os.path.join(self.folder('project/.forgeband/tmp/1/icons'), 'a.svg')
        with open(self.mine, 'w') as f:
            f.write('half done')

    def last(self, chat):
        return self.one('SELECT max(id) FROM messages WHERE sender = (SELECT id FROM agents'
                        ' WHERE name = ?)', chat.name)[0]

    def helping(self, *risk):
        self.a.run('task', 'add', '画图', *risk)
        self.a.run('task', 'claim', 1)
        self.a.run('send', '--to', self.b.name, '--task', 1, '帮忙画图标')
        self.b.run('inbox')

    def closed(self):
        out = self.a.run('task', 'close', 1, '好了')
        self.assertTrue(os.path.exists(self.mine), 'deleted; what the owner was told:\n' + out)
        self.assertIn('别动', out)

    def test_1_the_owner_has_read_the_farewell(self):
        self.helping('--risk', '低')
        self.b.run('leave', '图标画了一半，没提交的在 .forgeband/tmp/1/icons，下一步画完')
        self.assertIn('没做完：图标画了一半', self.a.run('inbox'))
        self.a.run('deliver', 1)
        self.closed()

    def test_1_the_same_in_a_task_that_is_reviewed(self):
        c = self.chat('claude-3').join()
        self.helping()
        self.b.run('leave', '图标画了一半，没提交的在 .forgeband/tmp/1/icons，下一步画完')
        self.a.run('inbox')
        self.a.run('deliver', 1, '--commit', self.first, '--to', c.name)
        c.run('inbox')
        c.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('inbox')
        self.closed()

    def test_2_the_question_was_read_and_not_answered(self):
        self.helping('--risk', '低')
        self.b.run('send', '--re', self.last(self.a), '图标要多大？a.svg 画了一半')
        self.assertIn('图标要多大', self.a.run('inbox'))
        self.a.run('deliver', 1)
        self.closed()


class Gone(Folder):
    def test_the_only_reviewer_asked_something_and_then_approved(self):
        self.reviewing()
        self.b.run('send', '--re', self.last(self.a), '空文件要不要管？')
        self.a.run('inbox')
        self.a.run('send', '--re', self.last(self.b), '不用管')
        self.assertIn('审查和交付会自动算处理完', self.b.run('inbox'))      # so no `band done`
        self.b.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('inbox')
        out = self.close()
        self.assertFalse(os.path.exists(self.top), out)

    def test_the_owner_answered_the_demand_for_changes(self):
        self.reviewing()
        self.b.run('review', 1, '--commit', self.first, '--change', '--issue', '一般：名字不清楚')
        self.a.run('inbox')
        fix = self.one("SELECT max(id) FROM messages WHERE job = 'fix'")[0]
        self.a.run('send', '--re', fix, '改好了，名字换成了 size')
        two = self.commit('two')
        self.a.run('deliver', 1, '--commit', two)
        self.b.run('inbox')
        self.b.run('review', 1, '--commit', two, '--ok', '--close', 1)
        self.a.run('inbox')
        out = self.close()
        self.assertFalse(os.path.exists(self.top), out)

    def test_a_silent_reviewer_was_replaced_and_the_new_chat_finished(self):
        self.reviewing()
        self.later(700)
        c = self.chat('claude-3').join('--takeover', self.b.name)
        c.run('inbox')
        c.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('inbox')
        out = self.close()
        self.assertFalse(os.path.exists(self.top), out)

    def test_the_one_who_was_reviewing_took_the_task(self):
        c = self.chat('claude-3').join()
        self.reviewing()
        self.a.run('task', 'release', 1, '不会做')
        self.b.run('task', 'claim', 1)
        two = self.commit('two')
        self.b.run('deliver', 1, '--commit', two, '--to', c.name)
        c.run('inbox')
        c.run('review', 1, '--commit', two, '--ok')
        self.b.run('inbox')
        out = self.close(self.b)
        self.assertFalse(os.path.exists(self.top), out)

    def test_the_new_chat_finished_what_it_took_over(self):
        self.helping()
        self.b.run('leave', '画了一半')
        c = self.chat('claude-3').join('--takeover', self.b.name)
        c.run('inbox')
        c.run('done', self.one("SELECT max(id) FROM messages WHERE body = '帮忙画图标'")[0])
        self.a.run('inbox')
        self.a.run('done', self.last(self.b))
        self.a.run('deliver', 1)
        out = self.close()
        self.assertFalse(os.path.exists(self.top), out)


class Why(test_review_clean.Folder):
    def test_a_worktree_with_a_submodule_says_so(self):
        """Not that a sandbox could not write: then somebody deletes it outside without a look."""
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        lib, allow = self.folder('lib'), ('-c', 'protocol.file.allow=always', 'submodule', '--quiet')
        self.git('init', '-q', cwd=lib)
        self.git('commit', '-q', '--allow-empty', '-m', 'x', cwd=lib)
        self.git(*allow, 'add', lib, 'sub')
        self.git('commit', '-q', '-m', 'sub')
        code = os.path.join(self.top, 'code')
        self.git('worktree', 'add', '-q', '-b', 'one', code)
        self.git(*allow, 'update', '--init', cwd=code)
        out = self.a.run('task', 'drop', 1, '不做了')
        self.assertIn('子模块', out)
        self.assertNotIn('沙盒', out)


class Page(test_page.Script):
    def test_only_the_line_of_each_project_when_there_are_many(self):
        """What needs the user is said above. Five that unfold themselves leave room for one."""
        self.js("""
            const five = ["a", "b", "c", "d", "e"].map(n => proj(n, [A], { needs: ["点一下 claude-a"] }));
            refresh(data(five)); same(id("projects").kids.map(k => k.open), [false, false, false, false, false]);
            refresh(data(five.slice(0, 2))); same(id("projects").kids.map(k => k.open), [true, true]);""")


if __name__ == '__main__':
    unittest.main()
