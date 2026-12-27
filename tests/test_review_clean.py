"""Closing a task while others may still be at work in its folder: whose work is spared, whose folder
goes, and what the clearing of old text costs everybody else."""
import os
import shlex
import subprocess
import time
import unittest

from util import Case


class Folder(Case):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.top = os.path.join(self.project, '.forgeband', 'tmp', '1')

    def put(self, *path):
        path = os.path.join(self.top, *path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('half done')
        return path

    def last(self, chat):
        return self.one('SELECT max(id) FROM messages WHERE sender = (SELECT id FROM agents'
                        ' WHERE name = ?)', chat.name)[0]

    def b_asks_back(self):
        """With --re, as `band inbox` itself says below every letter that wants an answer."""
        self.b.run('send', '--re', self.last(self.a), '有个问题')
        self.a.run('inbox')
        self.a.run('send', '--re', self.last(self.b), '这样做')
        self.b.run('inbox')

    def delivered(self):
        self.a.run('task', 'add', '写字')
        self.a.run('task', 'claim', 1)
        self.a.run('deliver', 1, '--commit', self.first, '--to', self.b.name)
        self.b.run('inbox')

    def approved(self, chat):
        chat.run('inbox')
        chat.run('review', 1, '--commit', self.first, '--ok')
        self.a.run('inbox')
        return self.a.run('task', 'close', 1, '好了')

    def test_a_helper_who_asked_something_first(self):
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('send', '--to', self.b.name, '--task', 1, '帮忙画图标')
        self.b.run('inbox')
        self.b_asks_back()
        mine = self.put('icons', 'a.svg')
        self.a.run('deliver', 1)
        out = self.a.run('task', 'close', 1, '好了')
        self.assertTrue(os.path.exists(mine), out)
        self.assertIn('别动', out)

    def test_a_reviewer_who_asked_something_first(self):
        c = self.chat('claude-3').join()
        self.delivered()
        self.b_asks_back()
        mine = self.put('b', 'attack.py')
        out = self.approved(c)
        self.assertTrue(os.path.exists(mine), out)
        self.assertIn('别动', out)

    def test_who_asked_something_has_not_read_the_answer_yet(self):
        """In the middle of a long turn. Asking counts as an answer, so somebody else was asked too."""
        c = self.chat('claude-3').join()
        self.delivered()
        mine = self.put('b', 'attack.py')
        self.b.run('send', '--re', self.last(self.a), '有个问题，我先接着写测试')
        self.a.run('inbox')
        self.a.run('send', '--re', self.last(self.b), '这样做')
        out = self.approved(c)
        self.assertTrue(os.path.exists(mine), out)

    def test_a_helper_has_not_read_the_answer_yet(self):
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.a.run('send', '--to', self.b.name, '--task', 1, '帮忙画图标')
        self.b.run('inbox')
        mine = self.put('icons', 'a.svg')
        self.b.run('send', '--re', self.last(self.a), '有个问题，我先接着画')
        self.a.run('inbox')
        self.a.run('send', '--re', self.last(self.b), '这样做')
        self.a.run('deliver', 1)
        out = self.a.run('task', 'close', 1, '好了')
        self.assertTrue(os.path.exists(mine), out)

    def test_who_is_done_does_not_keep_it(self):
        """It had no time, or it was only told how things went."""
        c = self.chat('claude-3').join()
        self.delivered()
        self.put('x')
        self.b.run('send', '--re', self.last(self.a), '我没空，请别人审')
        self.a.run('inbox')
        self.a.run('send', '--re', self.last(self.b), '--info', '好')
        out = self.approved(c)
        self.assertFalse(os.path.exists(self.top), out)

    def test_a_reviewer_was_replaced_and_the_new_chat_finished(self):
        """What the tool itself advises when a chat has become long."""
        self.delivered()
        self.put('b', 'attack.py')
        self.b.run('leave', '聊天太长了')
        out = self.approved(self.chat('claude-3').join('--takeover', self.b.name))
        self.assertFalse(os.path.exists(self.top), out)

    def test_a_reviewer_left_and_somebody_else_approved(self):
        c = self.chat('claude-3').join()
        self.delivered()
        self.put('b', 'attack.py')
        self.b.run('leave', '走了')
        out = self.approved(c)
        self.assertFalse(os.path.exists(self.top), out)

    def test_another_task_whose_folder_lies_in_a_worktree_of_this_one(self):
        """The path that task 2 has in the database exists, so that is where somebody works."""
        with open(os.path.join(self.project, '.gitignore'), 'w') as f:
            f.write('.forgeband/\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'ignore')
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        code = os.path.join(self.top, 'code')
        self.git('worktree', 'add', '-q', '-b', 'one', code)
        two = os.path.join(code, '.forgeband', 'tmp', '2')
        os.makedirs(two)
        with open(os.path.join(two, 'notes.md'), 'w') as f:
            f.write('two hours of work\n')
        self.b.run('task', 'add', '写字', '--risk', '低')
        self.b.run('task', 'claim', 2, cwd=two)
        self.assertEqual(self.one('SELECT workdir FROM tasks WHERE id = 2')[0], two)
        self.a.run('deliver', 1)
        out = self.a.run('task', 'close', 1, '好了')
        self.assertTrue(os.path.exists(os.path.join(two, 'notes.md')), out)
        self.assertIn('别动', out)

    def test_the_folder_goes_also_when_old_text_could_not_be_cleared(self):
        with open(os.path.join(self.tool, 'forgeband', 'clean.py'), 'a') as f:
            f.write("\n\ndef words(db):\n    raise __import__('sqlite3').OperationalError("
                    "'database is locked')\n")
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        self.put('draft.txt')
        self.a.run('deliver', 1)
        out = subprocess.run(self.a.argv('task', 'close', 1, '好了'), env=self.a.environ(), cwd=self.project,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode()
        self.assertFalse(os.path.exists(self.top), out)

    def test_the_way_out_of_a_deleted_folder(self):
        self.project = self.folder('my project')
        self.git('init', '-q', '-b', 'main')
        self.commit('one')
        self.a.run('join')
        self.a.run('task', 'add', '画图', '--risk', '低')
        self.a.run('task', 'claim', 1)
        top = self.folder('my project/.forgeband/tmp/1')
        self.a.run('deliver', 1)
        out = self.a.run('task', 'close', 1, '好了', cwd=top)
        self.assertIn('cd ' + shlex.quote(self.project), out)


class Words(Case):
    def test_what_is_cleared_already_costs_nothing(self):
        """A thousand tasks with eight letters each, all closed two months ago."""
        from forgeband import clean
        self.chat('claude-1').join()
        db, old = self.db(), time.time() - 60 * 86400
        db.execute('BEGIN')
        for i in range(1, 1001):
            db.execute("INSERT INTO tasks (id, title, body, risk, state, created, closed, summary)"
                       " VALUES (?, 't', 'b', 'low', 'closed', ?, ?, 's')", (i, old, old))
            for _ in range(8):
                m = db.execute("INSERT INTO messages (sender, kind, body, task, created)"
                               " VALUES (1, 'ask', 'x', ?, ?)", (i, old)).lastrowid
                db.execute("INSERT INTO letters (message, recipient, state) VALUES (?, 1, 'handled')",
                           (m,))
        db.execute('COMMIT')
        clean.words(db)
        self.assertEqual(db.execute('SELECT count(*) FROM messages WHERE body IS NOT NULL AND'
                                    ' task IS NOT NULL').fetchone()[0], 0)
        before, start = db.total_changes, time.process_time()
        clean.words(db)
        took = time.process_time() - start
        self.assertEqual(db.total_changes, before)
        self.assertLess(took, .5)      # with the lock that everybody else waits for
        db.close()


if __name__ == '__main__':
    unittest.main()
