"""The dashboard says what is known about a chat, and says so where nobody can tell."""
import os
import shutil
import unittest
from unittest import mock

import test_page
import test_panel


class Said(test_panel.Panel):
    def setUp(self):
        super().setUp()
        self.x = self.chat('acme-1').join()
        self.x.run('inbox')

    def turn(self, word):
        """As the chat itself writes it down."""
        from forgeband import base, people
        db = self.db()
        with mock.patch.object(people, 'now', lambda: self.t), base.tx(db):
            people.says(db, 2, word)
        db.close()

    def x_now(self):
        return self.project_data()['agents'][1]

    def words(self):
        return self.x_now()['words']

    def put(self, sql, *args):
        db = self.db()
        db.execute(sql, args)
        db.close()


class TaskMood(Said):
    def test_owner(self):
        from forgeband import panel, work
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        db = self.db()
        self.addCleanup(db.close)
        for state, want in ((True, ('busy', '在做')), (False, ('off', '做到一半')),
                            (None, ('off', '做到一半'))):
            with mock.patch('forgeband.people.turn', return_value=(state, self.t)):
                self.assertEqual(panel.stand(db, work.task(db, 1))[:2], want)


class Moods(Said):
    def setUp(self):
        super().setUp()
        self.open()

    def test_it_works_until_it_says_that_it_is_done(self):
        self.turn('busy')
        self.later(500)      # nothing moved for minutes: it still works
        self.assertEqual([self.x_now()[k] for k in ('mood', 'words')], ['busy', '在干活'])
        self.turn('free')      # and a moment later it does not
        self.assertEqual(self.x_now()['mood'], 'idle')

    def test_nobody_can_tell(self):
        self.turn('busy')
        self.later(1500)
        self.assertEqual([self.x_now()[k] for k in ('mood', 'words')], [
            'lost', '说不准，25 分钟没动静'])

    def test_only_who_was_woken_once_can_be_woken(self):
        self.turn('free')
        self.put('UPDATE agents SET wake_ok = NULL WHERE id = 2')
        self.assertEqual(self.words(), '空闲，还没试过叫醒')      # the dashboard listens for it
        self.put('UPDATE agents SET wake_ok = 1 WHERE id = 2')
        self.assertEqual(self.words(), '空闲，叫得醒')

    def test_free_with_something_left_to_do(self):
        self.x.run('task', 'add', '画图')
        self.x.run('task', 'claim', 1)
        self.turn('free')
        self.assertEqual(self.words(), '歇着，任务做到一半')

    def test_free_with_a_letter_it_read(self):
        self.a.run('send', '--to', self.x.name, '画图')
        self.x.run('inbox')
        self.turn('free')
        self.assertEqual(self.words(), '歇着，还有消息没处理完')

    def test_told_to_stop(self):
        self.turn('busy')
        self.a.run('pause', '--all')
        self.assertEqual(self.words(), '还没停，要等它做完这一步')
        self.later(400)      # quiet is not stopped
        self.assertEqual(self.words(), '还没停，要等它做完这一步')
        self.later(1500)
        self.assertEqual(self.words(), '不确定停没停')
        self.turn('free')
        self.assertEqual(self.words(), '已停下')

    def test_waiting_goes_before_working(self):
        self.x.run('wait', '跑测试', 60)
        self.turn('busy')
        self.assertEqual(self.words(), '在等：跑测试')


class Main(Said):
    """What is finished, and whether it is in the main branch."""

    def finish(self, version):
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', version)
        self.a.run('task', 'close', 1, '好了')
        self.open()

    def both(self):
        return self.project_data()['steps'][0]['main'], self.look(task=1)['main']

    def test_not_yet_and_then_it_is(self):
        self.git('checkout', '-qb', 'feature')
        self.finish(self.commit('two'))
        self.assertEqual(self.both(), ('这个版本还没进 main',) * 2)
        self.git('branch', '-f', 'main', 'feature')
        self.later(61)
        self.assertEqual(self.both(), ('这个版本已进 main',) * 2)

    def test_merged_elsewhere_and_only_fetched(self):
        self.git('checkout', '-qb', 'feature')
        sha = self.commit('two')
        self.git('update-ref', 'refs/remotes/origin/main', sha)
        self.finish(sha)
        self.assertEqual(self.both(), ('这个版本已进 main',) * 2)

    def test_nothing_where_git_cannot_tell(self):
        self.finish('HEAD')
        shutil.rmtree(os.path.join(self.project, '.git'))
        self.assertEqual(self.both(), ('', ''))
        self.git('init', '-q', '-b', 'main')      # another history: that version is not in it
        self.git('commit', '-q', '--allow-empty', '-m', 'new')
        self.later(61)
        self.assertEqual(self.both(), ('', ''))

    def test_nothing_without_a_main_branch(self):
        self.finish('HEAD')
        self.git('branch', '-m', 'main', 'trunk')
        self.assertEqual(self.both(), ('', ''))

    def test_nothing_about_what_is_not_finished(self):
        self.a.run('task', 'add', '画图')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', 'HEAD')
        self.open()
        self.assertEqual(self.both(), ('', ''))

    def test_git_is_asked_once_a_minute_and_may_fail(self):
        from forgeband import base, panel, work
        self.finish('HEAD')
        db, slow = self.db(), mock.Mock(side_effect=base.Stop('git 没跑成'))
        self.addCleanup(db.close)
        self.addCleanup(panel.landed.cache_clear)
        panel.landed.cache_clear()
        with mock.patch.object(work, 'git', slow), mock.patch.object(panel, 'now', lambda: self.t):
            self.assertEqual([panel.merged(db, self.project, 1) for _ in range(9)], [''] * 9)
        self.assertEqual(slow.call_count, 1)


class Page(test_page.Script):
    def test_what_it_shows(self):
        self.js("""
const read1 = e => typeof e === "string" ? e : e.textContent;
const w = (more, n) => Object.assign({ account: "claude", minutes: 300, used: 34, resets: NOW + 900, at: NOW, old: "（13:48 的数）" }, more);
const show = (more, steps) => { refresh(data([proj("p", [agent(1, "claude-a", more)], { steps: steps || [] })])); };
show({ quota: [w()] });
same(["34%", "（13:48 的数）"].map(x => read1(id("accounts")).includes(x)), [true, true]);
show({ quota: [w({ old: "" })] });
same(read1(id("accounts")).includes("34%"), true); same(read1(id("accounts")).includes("的数"), false);
show({ quota: [w({ resets: null })] });
same(["34%", "（13:48 的数）", "恢复时间未知"].map(x => read1(id("accounts")).includes(x)), [true, true, true]);
show({}, [{ at: NOW, who: "claude-a", id: 1, title: "画图", what: "做完了", main: "这个版本还没进 main" }]);
same(read1(id("project")).includes("claude-a，这个版本还没进 main"), true);
for (const [reach, proven, words] of [[true, true, "写给它会叫醒它"], [true, false, "还没试过"], [false, false, "没在收信"]]) {
  if (!id("side").hidden) T.hide(); show({ reach, proven }); open("/p", 1);
  same(read1(id("talk")).includes(words), true);
}
""")


if __name__ == '__main__':
    unittest.main()
