"""The tool in English: nothing it says is left in Chinese, and what it says is the same."""
import ast
import datetime
import glob
import hashlib
import json
import os
import re
import unittest
from unittest import mock

from test_panel import Panel
from util import REPO, Case
from forgeband import base, panel, people

HAN = re.compile('[\u2e80-\u9fff\uff00-\uffef]')
HOLE = re.compile(r'%(?:\(\w+\))?[-+0-9.]*[a-zA-Z%]')
PACKAGE = os.path.join(REPO, 'forgeband')
# Read, never shown: what somebody may type or has in the database, with its English beside it
READ = {
    'device.py': {'(真机:(?![0-9A-F-]{24,}$)|应用:).|编译$', '[\\s"\'`‘’“”「」『』=]', '真机', '应用', '编译',
                  '真机:', '编译%d'},
    'mail.py': {'角色:', '全部'}, 'cli.py': {'一个:'}, 'quota.py': {'未知',
        r'(?:月|month):\$?(\d+(?:\.\d+)?)/\$?(\d+(?:\.\d+)?|-)(点|credits)?(?::(.+))?$',
        '(模型|model )?(\\d+)([mhd]):'
                                                           '(\\d+(?:\\.\\d+)?)%?:(.+)$'},
    'panel.py': {'：|: ', '全部', '用户', '工具', '(?<=[>"])[^<>"]*[\u3400-\u9fff][^<>"]*(?=[<"])'}, 'work.py': {'[:：]'}, 'board.py': {'⺀'},
    'view.py': {'(?m)^(?=(信|Letter) *\\d+ *[｜|])'}, 'wording.py': {'不改', '〔[^〕]*〕'}}


def chinese(path):
    """[(line, text, whether it goes through tr())] of the code of a file, without its comments."""
    with open(path, encoding='utf-8') as f:
        nodes = list(ast.walk(ast.parse(f.read())))
    about = {id(n.body[0].value) for n in nodes if isinstance(n, (
        ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    told = {id(x) for n in nodes if isinstance(n, ast.Call) and getattr(
        n.func, 'id', getattr(n.func, 'attr', '')) in ('tr', 'begins') for a in n.args for x in ast.walk(a)}
    inside = {id(x) for f in nodes if isinstance(f, ast.FunctionDef) for x in ast.walk(f)}
    return [(n.lineno, n.value, id(n) in told or id(n) not in inside and None) for n in nodes
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and HAN.search(n.value)
            and id(n) not in about and 'CREATE TABLE' not in n.value]


def spoken():
    """{file: every sentence it may say}. Outside of functions tr() comes when it is used."""
    return {os.path.basename(path): [x for _, x, told in chinese(path) if told or (
        x not in READ.get(os.path.basename(path), ()))] for path in glob.glob(os.path.join(
            PACKAGE, '*.py')) + glob.glob(os.path.join(PACKAGE, 'adapters', '*.py'))}


def shown():
    """The same of the page: T("…"), T`…` with its holes as {0}, and what stands outside the script."""
    with open(os.path.join(PACKAGE, 'panel.html'), encoding='utf-8') as f:
        body, script = f.read().split('"use strict";\nconst $')
    out = [m.strip() for m in re.findall('(?<=[>"])[^<>"]*[\u3400-\u9fff][^<>"]*(?=[<"])', body)]
    out += [json.loads(m) for m in re.findall(r'\bT\(("(?:[^"\\]|\\.)*")\)', script)]
    for m in re.finditer(r'\bT`', script):
        at, text, n = m.end(), '', 0
        while script[at] != '`':
            if script[at:at + 2] == '${':
                at, text, n = hole(script, at + 2), text + '{%d}' % n, n + 1
            else:
                at, text = at + 1, text + script[at]
        out.append(text)
    return out


def hole(script, at):
    deep = 0
    while script[at] != '}' or deep:
        if script[at] == '`':
            at += 1
            while script[at] != '`':
                at = hole(script, at + 2) if script[at:at + 2] == '${' else at + 1
        deep += {'{': 1, '}': -1}.get(script[at], 0)
        at += 1
    return at + 1


def words(name):
    with open(os.path.join(PACKAGE, 'en', name), encoding='utf-8') as f:
        return json.load(f)


class Words(unittest.TestCase):
    def test_everything_it_says_is_there_in_english(self):
        said = {x for some in spoken().values() for x in some} | set(
            re.findall(r"RAISE\(ABORT, '(.*?)'\)", base.TABLES))
        self.pairs(said, words('words.json'), HOLE.findall)

    def test_and_everything_on_the_page(self):
        page, tool = words('page.json'), words('words.json')
        self.pairs(set(shown()), page, lambda x: sorted(re.findall(r'\{\d\}', x)))      # {0|s}: a plural
        for k in ('已关闭', '一般', '还没人审', '，'):      # the page looks for them in what it gets
            self.assertEqual(page[k], tool[k])

    def pairs(self, chinese, english, holes):
        self.assertEqual((sorted(chinese - set(english)), sorted(set(english) - chinese)), ([], []))
        for k, v in english.items():
            self.assertFalse(HAN.search(v), v)
            self.assertEqual((holes(k), k.count('\n')), (holes(v), v.count('\n')), k)

    def test_nothing_is_said_in_chinese_only(self):
        """It would stay so for who reads English, as it does not go through tr()."""
        for path in glob.glob(os.path.join(PACKAGE, '*.py')):
            self.assertEqual([(path, line, x) for line, x, told in chinese(path) if told is False
                              and x not in READ.get(os.path.basename(path), ())], [])

    def test_the_longer_texts_say_the_same(self):
        """The same templates with the same blanks, the same commands, the same roles."""
        both = []
        for tongue in base.LANGUAGES:
            with mock.patch.object(base, 'language', lambda: tongue):
                p = panel.prompts()
            both.append(([[(t['how'], sorted(re.findall(r'{\w+}|--(?:new|takeover|here)', t['text'])))
                           for t in g['texts']] for g in p['groups']],
                         [[re.sub(' (编号|NUMBER)$', '', n) for n, _ in g['lines']]
                          for g in p['commands']],
                         [cells for *_, cells in p['models']['rows']], len(p['models']['notes']),
                         sorted(people.role_cards(tongue))))
        self.assertEqual(*both)
        for tongue in base.LANGUAGES:
            for key, (title, _) in people.role_cards(tongue).items():
                self.assertEqual(people.role_key(title.upper()), key)
        for path in glob.glob(os.path.join(PACKAGE, 'en', '**', '*.md'), recursive=True):
            self.assertFalse(HAN.search(re.sub('[〔〕]', '', base.read(path))), path)      # marks, not words

    def test_a_change_to_one_is_a_change_to_the_other(self):
        """If this fails: carry what you changed over to the other language, then put in the new
        numbers. The rules have a test of their own."""
        some = [[os.path.join(PACKAGE, *x, n) for n in ('prompts.md', 'commands.md', 'models.md',
                                                 'watch-link.md')]
                + [y for z in ('roles', 'guides') for y in sorted(
                    glob.glob(os.path.join(PACKAGE, *x, z, '*.md')))]
                + [os.path.join(REPO, 'skill', *x, 'SKILL.md')] for x in ([], ['en'])]
        self.assertEqual([hashlib.sha256(''.join(map(base.read, x)).encode()).hexdigest()[:12]
                          for x in some], ['2d91a325f81b', 'bdc17b599a59'])


class English(Case):
    """Two chats go all the way, from joining to closing, and what the tool says is English."""

    def setUp(self):
        super().setUp()
        self.speak('en')
        self.heard = []

    def speak(self, tongue):
        os.makedirs(self.env['BAND_LOCAL'], exist_ok=True)
        with open(os.path.join(self.env['BAND_LOCAL'], 'settings.json'), 'w') as f:
            json.dump({'language': tongue}, f)

    def say(self, chat, *args, **how):
        out = chat.run(*args, **how)
        self.assertEqual(HAN.findall(out), [], out)
        return out

    def test_what_the_user_reads_when_it_fails_three_times(self):
        a, b = self.chat('claude-1').join(), self.chat('claude-2').join()
        self.say(a, 'task', 'add', 'Sort')
        self.say(a, 'task', 'claim', 1)
        for n in '123':
            v = self.commit(n)
            self.say(a, 'inbox')
            self.say(a, 'deliver', 1, '--commit', v)
            out = self.say(b, 'review', 1, '--commit', v, '--change', '--issue', 'block: Empty lists fail')
        begin = re.search(r'begin with "([^"]+)" or "([^"]+)"', out).groups()
        for head in begin:      # word for word, or the page would not know it
            self.say(a, 'task', 'note', 1, head + ' it fails on empty lists')
            self.assertIn(head + ' it fails on empty lists', self.say(a, 'state'))

    def test_from_joining_to_closing(self):
        a, b = self.chat('claude-1').join('--role', 'build'), self.chat('acme-1').join('--role', 'Review')
        self.assertIn('At the start of each turn', self.say(a, 'join'))
        self.say(a, 'task', 'add', 'Sort the list', '--body', 'by date', '--risk', 'normal')
        self.say(a, 'task', 'claim', 1)
        self.say(a, 'task', 'note', 1, 'Plan: one function')
        self.say(a, 'send', '--to', b.name, 'Can you start?')
        letter = int(re.search(r'Letter (\d+)[^\n]*\nCan you', self.say(b, 'inbox')).group(1))
        self.say(b, 'send', '--re', letter, 'Yes')
        self.assertIn('Yes', self.say(a, 'inbox'))
        self.say(a, 'end')
        one = self.commit('two')
        self.say(a, 'deliver', 1, '--commit', one, '--note', '-', stdin='Sorted.\n')
        self.assertIn('Sorted.', self.say(b, 'inbox'))
        self.assertIn('#1', self.say(b, 'review', 1, '--commit', one, '--change', '--issue', 'block: Empty lists fail'))
        self.assertIn('changes requested', self.say(a, 'inbox'))
        self.assertIn('Empty lists fail', self.say(a, 'task', 'show', 1))
        two = self.commit('three')
        self.say(a, 'item', 'fixed', 1, two)
        self.say(a, 'deliver', 1, '--commit', two, '--note', 'Fixed.')
        self.say(b, 'review', 1, '--commit', two, '--ok', '--close', 1)
        self.say(a, 'inbox')
        for x in ('state', 'who', 'rules', 'pause', 'state', 'task next', 'resume', 'task list', 'item list',
                  'board list', 'task show 1', 'item show 1'):
            self.say(a, *x.split(), code=2 * (x == 'task next'))
        self.say(a, 'usage', '5h:90:' + self.clock_in(3600))
        self.say(a, 'item', 'add', 'decision', 'Sort by date', '--user')
        self.say(a, 'item', 'add', 'todo', 'Sort by name', '--task', 1)
        self.assertIn('#3', self.say(a, 'task', 'show', 1))
        self.say(a, 'board', 'say', 'It works')
        self.say(b, 'board', 'vote', 1)
        self.say(a, 'task', 'close', 1, 'Sorted by date')
        for bad in ('task claim 99', 'send --to nobody hello', 'item close 9', 'role king', 'usage x'):
            self.say(a, *bad.split(), code=2)
        for h in ('task add', 'device claim', 'send', ''):
            self.say(a, *h.split(), '-h')
        self.say(b, 'leave', 'All read')

    def clock_in(self, seconds):
        return datetime.datetime.fromtimestamp(self.t + seconds, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def test_what_was_written_in_the_other_language_still_works(self):
        """The user may switch at any time: a handover, a role and its letters are still found."""
        for first, then in (('zh', 'en'), ('en', 'zh')):
            with self.subTest(first=first):
                self.speak(first)
                old = self.chat('claude-old-' + first).join('--role', 'build')
                other = self.chat('acme-' + first).join('--role', 'review')
                other.run('send', '--to', old.name, '--', 'hello')
                n = self.one('SELECT MAX(id) FROM tasks')[0] or 0
                old.run('task', 'add', 'T')
                old.run('task', 'claim', n + 1)
                old.run('leave', 'half done')
                self.speak(then)
                new = self.chat('claude-new-' + first)
                self.assertIn('half done', new.run('join', '--takeover', old.name))
                self.assertIn('T', new.run('state'))
                new.run('role', '审查' if then == 'zh' else 'review')


class OnThePage(Panel):
    def test_language_and_zone_change_at_once(self):
        """Without a restart, on every page that is open: each loads itself again, but only once."""
        self.open()

        def choose(name, value):
            key = re.search('"X-Band": "([^"]+)"', self.ask('/')[2]).group(1)
            return json.loads(self.ask('/do', 'POST', json.dumps({'do': 'choose', 'to': {
                'name': name, 'value': value}}).encode(), X_Band=key)[2])

        seen = []
        for name, value in ((None, None), ('language', 'en'), ('zone', 'Asia/Tokyo'), ('zone', ''),
                            ('language', 'zh')):
            if name:
                choose(name, value)
            status, r, page = self.ask('/')
            mark = re.search('get\\("X-Run"\\) === "([^"]*)"', page).group(1)
            self.assertEqual(self.ask()[1].getheader('X-Run'), mark)      # as a browser reads it
            self.assertEqual('data-zone="Asia/Tokyo"' in page, value == 'Asia/Tokyo')
            self.assertEqual('lang="en"' in page, 'Simulators' in page.split('"use strict"')[0])
            seen.append((mark, 'lang="en"' in page))
        self.assertEqual([x for _, x in seen], [False, True, True, True, False])
        self.assertEqual([len({m for m, _ in seen}), seen[0], seen[1]], [3, seen[4], seen[3]])
        self.assertIn('没有「Mars/Base」', choose('zone', 'Mars/Base')['error'])
        self.assertIn('error', choose('color', 'red'))


for name in [n for n in dir(Panel) if n.startswith('test_')]:
    setattr(OnThePage, name, None)
