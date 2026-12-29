import unittest

from util import Case


class OwnFixes(Case):
    """What an AI raised and fixed itself is closed with the work it did it in. Nothing else is."""

    def setUp(self):
        super().setUp()
        self.a = self.chat('acme-1').join('--role', '开发')
        self.b = self.chat('acme-2').join('--role', '审查')

    def begin(self, title):
        self.a.run('task', 'add', title)
        n = self.one('SELECT max(id) FROM tasks')[0]
        self.a.run('task', 'claim', n)
        return n

    def end(self, n, ok=True):
        v = self.commit('v%d' % n)
        self.a.run('deliver', n, '--commit', v, '--note', '好了')
        self.b.run('review', n, '--commit', v, '--ok')
        return self.a.run('task', 'close', n, '好了')

    def note(self, who, kind, title, *more):
        who.run('item', 'add', kind, title, *more)
        return self.one('SELECT max(id) FROM items')[0]

    def states(self, *ids):
        return [self.one('SELECT state FROM items WHERE id = ?', i)[0] for i in ids]

    def test_it_goes_with_the_task(self):
        t = self.begin('做首页')
        own, todo = self.note(self.a, '问题', '一般：灯不亮', '--task', t), self.note(self.a, '待办', '擦窗')
        other = self.note(self.b, '问题', '一般：门卡住', '--task', t)
        user = self.note(self.a, '待办', '换门', '--user')
        still = self.note(self.a, '问题', '小：没修', '--task', t)
        for i in (own, todo, other, user):
            self.a.run('item', 'fixed', i, '修了')
        self.assertEqual(self.states(own, todo), ['fixed', 'fixed'])      # not reviewed yet
        out = self.end(t)
        self.assertIn('也跟着关了：#%d、#%d' % (own, todo), out)
        self.assertEqual(self.states(own, todo, other, user, still),
                         ['closed', 'closed', 'fixed', 'fixed', 'open'])
        self.assertIn('做完了，也审过了', self.a.run('item', 'show', own))
        self.b.run('item', 'close', other, '看过了')      # as before

    def test_it_says_in_which_task(self):
        """Nobody works that out from what it had in hand: one that was dropped left it open."""
        one, two = self.begin('甲'), self.begin('乙')
        i = self.note(self.a, '问题', '一般：灯不亮')
        self.assertIn('--task', self.a.run('item', 'fixed', i, '修了', code=2))
        self.assertEqual(self.states(i), ['open'])
        self.assertIn('接下来交付的', self.a.run('item', 'fixed', i, '修了', '--task', two))
        self.a.run('task', 'drop', one, '不做了')
        self.assertIn('跟着关了：#%d' % i, self.end(two))

    def test_said_only_after_the_task_was_closed(self):
        t = self.begin('甲')
        i, theirs = self.note(self.a, '待办', '擦窗'), self.note(self.b, '问题', '小：灯暗', '--task', t)
        self.end(t)
        self.b.run('inbox')
        self.assertIn('#%d 关闭了' % i, self.a.run('item', 'fixed', i, '修了', '--task', t))
        self.a.run('item', 'fixed', theirs, '亮了', '--task', t)
        self.assertEqual(self.states(i, theirs), ['closed', 'fixed'])
        out = self.b.run('inbox')      # nobody would have told it
        self.assertIn('你提的，说是修好了', out)
        self.assertIn('亮了', out)
        self.b.run('item', 'close', theirs, '看过了')

    def test_one_letter_for_all_that_a_closed_task_left(self):
        t = self.begin('甲')
        some = [self.note(self.b, '问题', '小：灯 %d 暗' % n, '--task', t) for n in range(3)]
        for i in some:
            self.a.run('item', 'fixed', i, '亮了')
        self.end(t)
        had = [r[0] for r in self.db().execute("SELECT body FROM messages WHERE body LIKE '你提的%'")]
        self.assertEqual([[('#%d ' % i) in x for i in some] for x in had], [[True] * 3])

    def test_only_who_worked_on_it_may_name_a_task(self):
        t = self.begin('甲')
        i = self.note(self.b, '待办', '擦窗')
        self.b.run('item', 'fixed', i, '修了', '--task', t, code=2)
        self.a.run('task', 'drop', t, '不做了')
        self.a.run('item', 'fixed', i, '修了', '--task', t, code=2)

    def test_end_names_what_waits_for_it(self):
        i = self.note(self.a, '待办', '擦窗')
        self.assertIn('等你核对', self.a.run('item', 'fixed', i, '修了'))
        self.a.run('end')
        self.assertIn('等你核对的 #%d' % i, self.a.run('end'))
        self.assertNotIn('等你核对', self.b.run('end') + self.b.run('end'))
        self.a.run('item', 'close', i, '看过了')
        self.assertNotIn('等你核对', self.a.run('end'))

    def test_what_another_goes_on_with_is_waited_for(self):
        one, two = self.begin('甲'), self.begin('乙')
        i = self.note(self.a, '问题', '一般：灯不亮')
        self.a.run('item', 'fixed', i, '修了', '--task', one)
        self.a.run('task', 'release', one, '做到一半')
        self.end(two)
        self.assertEqual(self.states(i), ['fixed'])

        self.b.run('task', 'claim', one)
        v = self.commit('甲')
        self.b.run('deliver', one, '--commit', v, '--note', '好了')
        self.chat('acme-3').join('--role', '审查').run('review', one, '--commit', v, '--ok')
        self.assertEqual(self.states(i), ['fixed'])
        self.b.run('task', 'close', one, '好了')      # whoever ends the last of them
        self.assertEqual(self.states(i), ['closed'])

    def low(self, n):
        """One that may be closed without a review, with a fix in it."""
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', n)
        i = self.note(self.a, '待办', '擦窗')
        self.a.run('item', 'fixed', i, '修了')
        return i

    def test_it_takes_an_approval(self):
        i, v = self.low(1), self.commit('一')
        self.a.run('deliver', 1, '--commit', v, '--to', self.b.name, '--note', '好了')
        self.b.run('review', 1, '--commit', v, '--change', '--issue', '一般：线是歪的')
        self.a.run('inbox')
        self.a.run('item', 'fixed', i + 1, '改了')
        self.b.run('item', 'close', i + 1, '直了')
        self.a.run('task', 'close', 1, '好了')
        self.assertEqual(self.states(i), ['fixed'])

    def test_and_one_of_two_is_not_enough(self):
        self.a.run('task', 'add', '改数据', '--risk', '高')
        self.a.run('task', 'claim', 1)
        t, i, v = self.begin('甲'), self.note(self.a, '待办', '擦窗'), self.commit('一')
        self.a.run('item', 'fixed', i, '修了', '--task', 1)
        self.a.run('deliver', 1, '--commit', v, '--to', self.b.name, '--note', '好了')
        self.b.run('review', 1, '--commit', v, '--ok', '--angle', '数据')      # one more is needed
        self.end(t)
        self.assertEqual(self.states(i), ['fixed'])

    def test_of_the_last_version(self):
        i, v = self.low(1), self.commit('一')
        self.a.run('deliver', 1, '--commit', v, '--to', self.b.name, '--note', '好了')
        self.b.run('review', 1, '--commit', v, '--ok')
        self.a.run('deliver', 1, '--commit', self.commit('二'), '--note', '又改了')
        self.a.run('task', 'close', 1, '好了')
        self.assertEqual(self.states(i), ['fixed'])

    def test_that_was_delivered_with_the_fix_in_it(self):
        t, v = self.begin('甲'), self.commit('一')
        i = self.note(self.a, '待办', '擦窗')
        self.a.run('deliver', t, '--commit', v, '--note', '好了')
        out = self.a.run('item', 'fixed', i, '修了', code=2)      # is it in there or not yet?
        self.assertIn('已经交付了 %s' % v[:7], out)
        self.assertIn(v[:7], self.a.run('item', 'fixed', i, '修了', '--task', t))
        self.b.run('review', t, '--commit', v, '--ok')
        self.a.run('task', 'close', t, '好了')
        self.assertEqual(self.states(i), ['closed'])

    def test_with_nothing_in_hand_it_waits(self):
        i = self.note(self.a, '问题', '一般：灯不亮')
        self.a.run('item', 'fixed', i, '修了')
        self.later(60)
        self.end(self.begin('甲'))
        self.assertEqual(self.states(i), ['fixed'])

    def test_what_somebody_else_has_a_part_in_waits_for_who_raised_it(self):
        its = self.begin('甲')
        mine, theirs, odd = [self.note(x, '待办', '擦窗') for x in (self.a, self.b, self.a)]
        self.b.run('item', 'fixed', mine, '修了')
        self.b.run('item', 'fixed', theirs, '修了')
        self.a.run('item', 'fixed', odd, '修了')
        self.b.run('item', 'dispute', odd, '没修好')
        self.a.run('item', 'dispute', odd, '修好了')
        self.end(its)
        self.assertEqual(self.states(mine, theirs, odd), ['fixed'] * 3)

    def test_the_review_of_another_goes_on_as_before(self):
        self.b.run('task', 'add', '乙')
        self.b.run('task', 'claim', 1)
        self.b.run('deliver', 1, '--commit', self.commit('乙'), '--note', '好了')
        i = self.note(self.a, '问题', '挡住：灯不亮', '--task', 1)
        t = self.begin('甲')
        self.a.run('item', 'fixed', i, '我自己修了')
        self.end(t)
        self.assertEqual(self.states(i), ['fixed'])

    def test_who_takes_over_goes_on_with_it(self):
        t = self.begin('甲')
        i = self.note(self.a, '待办', '擦窗')
        self.a.run('item', 'fixed', i, '修了')
        self.later(60)
        self.a.run('leave', '到这里')
        old, self.a = self.a, self.chat('acme-3')
        self.a.run('join', '--role', '开发', '--takeover', old.name)
        self.assertIn('跟着关了：#%d' % i, self.end(t))

    def test_who_takes_over_does_not_confirm_for_the_reviewer(self):
        t = self.begin('甲')
        i = self.note(self.b, '问题', '一般：灯不亮', '--task', t)
        self.b.run('leave', '到这里')
        self.a.run('item', 'fixed', i, '修了')
        c = self.chat('acme-3')
        c.run('join', '--role', '审查', '--takeover', self.b.name)
        v = self.commit('v')
        self.a.run('deliver', t, '--commit', v, '--note', '好了')
        c.run('review', t, '--commit', v, '--ok')
        self.a.run('task', 'close', t, '好了')
        self.assertEqual(self.states(i), ['fixed'])


if __name__ == '__main__':
    unittest.main()
