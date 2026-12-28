"""Tasks, versions, reviews, items."""
import os
import re
import subprocess
import sys
import unittest

from util import Case, REPO, until


class Work(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join('--role', '开发')
        self.b = self.chat('chatgpt-1').join('--role', '审查')

    def task(self, *args):
        out = self.a.run('task', 'add', '活', *args)
        i = int(out.split('任务 ', 1)[1].split(' ', 1)[0])
        self.a.run('task', 'claim', i)
        return i

    def asked(self, version, who=None):
        return self.one("SELECT count(*) FROM letters l JOIN messages m ON m.id = l.message"
                        " JOIN candidates c ON c.id = m.candidate JOIN agents a ON"
                        " a.id = l.recipient WHERE m.job = 'review' AND c.version = ? AND"
                        " l.state != 'dropped' AND a.name LIKE ?", version, who or '%')[0]

    def test_a_worktree_of_its_own_as_the_rules_say(self):
        """The commands are taken from the rules. The folder everyone shares is not touched."""
        rule = [x for x in self.a.run('rules').split('\n') if 'git worktree add' in x][0]
        i, said = self.task(), re.findall('`([^`]+)`', rule)
        for text in said[:2]:
            text = text.replace('编号', str(i)).replace('分支', 'feature/mine').split(' ')
            self.git(*text[1:]) if text[0] == 'git' else self.a.run(*text[1:])
        mine = os.path.join(self.project, '.forgeband', 'tmp', str(i), 'work')
        self.assertIn('工作目录：' + mine, self.a.run('task', 'show', i))
        with open(os.path.join(mine, 'new'), 'w') as f:
            f.write('x')
        with open(os.path.join(self.project, '.git', 'info', 'exclude'), 'a') as f:
            f.write('\nlibraries/\n')
        os.makedirs(os.path.join(mine, 'libraries', 'big'))      # copied, and Git ignores it
        self.git('add', 'new', cwd=mine)
        self.git('commit', '-qm', 'mine', cwd=mine)
        self.assertEqual(self.git('status', '--short'), '')
        self.assertFalse(os.path.exists(os.path.join(self.project, 'new')))
        done = self.git('rev-parse', 'feature/mine').strip()
        self.a.run('deliver', i, '--commit', done)
        self.b.run('review', i, '--commit', done, '--ok')
        self.a.run('task', 'close', i, '好了')
        self.assertFalse(os.path.exists(mine))      # nothing of it is left lying about
        self.assertEqual(self.git('rev-parse', 'feature/mine').strip(), done)

    def test_the_one_with_less_in_hand_reviews(self):
        """Nothing else tells the two apart: it used to be always whoever came first."""
        y = self.chat('acme-7').join('--role', '审查')
        self.b.run('task', 'claim', self.b.run('task', 'add', '别的').split('任务 ')[1].split(' ')[0])
        out = self.a.run('deliver', self.task(), '--commit', self.commit('one'))
        self.assertIn('请了 %s 审' % y.name, out)

    def test_whole_round(self):
        i = self.task()
        self.a.run('deliver', i, '--commit', 'HEAD', '--note', '说明')
        got = self.b.run('inbox')
        self.assertIn('请审任务 %d，版本 %s' % (i, self.first), got)
        self.assertIn('说明', got)
        self.assertIn('还欠 1 份审查', self.a.run('task', 'close', i, '完', code=2))
        self.b.run('review', i, '--commit', self.first, '--change', '--issue', '挡住：会崩')
        self.assertIn('要修改', self.a.run('inbox'))
        self.a.run('item', 'fixed', 1, '判空')
        second = self.commit('two')
        self.a.run('deliver', i, '--commit', second)
        self.assertIn('没有信', self.after(self.a))       # delivering answered the request
        self.assertIn('还没关：#1', self.b.run('review', i, '--commit', second, '--ok', code=2))
        self.assertIn('可以收尾', self.b.run('review', i, '--commit', second[:9], '--ok', '--close', 1))
        self.assertIn('没有信', self.after(self.b))       # reviewing answered the request
        self.assertIn('通过了，请收尾', self.a.run('inbox'))
        self.a.run('task', 'close', i, '做好了')
        self.assertIn('没有信', self.after(self.a))
        self.assertIn('没有任务', self.a.run('task', 'list'))

    def after(self, chat):
        chat.run('inbox')
        return chat.run('inbox')

    def test_a_new_version_retires_the_old_one_and_its_requests(self):
        i = self.task()
        self.a.run('deliver', i, '--commit', self.first)
        self.assertEqual(self.asked(self.first), 1)
        second = self.commit('two')
        self.a.run('deliver', i, '--commit', second)
        self.assertEqual((self.asked(self.first), self.asked(second)), (0, 1))
        got = self.b.run('inbox')
        self.assertNotIn(self.first, got)
        self.assertIn('不是现在这个了', self.b.run('review', i, '--commit', self.first, '--ok', code=2))
        self.b.run('review', i, '--commit', second, '--ok')
        third = self.commit('three')
        self.a.run('deliver', i, '--commit', third)
        self.assertIn('还欠 1 份审查', self.a.run('task', 'close', i, '完', code=2))

    def test_same_commit_twice_is_one_delivery(self):
        i = self.task()
        for _ in range(3):
            self.a.run('deliver', i, '--commit', self.first)
        self.assertEqual(self.one('SELECT count(*) FROM candidates')[0], 1)
        self.assertEqual(self.asked(self.first), 1)
        c = self.chat('claude-3').join()
        self.a.run('deliver', i, '--commit', self.first, '--to', c.name)
        self.a.run('deliver', i, '--commit', self.first, '--to', c.name)
        self.assertEqual(self.asked(self.first, c.name), 1)

    def test_nobody_reviews_what_they_wrote(self):
        i = self.task()
        self.a.run('task', 'release', i, '你来')
        self.b.run('task', 'claim', i)
        self.b.run('deliver', i, '--commit', self.first)
        self.a.run('role', '审查')
        for who in (self.a, self.b):
            self.assertIn('你写过', who.run('review', i, '--commit', self.first, '--ok', code=2))
        self.assertEqual(self.asked(self.first), 0)
        self.assertIn('还欠 1 份审查', self.a.run('state'))
        c = self.chat('claude-3').join()
        self.b.run('deliver', i, '--commit', self.first, '--to', c.name)
        c.run('review', i, '--commit', self.first, '--ok')

    def test_claimed_by_mistake(self):
        i = self.task()
        self.a.run('task', 'release', i, '拿错了', '--wrote-nothing')
        self.b.run('task', 'claim', i)
        self.b.run('deliver', i, '--commit', self.first)
        self.a.run('review', i, '--commit', self.first, '--ok')
        j = self.task()
        self.a.run('deliver', j, '--commit', self.first)
        self.assertIn('不能说没写过', self.a.run('task', 'release', j, 'x', '--wrote-nothing', code=2))

    def test_review_goes_to_another_vendor_that_can_answer(self):
        c = self.chat('claude-3').join('--role', '审查')
        i = self.task()
        self.a.run('deliver', i, '--commit', self.first)
        self.assertEqual(self.asked(self.first, 'chatgpt-%'), 1)
        self.later(4000)          # the other vendor has been silent for over an hour
        c.run('state')
        c.run('inbox')
        self.a.run('inbox')
        j = self.task()
        second = self.commit('two')
        self.a.run('deliver', j, '--commit', second)
        self.assertEqual(self.asked(second, c.name), 1)

    def test_high_risk_needs_two_who_do_not_copy_each_other(self):
        c = self.chat('claude-3').join('--role', '审查')
        i = self.task('--risk', '高')
        self.a.run('deliver', i, '--commit', self.first)
        self.assertEqual(self.asked(self.first), 2)
        self.assertIn('--angle', self.b.run('review', i, '--commit', self.first, '--ok', code=2))
        self.assertNotIn('别人怎么审的', self.b.run(
            'review', i, '--commit', self.first, '--ok', '--angle', '断电', '--body', '秘密看法'))
        seen = c.run('task', 'show', i)
        self.assertNotIn('秘密看法', seen)
        self.assertIn('先写自己的', seen)
        self.assertIn('还欠 1 份审查', self.a.run('task', 'close', i, '完', code=2))
        out = c.run('review', i, '--commit', self.first, '--ok', '--angle', '安全')
        self.assertIn('band task show %d' % i, out)
        self.assertIn('秘密看法', c.run('task', 'show', i))
        self.b.run('review', i, '--commit', self.first, '--ok', '--angle', '断电')
        self.a.run('task', 'close', i, '完')

    def test_one_reviewer_twice_is_not_two(self):
        i = self.task('--risk', '高')
        self.a.run('deliver', i, '--commit', self.first)
        for angle in ('断电', '安全'):
            self.b.run('review', i, '--commit', self.first, '--ok', '--angle', angle)
        self.assertIn('还欠 1 份审查', self.a.run('task', 'close', i, '完', code=2))

    def test_evidence_beats_votes(self):
        c = self.chat('claude-3').join('--role', '审查')
        i = self.task('--risk', '高')
        self.a.run('deliver', i, '--commit', self.first)
        self.b.run('review', i, '--commit', self.first, '--ok', '--angle', '一')
        c.run('review', i, '--commit', self.first, '--change', '--angle', '二', '--issue', '挡住：崩')
        self.assertIn('要求修改', self.a.run('task', 'close', i, '完', code=2))
        self.assertIn('由提出的人确认', self.a.run('item', 'close', 1, '没事', code=2))
        self.assertIn('由提出的人确认', self.b.run('item', 'close', 1, '没事', code=2))

    def test_low_risk_is_checked_by_its_author(self):
        i = self.task('--risk', '低')
        self.assertIn('自查过就可以收尾', self.a.run('deliver', i))
        self.a.run('task', 'close', i, '改了错字')
        self.assertEqual(self.one("SELECT count(*) FROM messages WHERE job IS NOT NULL")[0], 0)

    def test_a_version_must_exist(self):
        i = self.task()
        self.assertIn('没有提交', self.a.run('deliver', i, '--commit', 'f' * 40, code=2))
        self.assertIn('要写 --commit', self.a.run('deliver', i, code=2))
        with open(self.project + '/code.txt', 'a') as f:
            f.write('more\n')
        self.assertIn('还没提交的改动', self.a.run('deliver', i, '--commit', 'HEAD').replace(
            '还有没提交', '还没提交'))

    def test_parts_first(self):
        whole = self.task('--risk', '低')
        out = self.a.run('task', 'add', '一半', '--parent', whole, '--risk', '低')
        part = int(out.split('任务 ', 1)[1].split(' ', 1)[0])
        self.assertIn('没关闭的子任务', self.a.run('task', 'close', whole, '完', code=2))
        self.assertIn('一半', self.a.run('task', 'next'))
        self.a.run('deliver', part)
        self.a.run('task', 'close', part, '好了')
        self.a.run('task', 'close', whole, '都好了')

    def test_summary_is_short(self):
        i = self.task('--risk', '低')
        self.a.run('deliver', i)
        self.assertIn('超过 10 行', self.a.run('task', 'close', i, '-', stdin='x\n' * 11, code=2))
        self.assertIn('写一段小结', self.a.run('task', 'close', i, ' ', code=2))

    def test_items(self):
        self.a.run('item', 'add', '待办', '以后做')
        self.assertIn('挡住：', self.a.run('item', 'add', '问题', '没写严重程度', code=2))
        self.b.run('item', 'add', '问题', '一般：慢')
        self.a.run('item', 'fixed', 2, '快了')
        self.assertIn('由提出的人确认', self.a.run('item', 'bounce', 2, 'x', code=2))
        self.b.run('item', 'bounce', 2, '还是慢')
        self.a.run('item', 'fixed', 2, '又快了')
        self.assertIn('band item dispute 2', self.b.run('item', 'bounce', 2, '仍然慢'))
        self.a.run('item', 'dispute', 2, '我测是快的')
        self.b.run('item', 'dispute', 2, '我测是慢的')
        shown = self.a.run('item', 'show', 2)
        self.assertIn('我测是快的', shown)
        self.assertIn('有分歧', shown)
        self.b.run('item', 'replace', 2, '小：偶尔慢')
        self.assertIn('#3', self.a.run('state'))
        self.a.run('item', 'add', '决定', '用蓝色', '--user')
        self.assertIn('只有用户', self.b.run('item', 'close', 4, 'x', code=2))
        self.assertIn('不能替用户', self.b.run('item', 'replace', 4, '用红色', code=2))

    def test_page_stays_short_wherever_the_project_is(self):
        """The line under the page, with its two long paths, counts too."""
        for size in range(130, 300, 10):      # the lists get shorter in steps
            self.project = self.folder('p' * max(1, size - len(self.tmp) - 1))
            self.git('init', '-q')
            self.a.run('join')
            self.test_page_stays_short()

    def test_page_stays_short(self):
        sys.path.insert(0, REPO)
        from forgeband import base, view
        db = self.db()
        with base.tx(db):
            for n in range(300):
                db.execute('INSERT INTO items (kind, title, raiser, state, created)'
                           " VALUES ('todo', ?, 1, 'open', 0)", ('很长的一条待办' * 20,))
                db.execute('INSERT INTO tasks (title, risk, state, created)'
                           " VALUES (?, 'normal', 'open', 0)", ('很长的一个任务' * 20,))
        db.close()
        out = self.a.run('state')
        self.assertLess(view.tokens(out), 2000)
        self.assertIn('还有', out)


class Race(Case):
    def test_sixteen_processes_two_thousand_tasks(self):
        self.chat('claude-1').join()
        db = self.db()
        db.execute('BEGIN')
        for n in range(2000):
            db.execute("INSERT INTO tasks (title, risk, state, created)"
                       " VALUES (?, 'low', 'open', 0)", (str(n),))
        for n in range(16):
            db.execute('INSERT INTO agents (id, name, provider, adapter, joined, seen)'
                       " VALUES (?, ?, 'x', 'generic', 0, 0)", (100 + n, 'x-%d-y' % n))
        db.execute('COMMIT')
        code = '''
import sys
sys.path.insert(0, %r)
from forgeband import base, work
db = base.open_box(%r)
me = base.one(db, 'SELECT * FROM agents WHERE id = ?', int(sys.argv[1]))
while True:
    t = work.claim_next(db, me, '/')
    if not t: break
    print(t['id'])
''' % (self.tool, self.project)
        running = [subprocess.Popen([sys.executable, '-c', code, str(100 + n)], env=self.env,
                                    stdout=subprocess.PIPE) for n in range(16)]
        got = []
        for p in running:
            got.append(p.communicate(timeout=100)[0].split())
            self.assertEqual(p.returncode, 0)
        everything = [x for part in got for x in part]
        self.assertEqual(len(everything), 2000)
        self.assertEqual(len(set(everything)), 2000)
        doing = "SELECT count(*) FROM tasks WHERE state = 'doing'"
        self.assertEqual(db.execute(doing).fetchone()[0], 2000)
        db.close()


if __name__ == '__main__':
    unittest.main()
