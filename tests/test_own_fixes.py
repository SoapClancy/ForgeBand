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
        self.assertIn('跟着关', self.a.run('item', 'show', own))
        self.b.run('item', 'close', other, '看过了')      # as before

    def test_all_it_had_in_hand_must_be_done(self):
        """Nobody can tell in which of them it was fixed."""
        self.a.run('task', 'drop', self.begin('算了'), '不做了')      # long before
        self.later(60)
        early = self.begin('找毛病')
        i = self.note(self.a, '问题', '一般：灯不亮', '--task', early)
        self.end(early)
        self.later(60)
        one, two = self.begin('甲'), self.begin('乙')
        self.a.run('item', 'fixed', i, '修了')
        self.later(60)
        late = self.begin('丙')      # that one it did not have yet
        self.assertNotIn('跟着关了', self.end(one))
        self.assertIn('跟着关了：#%d' % i, self.end(two))
        self.assertEqual(self.states(i), ['closed'])
        self.end(late)

    def test_what_was_given_up_was_never_reviewed(self):
        one, two = self.begin('甲'), self.begin('乙')
        i = self.note(self.a, '问题', '一般：灯不亮')
        self.a.run('item', 'fixed', i, '修了')
        self.a.run('task', 'drop', one, '不做了')
        self.end(two)
        self.assertEqual(self.states(i), ['fixed'])

    def test_what_another_goes_on_with_is_waited_for(self):
        one, two = self.begin('甲'), self.begin('乙')
        i = self.note(self.a, '问题', '一般：灯不亮')
        self.a.run('item', 'fixed', i, '修了')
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
        self.a.run('item', 'fixed', i, '修了')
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
        self.later(60)
        self.a.run('item', 'fixed', i, '修了')
        self.b.run('review', t, '--commit', v, '--ok')      # has not seen it
        self.a.run('task', 'close', t, '好了')
        self.assertEqual(self.states(i), ['fixed'])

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
