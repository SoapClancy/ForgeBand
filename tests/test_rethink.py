"""The same kind of fault again: whoever is patching hears of it, and only then."""
import unittest

from test_rounds import Rounds

AGAIN = '版被退回了'


class Rethink(Rounds):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.c = self.other()

    def refuse(self, who, i, version, *more):
        who.run('review', i, '--commit', version, '--change', '--issue', '挡住：空文件会崩', *more)
        return self.a.run('inbox')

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
        self.assertIn('先停下想换做法', second)
        third = self.refuse(self.b, i, self.deliver(i, self.commit('3')))      # no text of its own
        self.assertIn('\n已经有 3 ' + AGAIN, third)
        self.assertNotIn('\n\n已经有', third)
        self.assertNotIn(AGAIN, self.b.run('task', 'show', i))      # it is not the reviewer's word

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
