"""Whom the tool picks when anybody of a role will do."""
import unittest

import test_mail


class Helper(test_mail.Mail):
    def ask(self, *more):
        return self.a.run('send', '--to', 'one:设计', '看看这个', *more)

    def test_whoever_took_over_knows_the_task(self):
        """It reads what the other left, as with reviews."""
        self.x.run('role', '设计')
        y = self.chat('acme-2').join('--role', '设计')
        n = int(y.run('task', 'add', '画图').split('任务 ')[1].split(' ')[0])
        y.run('task', 'claim', n)
        y.run('leave', '做到一半')
        z = self.chat('acme-3').join('--takeover', y.name)
        self.assertIn('给 %s：做过或审过这个任务' % z.name, self.ask('--task', n))

    def test_it_says_if_nobody_can_wake_it(self):
        self.x.run('role', '设计')
        out = self.ask()
        self.assertRegex(out, '叫不醒|叫醒|收信不通')


if __name__ == '__main__':
    unittest.main()
