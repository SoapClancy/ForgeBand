"""What was noted down follows the task that does it: to do, in progress, done."""
import json
import re
import unittest

from test_panel import Panel


class Follows(Panel):
    def setUp(self):
        super().setUp()
        self.b = self.chat('acme-2').join('--role', '审查')

    def begin(self, title, *more):
        self.a.run('task', 'add', title, *more)
        n = self.one('SELECT max(id) FROM tasks')[0]
        self.a.run('task', 'claim', n)
        return n

    def note(self, title, kind='待办', who=None, *more):
        (who or self.a).run('item', 'add', kind, title, *more)
        return self.one('SELECT max(id) FROM items')[0]

    def link(self, task, *items, **how):
        return self.a.run('item', 'do', *items, '--task', task, **how)

    def deliver(self, n, ok=True):
        v = self.commit('v%d' % self.one('SELECT count(*) FROM candidates')[0])
        self.a.run('inbox')
        out = self.a.run('deliver', n, '--commit', v, '--to', self.b.name, '--note', '好了')
        if ok:
            self.b.run('review', n, '--commit', v, '--ok')
        return out

    def end(self, n):
        self.deliver(n)
        return self.a.run('task', 'close', n, '好了')

    def states(self, *ids):
        return [self.one('SELECT state FROM items WHERE id = ?', i)[0] for i in ids]

    def where(self):
        """{column: [(number, what stands below it)]} on the page."""
        return {k: [(i['id'], i['wait']) for i in v]
                for k, v in self.project_data()['kept'].items() if v}

    def test_from_to_do_to_done(self):
        self.open()
        one, two = self.note('擦窗'), self.note('换门')
        self.a.run('task', 'add', '打扫')
        self.link(1, one)
        self.assertEqual(self.where(), {'TODO': [(two, ''), (one, '')]})      # nobody began
        self.a.run('task', 'claim', 1)
        self.assertEqual(self.where(), {
            'TODO': [(two, '')], '进行中': [(one, '%s 在做' % self.a.name)]})
        self.deliver(1, ok=False)
        self.assertEqual(self.where()['进行中'], [(one, '等审查')])
        self.b.run('review', 1, '--commit', self.one('SELECT version FROM candidates')[0], '--ok')
        self.assertIn('这些也跟着关了：#%d' % one, self.a.run('task', 'close', 1, '好了'))
        self.assertEqual(self.where(), {'TODO': [(two, '')], 'Done': [(one, '')]})
        i = self.look(item=one)
        self.assertEqual([i['stand'], i['by']['title'], i['task']], ['做完了', '打扫', None])
        self.assertIn('审过了', i['says'][-1]['body'])

    def test_what_the_page_says_while_it_is_done(self):
        i = self.note('擦窗')
        self.link(self.begin('打扫'), i)
        self.open()
        got = self.look(item=i)
        self.assertEqual([got['stand'], got['mood'], got['by']['id']], ['%s 在做' % self.a.name, 'busy', 1])
        t = self.look(task=1)
        self.assertEqual(t['does'], [{'id': i, 'title': '擦窗', 'stand': '%s 在做' % self.a.name}])
        self.assertNotIn('来做', str(t['story']))      # said once is enough

    def test_who_else_has_to_confirm(self):
        user, theirs, todo = self.note('换门', '待办', None, '--user'), self.note(
            '小：灯不亮', '问题', self.b), self.note('擦窗', '待办', self.b)
        self.link(self.begin('打扫'), user, theirs, todo)
        out = self.end(1)
        self.assertEqual(self.states(user, theirs, todo), ['fixed', 'fixed', 'closed'])
        self.assertIn('还要等人确认：#%d、#%d' % (user, theirs), out)
        self.b.run('item', 'close', theirs, '亮了')

    def test_without_a_review_it_waits(self):
        i = self.note('擦窗')
        self.link(self.begin('打扫', '--risk', '低'), i)
        self.begin('别的')      # its review has nothing to do with that
        self.a.run('deliver', 1)
        self.a.run('task', 'close', 1, '好了')
        self.assertEqual(self.states(i), ['fixed'])
        self.later(60)
        self.end(2)
        self.assertEqual(self.states(i), ['fixed'])

    def test_nor_what_came_after_the_version(self):
        late, back = self.note('擦窗'), self.note('换门')
        self.link(self.begin('打扫'), back)
        self.deliver(1)
        self.later(60)
        self.link(1, late)      # nobody reviewed that
        self.a.run('item', 'fixed', back, '换了')
        self.a.run('item', 'bounce', back, '还是旧的')
        self.a.run('task', 'close', 1, '好了')
        self.assertEqual(self.states(late, back), ['fixed', 'fixed'])

    def test_what_was_not_done_goes_back(self):
        done, later = self.note('擦窗'), self.note('换门')
        past = self.note('扫地')
        self.link(self.begin('打扫'), done, later, past)
        self.a.run('item', 'close', past, '扫过了')
        out = self.deliver(1)
        self.assertIn('要做的：#%d、#%d。' % (done, later), out)
        self.assertIn('undo', out)
        self.a.run('item', 'undo', later, '没门')
        self.assertIn('现在没有任务在做', self.a.run('item', 'undo', later, '没门', code=2))
        self.a.run('task', 'close', 1, '好了')
        self.assertEqual(self.states(done, later), ['closed', 'open'])
        story = self.a.run('item', 'show', later)
        self.assertLess(story.index('任务 1 来做'), story.index('这次没做：没门'))
        self.assertNotIn('换门', self.a.run('task', 'show', 1))      # it has nothing to do with it now

    def test_no_reviewer_reads_the_other_first(self):
        c = self.chat('acme-3').join('--role', '审查')
        self.begin('门锁', '--risk', '高')
        v = self.commit('锁')
        self.a.run('deliver', 1, '--commit', v, '--to', self.b.name, '--to', c.name, '--note', '好了')
        self.b.run('review', 1, '--commit', v, '--change', '--angle', '安全', '--issue', '挡住：钥匙没换')
        self.link(self.begin('换钥匙'), 1)
        for args in (('task', 'show', 2), ('item', 'list'), ('task', 'show', 1)):
            out = c.run(*args)
            self.assertNotIn('钥匙没换', out, args)
        self.assertIn('要做的：#1 另一位审查写的', c.run('task', 'show', 2))
        self.assertIn('钥匙没换', self.a.run('task', 'show', 2))

    def test_done_has_the_issues_of_a_task(self):
        mine, other = self.note('小：灯不亮', '问题'), self.note('小：门响', '问题')
        self.a.run('item', 'close', other, '上了油')
        self.link(self.begin('打扫'), mine)
        self.end(1)
        self.open()
        self.assertEqual(self.where(), {'Done': [(mine, '')]})      # each review has issues of its own

    def test_what_a_task_does_waits_for_that_task(self):
        i = self.note('擦窗')
        self.begin('打扫')
        self.a.run('task', 'add', '大扫除')
        self.chat('acme-3').join('--role', '开发')
        self.link(2, i)
        self.a.run('item', 'fixed', i, '擦了')
        self.end(1)      # that one alone would do for what it noted and mended itself
        self.assertEqual(self.states(i), ['fixed'])

    def test_the_last_word_counts(self):
        i = self.note('擦窗')
        one, two = self.begin('打扫'), self.begin('大扫除')
        self.link(one, i)
        self.link(two, i)
        self.end(one)
        self.assertEqual(self.states(i), ['open'])
        self.end(two)
        self.assertEqual(self.states(i), ['closed'])

    def test_what_is_given_up_is_to_do_again(self):
        self.open()
        i = self.note('擦窗')
        self.link(self.begin('打扫'), i)
        self.a.run('task', 'release', 1, '不会')
        self.assertEqual(self.where(), {'TODO': [(i, '')]})
        self.a.run('task', 'claim', 1)
        self.assertEqual(list(self.where()), ['进行中'])
        self.a.run('task', 'drop', 1, '算了')
        self.assertEqual([self.where(), self.states(i)], [{'TODO': [(i, '')]}, ['open']])
        self.assertNotIn('由任务', self.a.run('item', 'list'))      # anyone may do it now

    def test_what_is_argued_about_stays(self):
        i = self.note('擦窗')
        self.link(self.begin('打扫'), i)
        self.b.run('item', 'dispute', i, '不该擦')
        self.end(1)
        self.assertEqual(self.states(i), ['open'])

    def test_only_what_is_to_do(self):
        rule, todo = self.note('用蓝色', '决定'), self.note('擦窗')
        self.begin('打扫')
        self.assertIn('另记一条待办', self.link(1, rule, code=2))
        self.a.run('item', 'fixed', todo, '擦了')
        self.assertIn('不是还没做的事', self.link(1, todo, code=2))
        self.a.run('task', 'drop', 1, '算了')
        self.assertIn('不做了', self.link(1, self.note('换门'), code=2))

    def test_it_is_said_when_a_task_begins(self):
        self.a.run('task', 'add', '打扫')
        self.assertNotIn('item do', self.a.run('task', 'claim', 1))      # nothing to link
        i = self.note('擦窗')
        self.a.run('task', 'add', '洗车')
        self.assertIn('band item do 编号 --task 2', self.a.run('task', 'claim', 2))
        self.link(2, i)
        out = self.b.run('task', 'show', 2)
        self.assertIn('要做的：#%d 待办｜擦窗｜由任务 2 做' % i, out)
        self.assertNotIn('任务 2 来做', out)
        self.assertNotIn('item do', self.a.run('task', 'claim', 2))
        self.assertIn('由任务 2 做', self.b.run('item', 'list'))      # nobody else starts on it

    def test_the_task_that_it_blocked_may_go_on(self):
        self.b.run('task', 'add', '洗车')
        c = self.chat('acme-3').join('--role', '开发')
        c.run('task', 'claim', 1)
        v = self.commit('洗')
        c.run('deliver', 1, '--commit', v, '--to', self.b.name, '--note', '好了')
        i = self.note('挡住：没水', '问题', None, '--task', 1)
        self.link(self.begin('修水管'), i)
        self.b.run('review', 1, '--commit', v, '--ok')
        c.run('inbox')
        self.end(2)
        self.assertEqual(self.states(i), ['closed'])
        self.assertIn('任务 1 通过了，请收尾', c.run('inbox'))

    def test_the_link_is_kept_as_long_as_it_waits(self):
        i = self.note('换门', '待办', None, '--user')
        self.link(self.begin('打扫'), i)
        self.end(1)
        self.later(90 * 86400)
        self.a.run('inbox')
        self.begin('别的', '--risk', '低')
        self.a.run('deliver', 2)
        self.a.run('task', 'close', 2, '好了')      # cleans up what is old
        self.open()
        self.assertEqual(self.look(item=i)['by']['title'], '打扫')


class Answers(Follows):
    def setUp(self):
        super().setUp()
        self.item = self.note('换门', '待办', None, '--user')
        self.link(self.begin('打扫'), self.item)
        self.end(1)
        self.a.run('inbox')
        self.open()
        self.key = re.search('"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)

    def say(self, do, body='', **to):
        return json.loads(self.ask('/do', 'POST', json.dumps({
            'do': do, 'to': dict({'project': self.project, 'item': self.item}, **to),
            'body': body}).encode(), X_Band=self.key)[2])

    def test_it_is_done(self):
        self.assertEqual(self.where(), {'等确认': [(self.item, '等你确认')]})
        self.assertEqual(self.look(item=self.item)['state'], 'fixed')
        self.assertEqual(self.say('done', '很好')['bad'], [])
        self.assertEqual(self.where(), {'Done': [(self.item, '')]})
        last = self.look(item=self.item)['says'][-1]
        self.assertEqual([last['who'], last['body']], ['用户', '看过了，做好了：很好'])
        self.assertIn('没有信', self.a.run('inbox'))      # that wakes nobody
        self.assertIn('已经关闭', self.say('done')['bad'][0])

    def test_it_is_not(self):
        self.assertIn('还没写内容', self.say('undone')['error'])
        self.assertEqual(self.say('undone', '门是歪的')['bad'], [])
        self.assertEqual(self.where(), {'TODO': [(self.item, '')]})
        letter = self.a.run('inbox')
        self.assertIn('「换门」没做好：门是歪的', letter)
        self.assertIn('用户在面板上等回话', letter)
        self.assertIn('不是在等你确认', self.say('undone', '还是歪的')['bad'][0])      # an old page
        self.assertIsNone(self.look(item=self.item)['by'])      # nobody does it until one says so
        self.link(self.begin('再换'), self.item)      # and once more
        self.end(2)
        self.assertEqual(self.states(self.item), ['fixed'])

    def test_who_did_it_is_gone(self):
        self.a.run('leave', '到这里')
        self.assertEqual(self.say('undone', '门是歪的')['bad'], [])
        self.assertIn('没人收到', self.look(item=self.item)['says'][-1]['body'])
        self.assertIsNone(self.one("SELECT 1 FROM messages WHERE kind = 'user'"))
        self.assertEqual(self.states(self.item), ['open'])

    def test_who_took_over_hears_it(self):
        self.a.run('leave', '到这里')
        c = self.chat('acme-3')
        c.run('join', '--role', '开发', '--takeover', self.a.name)
        self.assertEqual(self.say('undone', '门是歪的')['bad'], [])
        self.assertIn('门是歪的', c.run('inbox'))

    def test_the_users_own_come_first(self):
        i = self.note('擦窗')
        self.a.run('item', 'fixed', i, '擦了')
        self.assertEqual([n for n, _ in self.where()['等确认']], [self.item, i])

    def test_only_one_item_of_one_project(self):
        for bad in ({'item': 'x'}, {'item': None}, {'agents': [1]}, {'project': None},
                    {'item': True}, {'item': 0}, {'item': 1.0}):
            self.assertIn('看不懂', self.say('done', **bad)['error'], bad)
        self.assertIn('没有条目', self.say('done', item=77)['bad'][0])
        self.assertEqual(self.states(self.item), ['fixed'])


for name in dir(Follows):      # only once
    if name.startswith('test_'):
        setattr(Answers, name, None)

if __name__ == '__main__':
    unittest.main()
