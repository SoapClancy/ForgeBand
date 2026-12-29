"""The same kind of fault again: both sides hear of it, and from the third time on so does the user."""
import contextlib
import unittest

from test_rounds import Rounds

from forgeband import view

AGAIN = '版被退回了'


class Rethink(Rounds):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.c = self.other()

    def refuse(self, who, i, version, *more):
        who.run('review', i, '--commit', version, '--change', '--issue', '挡住：空文件会崩', *more)
        return self.a.run('inbox')

    def told(self):
        """What the user reads about it on the page."""
        with contextlib.closing(self.db()) as db:
            return [x for x in view.needs_user(db, []) if '没过审查' in x]

    def thrice(self):
        i = self.task(self.a)
        for n in '123':
            self.assertEqual(self.told(), [])
            self.later(60)
            self.refuse(self.b, i, self.deliver(i, self.commit(n)))
        return i

    def deliver(self, i, version):
        self.a.run('deliver', i, '--commit', version)
        return version

    def test_the_second_version_sent_back_says_so(self):
        i = self.task(self.a)
        first = self.refuse(self.b, i, self.deliver(i, self.first), '--body', '先看空文件')
        self.assertIn('要修改', first)
        self.assertNotIn(AGAIN, first)
        second = self.refuse(self.b, i, self.deliver(i, self.commit('2')), '--body', '还是空文件')
        self.assertIn('还是空文件\n已经有 2 ' + AGAIN, second)
        self.assertIn('换做法，还是砍小', second)
        third = self.refuse(self.b, i, self.deliver(i, self.commit('3')))      # no text of its own
        self.assertIn('\n已经有 3 ' + AGAIN, third)
        self.assertNotIn('\n\n已经有', third)
        self.assertNotIn(AGAIN, self.b.run('task', 'show', i))      # it is not the reviewer's word

    def test_the_reviewer_hears_the_same(self):
        i = self.task(self.a)
        for n, said in (('1', None), ('2', '换做法，还是砍小'), ('3', '网页上会告诉用户')):
            v = self.deliver(i, self.commit(n))
            out = self.b.run('review', i, '--commit', v, '--change', '--issue', '挡住：空文件会崩')
            heard = self.a.run('inbox')
            for text in (out, heard):
                self.assertEqual(AGAIN in text, bool(said), text)
                self.assertIn(said or '', text)
        self.assertNotIn(AGAIN, self.b.run('review', i, '--commit', v, '--ok', '--close', 1, '--close', 2,
                                           '--close', 3))

    def test_the_third_time_the_user_is_told_in_plain_words(self):
        i = self.thrice()
        self.assertEqual(self.told(), ['第 3 次没过审查：任务 1 活（%s）。它还没写卡在哪' % self.a.name])
        self.a.run('task', 'note', i, '改到一半，在 tmp/1')      # how far it is, not for the user
        self.assertIn('它还没写卡在哪', self.told()[0])
        self.a.run('task', 'note', i, '接着在改，有空看一眼：空文件总是漏。先换个读法试试')
        self.a.run('task', 'note', i, '换了读法，测试在跑')
        self.assertTrue(self.told()[0].endswith('）。接着在改，有空看一眼：空文件总是漏。先换个读法试试'))
        self.a.run('task', 'note', i, '等你定：换了也漏。建议先不支持空文件')
        self.assertTrue(self.told()[0].endswith('）。等你定：换了也漏。建议先不支持空文件'))
        self.later(60)      # the reviewer adds something about the same version
        self.refuse(self.b, i, self.one('SELECT version FROM candidates WHERE live = 1')[0])
        self.assertTrue(self.told()[0].endswith('）。等你定：换了也漏。建议先不支持空文件'))
        self.a.run('leave', '额度用完')      # whoever goes on finds it as it was
        c = self.chat('claude-3').join('--takeover', self.a.name)
        self.assertIn('（%s）。等你定：换了也漏' % c.name, self.told()[0])

    def test_it_is_gone_with_the_next_version_and_back_if_that_fails_too(self):
        i = self.thrice()
        self.a.run('task', 'note', i, '等你定：要不要支持空文件')
        self.later(60)
        v = self.deliver(i, self.commit('4'))
        self.assertEqual(self.told(), [])
        self.later(60)
        self.refuse(self.b, i, v)
        self.assertEqual(self.told(), ['第 4 次没过审查：任务 1 活（%s）。它还没写卡在哪' % self.a.name])
        self.b.run('review', i, '--commit', v, '--ok', *sum((['--close', n] for n in range(1, 5)), []))
        self.assertEqual(self.told(), [])      # looked at again, and it is fine

    def test_it_is_gone_with_the_task(self):
        i = self.thrice()
        self.assertEqual(len(self.told()), 1)
        self.a.run('task', 'drop', i, '用户说不做了')
        self.assertEqual(self.told(), [])

    def test_two_who_refuse_one_version_are_one_time(self):
        i = self.task(self.a, '--risk', '高')
        v = self.deliver(i, self.first)
        self.assertNotIn(AGAIN, self.refuse(self.b, i, v, '--angle', '数据'))
        self.assertNotIn(AGAIN, self.refuse(self.c, i, v, '--angle', '设计'))
        self.assertNotIn(AGAIN, self.refuse(self.c, i, v, '--angle', '设计'))      # said twice

    def test_other_tasks_and_versions_that_passed_do_not_count(self):
        i, k = self.task(self.a), self.task(self.a)
        self.refuse(self.b, i, self.deliver(i, self.first))
        v = self.deliver(k, self.commit('2'))
        self.b.run('review', k, '--commit', v, '--ok')
        self.assertNotIn(AGAIN, self.refuse(self.b, k, self.deliver(k, self.commit('3'))))


if __name__ == '__main__':
    unittest.main()
