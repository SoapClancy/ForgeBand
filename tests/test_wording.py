"""The page on which the user settles the words: what is written down, and what must never be lost."""
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
import uuid

from util import REPO, Case
from forgeband import wording
from forgeband.base import Stop


def text(i, old, pick='', **suggest):
    return {'id': i, 'page': '首页', 'old': old, 'when': '标题下面', 'suggest': suggest, 'pick': pick}


class Wording(Case):
    def setUp(self):
        super().setUp()
        self.list = os.path.join(self.project, 'list.json')
        self.put([text(1, '还差〔金额〕', '超了〔金额〕', a='超了〔金额〕'), text(2, '好', '好', a='不改')])

    def put(self, texts):
        with open(self.list, 'w') as f:
            json.dump({'title': '文案', 'texts': texts}, f)

    def change(self, i, do, words, old, seen=(), op=None):
        return {'id': str(i), 'do': do, 'text': words, 'old': old, 'seen': list(seen),
                'op': op or str(uuid.uuid4())}

    def now(self):
        return {i: r['text'] for i, r in wording.shown(self.list)['saved'].items()}

    def raw(self):
        with open(wording.log(self.list), 'rb') as f:
            return f.read()

    def test_the_file_only_grows(self):
        a = self.change(2, 'accept', '好', '好')
        self.assertEqual(wording.save(self.list, [a]), [])
        first = self.raw()
        wording.save(self.list, [a])      # sent again, because the answer was lost
        self.assertEqual(self.raw(), first)
        wording.save(self.list, [self.change(2, 'clear', '', '好', [a['op']])])
        self.assertTrue(self.raw().startswith(first))
        self.assertEqual((self.now(), len(wording.history(self.list))), ({}, 2))

    def test_another_window_is_not_overwritten_unseen(self):
        a, b = self.change(2, 'other', '甲', '好'), self.change(2, 'other', '乙', '好')
        self.assertEqual([wording.save(self.list, [x]) for x in (a, b)], [[], ['2']])
        self.assertEqual(self.now(), {'2': '甲'})
        self.assertEqual(wording.save(self.list, [dict(b, seen=[a['op']])]), [])
        self.assertEqual(self.now(), {'2': '乙'})

    def test_many_windows_at_once(self):
        self.put([text(i, '字%d' % i, '字') for i in range(20)])
        some = [threading.Thread(target=wording.save, args=(
            self.list, [self.change(i, 'accept', '字', '字%d' % i)])) for i in range(20)]
        [t.start() for t in some]
        [t.join() for t in some]
        self.assertEqual(len(self.now()), 20)

    def test_a_line_that_was_cut_off_spoils_nothing(self):
        wording.save(self.list, [self.change(2, 'accept', '好', '好')])
        with open(wording.log(self.list), 'ab') as f:
            f.write('{"id": "1", "te'.encode())
        wording.save(self.list, [self.change(1, 'other', '超〔金额〕', '还差〔金额〕')])
        self.assertEqual(self.now(), {'1': '超〔金额〕', '2': '好'})

    def test_a_decision_belongs_to_its_text(self):
        """A number that was given to another text brings no old decision along."""
        a = self.change(2, 'accept', '好', '好')
        wording.save(self.list, [a])
        self.put([text(2, '删除', '删掉')])
        self.assertEqual(self.now(), {})
        self.assertEqual(wording.save(self.list, [self.change(2, 'accept', '好', '好')]), ['2'])
        self.assertEqual(wording.save(self.list, [self.change(2, 'accept', '删掉', '删除')]), [])

    def test_result_tells_what_to_ask_and_keeps_a_copy(self):
        wording.save(self.list, [self.change(1, 'other', ' 超支了', '还差〔金额〕')])
        out = wording.result(self.list)
        self.assertIn('→  超支了｜占位符对不上', out)      # letter by letter
        self.assertIn('2 | 还没定', out)
        self.assertIn('还没定 1 条', out)
        copies = [n for n in os.listdir(self.project) if n.endswith('.bak')]
        self.assertEqual(len(copies), 1)
        with open(os.path.join(self.project, copies[0]), 'rb') as f:
            self.assertEqual(f.read(), self.raw())

    def test_check_finds_what_the_user_should_not_see(self):
        self.assertEqual(wording.check(self.list), '清单没问题')
        self.put([text(1, '还差〔金额〕', '超支了'), text(2, '好')])
        out = wording.check(self.list)
        self.assertIn('1 的占位符和原文不一样：超支了', out)
        self.assertIn('2 还没有推荐的那句', out)
        for bad in ([text(1, '甲'), text('1', '乙')], [{'id': 1}], [None], [text(1, None)]):
            self.put(bad)
            self.assertRaises(Stop, wording.check, self.list)

    def test_the_vote_is_blind_and_counted(self):
        self.put([text(1, '甲', a='乙', b='丙', c='乙'), text(2, '丁', a='不改', b='丁', c='丁'),
                  text(3, '戊', a='己', b='庚', c='辛')])
        wording.mix(self.list)
        votes = wording.written(os.path.join(self.project, 'vote.json'))
        self.assertEqual([v['id'] for v in votes], ['1', '3'])
        self.assertEqual({k for v in votes for k in v}, {'id', 'old', 'when', 'A', 'B', 'C'}, votes)
        self.assertRaises(Stop, wording.mix, self.list)      # the votes would no longer fit
        self.assertRaises(Stop, wording.count, self.list)
        letter = {v[k]: k for v in votes for k in 'ABC' if k in v}
        for who, one, three in (('a', '乙', '己'), ('b', '乙', '庚'), ('c', '丙', '辛')):
            with open(os.path.join(self.project, 'vote-%s.json' % who), 'w') as f:
                json.dump({'1': letter[one], '3': letter[three]}, f)
        out = wording.count(self.list)
        self.assertIn('3 平票', out)
        self.assertEqual([x['pick'] for x in wording.load(self.list)['texts']], ['乙', '丁', ''])

    def test_only_this_computer_and_only_whole_changes(self):
        s = wording.server(self.list, 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        home = 'http://127.0.0.1:%d' % s.server_port
        good = [self.change(2, 'accept', '好', '好')]

        def ask(path, data=None, **heads):
            r = urllib.request.Request(home + path, None if data is None else json.dumps(
                data).encode(), {'Content-Type': 'application/json', **heads})
            try:
                with urllib.request.urlopen(r, timeout=10) as a:
                    return a.status, a.read().decode()
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.read().decode()
        self.assertEqual(ask('/save', good, Origin='http://evil.example')[0], 403)
        self.assertEqual(ask('/data', Host='evil.example')[0], 403)
        self.assertEqual(ask('/save', good, **{'Content-Type': 'text/plain'})[0], 403)
        for bad in ({}, [None], [dict(good[0], do='x')], [dict(good[0], seen=None)]):
            self.assertEqual(ask('/save', bad)[0], 400)
        self.assertFalse(os.path.exists(wording.log(self.list)))
        self.assertIn('<title>', ask('/')[1])
        code, body = ask('/save', good, Origin=home)
        self.assertEqual((code, json.loads(body)['saved']['2']['text']), (200, '好'))
        os.remove(self.list)
        self.assertEqual(ask('/data')[0], 500)

    def test_the_guides_can_be_read_by_name(self):
        a = self.chat('claude')
        a.run('join')
        self.assertIn('假翻译', a.run('rules', '多语言'))
        self.assertIn('假翻译', a.run('rules', 'Languages'))
        out = a.run('rules', '定文案')
        self.assertNotIn('{tool}', out)
        self.assertIn('forgeband/wording.py mix', out)
        for name in ('上架', 'launch'):
            self.assertIn('开发者账号', a.run('rules', name))
        for role in ('发布', '上架'):      # two chats look, neither takes the other's word
            self.assertIn('版本号、构建号、完整提交号', a.run('role', role))
        self.assertIn('有的：', a.run('rules', '没有的', code=2))

    def test_it_runs_as_the_guide_says(self):
        out = subprocess.run([sys.executable, '-B', os.path.join(REPO, 'forgeband', 'wording.py'),
                              'check', self.list], cwd=self.tmp, env=self.env, stdout=subprocess.PIPE)
        self.assertEqual((out.returncode, out.stdout.decode().strip()), (0, '清单没问题'))


if __name__ == '__main__':
    unittest.main()
