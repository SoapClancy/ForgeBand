import unittest
from util import Case


class Apart(Case):
    def test_the_rules_can_be_read_again(self):
        c = self.chat('claude-3').join('--role', '只用模拟器')
        self.assertIn('没人登记', c.run('rules'))

    def test_who_steps_back_does_not_hold_up_a_task(self):
        """It found something, then the user has it share only the simulators."""
        a, b = self.chat('claude-1').join('--role', '开发'), self.chat('claude-2').join('--role', '审查')
        v = self.commit('one')
        a.run('task', 'add', 'x')
        a.run('task', 'claim', 1)
        a.run('deliver', '1', '--commit', v, '--note', 'x')
        b.run('review', '1', '--commit', v, '--change', '--issue', '挡住：y', '--body', 'y')
        b.run('role', '只用模拟器'); b.run('role', '审查', '--drop')
        c = self.chat('claude-3').join('--role', '审查')
        v = self.commit('two')
        a.run('inbox')
        a.run('deliver', '1', '--commit', v, '--note', 'x')
        self.assertIn('等你确认：#1', c.run('inbox'))
        c.run('review', '1', '--commit', v, '--ok', '--close', '1', '--body', 'z')
        a.run('task', 'close', '1', '好')


if __name__ == '__main__':
    unittest.main()
