import json
import re
import unittest
from test_panel import Panel


class Title(Panel):
    def setUp(self):
        super().setUp()
        self.open()
        self.key = re.search(r'"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)

    def raw(self, to, body='新叫法', do='name'):
        r = self.ask('/do', 'POST', json.dumps({'do': do, 'to': to, 'body': body}).encode(), X_Band=self.key)
        return r[0], json.loads(r[2])

    def name(self):
        return json.loads(self.ask()[2])['projects'][0]['name']

    def test_only_a_clear_request_names_a_project(self):
        p, was = self.project, self.name()
        for to in (None, {}, [], [{}], 'x', 5, {'agents': [1]}, {'project': p, 'agents': []},
                   {'project': p, 'agents': None}, {'project': p, 'agents': [1, 2]}, {'project': p, 'agents': 'x'},
                   {'project': p, 'agents': {'a': 1}}, {'project': p, 'agents': [99]}, {'project': p + '/'},
                   {'project': '/nowhere'}, {'project': [p]}, {'project': True}, {'project': p, 'x': 1},
                   [{'project': p}, {'project': p}], {'account': 'claude'}):
            with self.subTest(str(to)):
                code, out = self.raw(to)
                self.assertFalse(out.get('done'), out)
                self.assertEqual(self.name(), was)
                self.assertEqual(self.one('SELECT name FROM agents WHERE id = 1')[0], self.a.name)
        for body in ('x' * 25, 'a\u202eb', 'a\x00b', ['x'], 5, {'a': 1}):
            with self.subTest(repr(body)):
                self.assertFalse(self.raw({'project': p}, body)[1].get('done'))
                self.assertEqual(self.name(), was)

    def test_it_is_only_words_and_can_be_taken_back(self):
        was = self.name()
        for body, name in (('  我的\n项目 ', '我的 项目'), ('<b>&"', '<b>&"'), ('', was)):
            self.assertTrue(self.raw({'project': self.project}, body)[1].get('done'))
            self.assertEqual(self.name(), name)

    def test_an_emoji_of_several_signs(self):
        self.assertTrue(self.raw({'project': self.project}, '家 👨‍👩‍👧')[1].get('done'))


if __name__ == '__main__':
    unittest.main()
