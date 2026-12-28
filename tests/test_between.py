"""What the user, another chat or the computer does between two steps of one command."""
import contextlib
import hashlib
import os
import unittest
from unittest.mock import patch

from util import Case
from forgeband import base, mail, panel, people, work


class Between(Case):
    """a belongs to a vendor that listens for itself, x is woken from outside."""

    def setUp(self):
        super().setUp()
        self.a, self.x = self.chat('claude-1').join(), self.chat('acme-1').join()
        for chat in (self.a, self.x):
            chat.run('inbox')
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        box = contextlib.closing(self.db())
        self.box = box.__enter__()
        self.addCleanup(box.__exit__)

    def me(self, chat):
        return base.one(self.box, 'SELECT * FROM agents WHERE name = ?', chat.name)

    def click(self, do, chat=None, body=''):
        return panel.act(do, {'agents': [self.me(chat)['id']]} if chat else {}, body)

    def test_stopped_after_the_command_began(self):
        self.x.run('task', 'add', '画图', '--risk', '低')
        self.x.run('task', 'add', '写字', '--risk', '低')
        self.a.run('task', 'claim', 1)
        folder = self.folder('project/.forgeband/tmp/1')
        before = self.me(self.a)      # what each command read first
        self.click('stop', self.a)
        for what in (lambda: work.claim_next(self.box, before, self.project),
                     lambda: work.claim(self.box, before, 2, self.project),
                     lambda: work.close(self.box, before, 1, '好了', drop=True)):
            with self.assertRaisesRegex(base.Stop, '叫停'):
                what()
        self.assertIsNone(self.one('SELECT owner FROM tasks WHERE id = 2')[0])
        self.assertIn('叫停', self.a.run('task', 'close', 1, '好了', code=2))
        self.assertTrue(os.path.isdir(folder))
        self.click('continue', self.a)
        self.a.run('task', 'drop', 1, '不做')
        self.assertFalse(os.path.isdir(folder))

    def test_a_listener_ends_for_nobody_who_was_just_stopped(self):
        before = self.me(self.a)
        self.click('send', self.a, '删掉旧表')
        self.click('stop', self.a)
        self.assertIsNone(mail.reason_to_stop(self.box, before))
        self.assertEqual(self.one("SELECT state FROM mailbox WHERE kind = 'user'")[0], 'stored')
        self.click('continue', self.a)
        self.assertIn('新信', mail.reason_to_stop(self.box, self.me(self.a)))

    def test_who_was_away_when_all_went_on(self):
        self.x.run('task', 'add', '画图', '--risk', '低')
        self.x.run('task', 'claim', 1)
        self.x.run('leave', '明天接着做')
        self.click('stop')
        self.later(3600)
        self.click('continue')
        self.assertNotIn('接着做手上的事', ''.join(r[0] or '' for r in self.box.execute(
            'SELECT body FROM messages')))
        self.assertNotIn('叫停', self.x.run('join').strip().split('\n')[-1])
        self.x.run('deliver', 1)

    def test_a_demand_that_came_after_the_commit(self):
        self.a.run('task', 'add', '导出')
        self.a.run('task', 'claim', 1)
        two = self.commit('two')
        self.x.run('item', 'add', '问题', '挡住：丢掉最后一行', '--task', 1)
        self.assertIn('你还没看', self.a.run('deliver', 1, '--commit', two, code=2))
        self.assertEqual(self.one('SELECT state FROM items')[0], 'open')
        self.a.run('inbox')
        self.a.run('deliver', 1, '--commit', two)

    def test_the_dashboard_looks_and_writes_in_one_step(self):
        """Or a letter would go to a chat that was replaced a moment before."""
        team = people.team

        def look(db):
            seen.append(db.in_transaction)
            return team(db)

        seen = []
        with patch.object(people, 'team', look):
            self.click('send', self.x, '用新的密钥')
        self.assertTrue(seen and seen[0])

    def test_a_slow_wake_up_counts_only_for_what_it_was_for(self):
        self.x.env['ACME_SANDBOX'] = self.env['ACME_SANDBOX'] = '1'
        self.a.run('send', '--to', self.x.name, '第一件')
        x = self.me(self.x)['id']
        self.box.execute('UPDATE agents SET wake_claim = ? WHERE id = ?', (self.t, x))
        self.x.run('inbox')
        self.x.run('done', self.one("SELECT id FROM messages WHERE body = '第一件'")[0])
        self.a.run('send', '--to', self.x.name, '第二件')
        mail._woken(self.box, x, None, self.t)      # only now the first one returns
        self.assertEqual(self.one("SELECT state FROM mailbox WHERE body = '第二件'")[0], 'stored')

    def test_a_listener_outlives_the_folder_it_was_started_in(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder('gone'))
        os.rmdir(os.path.join(self.tmp, 'gone'))
        mail.beat(self.box, self.project, 0)
        self.assertEqual(os.getcwd(), '/')

    def test_who_closes_is_told_what_goes(self):
        self.a.run('task', 'add', '导出')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', self.first)
        self.x.run('inbox')
        self.x.run('review', 1, '--commit', self.first, '--ok')
        self.assertIn('先收走', self.a.run('inbox'))

    def test_other_rules_need_another_number(self):
        """Chats hear of new rules only by the number. If this fails: raise VERSION, in SKILL.md
        too, and write the new pair here."""
        here = os.path.dirname(os.path.realpath(base.__file__))
        rules = ' '.join(hashlib.sha256(base.page('rules.md', x).encode()).hexdigest()[:12]
                         for x in base.LANGUAGES)
        self.assertEqual((base.VERSION, rules), (
            '0.7.0', '5d524f05601e eacb08998615'))
        for x in ('', 'en'):
            skill = base.read(os.path.join(here, '..', 'skill', x, 'SKILL.md'))
            self.assertEqual(skill.count(base.VERSION), 2)


if __name__ == '__main__':
    unittest.main()
