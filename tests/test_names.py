"""Names the user gave the chats: the same one in two projects, parts of one, and old ones."""
import contextlib
import json
import os
import subprocess
import time
import unittest
from unittest import mock

from test_many import Several
from util import Case, ends
from forgeband import base, device, panel, quota


class Twice(Several):
    """Two projects on one computer. The user may give a chat in each the same name."""

    def setUp(self):
        super().setUp()
        self.other = self.repo('other')
        self.a, self.b = self.chat('claude-1').join(), self.chat('claude-2')
        self.b.run('join', cwd=self.other)

    def rename(self, root, i, name):
        with mock.patch.dict(os.environ, self.env):
            db = base.open_box(root)
            try:
                with base.tx(db):
                    panel.rename(db, base.one(db, 'SELECT * FROM agents WHERE id = ?', i), name)
            finally:
                db.close()

    def words(self):
        with mock.patch.dict(os.environ, self.env):
            return {p['name']: [a['words'] for a in p['agents']] for p in panel.data()['projects']}


class Namesakes(Twice):
    def test_the_limit_of_one_chats_model_does_not_stop_its_namesake_elsewhere(self):
        for root in (self.project, self.other):
            self.rename(root, 1, '前端')
        self.a.run('usage', '模型7d:99:%d' % (self.t + 3 * 86400))
        self.b.run('task', 'add', '活', cwd=self.other)
        out = self.b.run('state', cwd=self.other)
        self.assertNotIn('额度到停下线', out)      # its own model was never used up
        self.assertIn('活', self.b.run('task', 'claim', 1, cwd=self.other))

    def test_the_page_does_not_say_that_the_namesake_is_out_of_quota(self):
        for root in (self.project, self.other):
            self.rename(root, 1, '前端')
        self.a.run('usage', '模型7d:99:%d' % (self.t + 3 * 86400))
        self.b.run('who', cwd=self.other)
        said = self.words()
        self.assertIn('额度用完', said['project'][0])
        self.assertNotIn('额度用完', said['other'][0])

    def test_nobody_has_to_write_it_down(self):
        """The Claude app itself notes that the weekly limit of one model is used up."""
        for root in (self.project, self.other):
            self.rename(root, 1, '前端')
        with open(os.path.join(self.folder('.claude/projects/p'), 'claude-1.jsonl'), 'w') as f:
            f.write(json.dumps({
                'type': 'assistant', 'error': 'rate_limit', 'isApiErrorMessage': True, 'message': {},
                'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S.0Z', time.gmtime(self.t)),
                'quotaLimits': {'resetsAt': self.t + 3 * 86400,
                                'rateLimitType': 'seven_day_opus'}}) + '\n')
        self.assertIn('额度到停下线', self.a.run('state'))      # that is right
        self.b.run('task', 'add', '活', cwd=self.other)
        self.assertIn('活', self.b.run('task', 'claim', 1, cwd=self.other))

    def test_a_good_reading_of_the_namesake_does_not_send_this_one_back_to_work(self):
        for root in (self.project, self.other):
            self.rename(root, 1, '前端')
        self.a.run('task', 'add', '活')
        self.a.run('usage', '模型7d:99:%d' % (self.t + 3 * 86400))
        self.later(60)
        self.b.run('usage', '模型7d:10:%d' % (self.t + 3 * 86400), cwd=self.other)
        self.assertIn('现在不接新任务', self.a.run('task', 'claim', 1, code=2))

    def test_another_vendors_namesake(self):
        g = self.chat('claude-3').join('--new', 'gemini')
        self.rename(self.project, 2, '前端')
        self.rename(self.other, 1, '前端')
        g.run('usage', '5h:100:%d' % (self.t + 3600))
        self.b.run('task', 'add', '活', cwd=self.other)
        self.assertIn('活', self.b.run('task', 'claim', 1, cwd=self.other))

    def test_a_name_given_up_long_ago_elsewhere(self):
        self.rename(self.project, 1, '前端')
        self.a.run('usage', '模型7d:99:%d' % (self.t + 3 * 86400))
        self.rename(self.project, 1, '后端')
        self.rename(self.other, 1, '前端')
        self.b.run('task', 'add', '活', cwd=self.other)
        self.assertIn('活', self.b.run('task', 'claim', 1, cwd=self.other))


class Limits(Twice):
    def setUp(self):
        super().setUp()
        for root in (self.project, self.other):
            self.rename(root, 1, '前端')

    def up(self, chat, root, used=99):
        chat.run('usage', '模型7d:%d:%d' % (used, self.t + 3 * 86400), cwd=root)

    def full(self, root):
        with mock.patch.dict(os.environ, self.env), contextlib.closing(base.open_box(root)) as db:
            return bool(quota.until(db, base.one(db, 'SELECT * FROM agents WHERE id = 1')))

    def test_a_listener_of_the_namesake_still_hears_a_letter(self):
        self.b.run('inbox', cwd=self.other)
        c = self.chat('chatgpt-1')
        c.run('join', cwd=self.other)
        self.up(self.a, self.project)
        c.run('send', '--to', '前端', '急事', cwd=self.other)
        p = subprocess.Popen(self.b.argv('watch', '--tick', '0.05'), env=self.b.environ(),
                             cwd=self.other, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        try:
            self.assertIn('1 封新信', ends(p, 6))
        except subprocess.TimeoutExpired:
            self.fail('信在，监听不叫它')

    def test_back_with_the_project(self):
        self.up(self.a, self.project)
        self.up(self.b, self.other)
        self.later(60)
        with mock.patch.dict(os.environ, self.env):
            panel.act('back', {'account': '前端', 'project': self.project}, '')
        self.assertEqual((self.full(self.project), self.full(self.other)), (False, True))

    def test_the_account_itself_is_still_shared(self):
        self.a.run('usage', '7d:99:%d' % (self.t + 3 * 86400))
        self.b.run('state', cwd=self.other)
        self.assertTrue(self.full(self.other))


class Renamed(Case):
    """`--to maple` is allowed where only one fits."""

    def setUp(self):
        super().setUp()
        self.a, self.c = self.chat('claude-1').join(), self.chat('chatgpt-1').join()

    def rename(self, i, name):
        with mock.patch.dict(os.environ, self.env):
            db = self.db()
            try:
                with base.tx(db):
                    panel.rename(db, base.one(db, 'SELECT * FROM agents WHERE id = ?', i), name)
            finally:
                db.close()


class Parts(Renamed):
    def test_a_part_that_meant_the_renamed_one(self):
        self.c.run('send', '--to', 'claude', '一')      # the only one: the tool takes it
        self.rename(1, '小锤')
        b = self.chat('claude-2').join('--role', '审查')
        r = subprocess.run(self.c.argv('send', '--to', 'claude', '接着上一封：删掉旧的'),
                           env=self.c.environ(), cwd=self.project, stdout=subprocess.PIPE)
        self.assertNotIn('接着上一封', b.run('inbox'), r.stdout.decode())

    def test_refused_before_anyone_new_is_created(self):
        self.a.run('leave', '做到一半')
        out = self.chat('claude-2').run('join', '--takeover', 'claude')      # only one fits
        self.assertIn('已接替 ' + self.a.name, out)


class Short(Renamed):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (self.chat(n).join() for n in ('claude-1', 'claude-2', 'chatgpt-1'))

    def test_two_were_always_there_and_one_is_renamed(self):
        self.assertIn('不止一个', self.c.run('send', '--to', 'claude', 'x', code=2))
        self.rename(1, '小锤')
        self.assertIn('不止一个', self.c.run('send', '--to', 'claude', 'x', code=2))

    def test_a_takeover_by_part_after_a_rename(self):
        self.rename(1, '小锤')
        self.a.run('leave', '做到一半')
        self.b.run('leave', '别的事')
        out = self.c.run('join', '--takeover', 'claude', code=2)
        self.assertIn('不止一个', out)


class Over(Case):
    def test_an_unknown_vendor_leaves_no_ghost(self):
        a = self.chat('claude-1').join('--new', 'gemini')
        a.run('leave', '做到一半')
        out = self.chat('claude-2').run('join', '--new', 'gemini', '--takeover', 'gemini')
        self.assertIn('已接替 ' + a.name, out)
        self.assertEqual(self.one('SELECT count(*) FROM agents')[0], 2)


class Held(Several):
    def rename(self, i, name, root=None):
        with mock.patch.dict(os.environ, self.env):
            with contextlib.closing(base.open_box(root or self.project)) as db, base.tx(db):
                panel.rename(db, base.one(db, 'SELECT * FROM agents WHERE id = ?', i), name)

    def uses(self):
        with mock.patch.dict(os.environ, self.env):
            return [(u['name'], u['agent'], u['path']) for u in device.listed()]

    def test_device_uses_follow_the_name_only_in_their_own_project(self):
        other = self.repo('other')
        a, b = self.chat('claude-1').join(), self.chat('claude-2')
        b.run('join', cwd=other)
        self.rename(1, '前端')
        self.rename(1, '前端', other)
        a.run('device', 'claim', '应用:甲', '--for', 'x')
        b.run('device', 'claim', '应用:乙', '--for', 'x', cwd=other)
        self.assertIn('没领到', b.run('device', 'claim', '应用:甲', '--for', 'x', cwd=other, code=2))
        self.rename(1, '后端')
        self.assertEqual(sorted(self.uses()), sorted([
            ('应用:甲', '后端', self.project), ('应用:乙', '前端', other)]))
        self.assertNotIn('甲', b.run('state', cwd=other).split('｜你是')[0].split('占着')[-1])
        self.later(3600 + 601)      # its time is over, and the namesake elsewhere takes it
        b.run('device', 'claim', '应用:甲', '--for', 'x', cwd=other)
        self.assertIn('已经归 前端（other）用了', a.run('inbox'))
        self.assertNotIn('已经归', b.run('inbox', cwd=other))

    def test_a_listener_from_before_and_review_under_the_old_name(self):
        a, b, c = (self.chat('claude-%d' % i).join() for i in (1, 2, 3))
        for x in (a, b, c):
            x.run('inbox')
        old, p = b.name, b.watch()
        self.rename(2, '小审')
        a.run('task', 'add', '活')
        a.run('task', 'claim', 1)
        self.assertIn('请了 小审 审', a.run('deliver', 1, '--commit', 'HEAD', '--to', old))
        self.assertIn('1 封新信', ends(p))
        self.assertIn('请审任务 1', b.run('inbox'))
        self.assertIn('没有信', c.run('inbox'))
        b.run('leave', '走了')
        self.assertIn('小审 已经交班', a.run('send', '--to', old, 'x', code=2))
        c.run('join', '--takeover', old)
        self.assertIn('小审 已经由 %s 接替' % c.name, a.run('send', '--to', old, 'x', code=2))
        self.assertIn('请审任务 1', c.run('inbox'))
        self.assertIn('接替', b.run('join', code=2))

    def test_a_rename_while_the_shared_file_is_locked(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        a.run('inbox')
        a.run('device', 'claim', '应用:甲', '--for', 'x')
        old = a.name
        with contextlib.closing(base.raw(os.path.join(self.tmp, 'local', 'machine.db'))) as held:
            held.execute('BEGIN IMMEDIATE')
            self.rename(1, '小锤')
            held.execute('ROLLBACK')
        self.assertEqual(self.uses()[0][1], old)      # still says who, by the name it had
        self.assertIn('占着 应用:甲', a.run('state'))
        self.later(3600 + 601)
        b.run('device', 'claim', '应用:甲', '--for', 'x')
        self.assertIn('过了时间，已经归', a.run('inbox'))


if __name__ == '__main__':
    unittest.main()
