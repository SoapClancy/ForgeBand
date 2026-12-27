"""What the reviewer sent about 066371c, as it was written."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from util import Case
from forgeband import base, mail, panel, people
from forgeband.device import runs


class Both(unittest.TestCase):
    def test_a_simulator_and_a_phone_in_one_command(self):
        u = {'thing': '真机:iPhone', 'name': 'iPhone'}
        sim = 'xcodebuild test -destination platform=iOS Simulator,name=iPhone 17'
        assert not runs(u, sim, [])
        real = ' -destination platform=iOS,name=iPhone'
        assert runs(u, 'xcodebuild test' + real, [])
        assert runs(u, sim + real, [])


class Partly(Case):
    def test_partial(self):
        self.chat('claude-1').join()
        self.chat('claude-2').join()
        with self.db() as db:
            mail.pause(db, [1])
            mail.pause(db)
            mail.resume(db, [2])
            self.assertTrue(mail.paused(db, people.team(db)[0]))
            mail.resume(db, alone=False)
            self.assertTrue(mail.paused(db, people.team(db)[0]))


class Names(Case):
    def setUp(self):
        super().setUp()
        self.a = self.chat('claude-1').join()
        self.b = self.chat('claude-2').join()
        self.c = self.chat('claude-3').join()
        self.db1 = self.db()
        self.addCleanup(self.db1.close)

    def rename(self, i, name):
        with patch.dict('os.environ', self.env), base.tx(self.db1):
            panel.rename(self.db1, people.team(self.db1)[i - 1], name)

    def test_role(self):
        with self.assertRaises(base.Stop):
            self.rename(1, '审查')

    def test_left(self):
        self.rename(1, '青山')
        self.rename(2, '青山-助手')
        self.a.run('leave', '结束')
        with self.assertRaises(base.Stop):
            mail.recipients(self.db1, 3, '青山')

    def test_reply(self):
        with base.tx(self.db1):
            n = mail.post(self.db1, None, [1], 'user', '<b>问</b>')
        self.a.run('inbox')
        self.a.run('send', '--re', n, '只给用户')
        self.assertEqual(self.one('select count(*) from letters join messages on message=id'
                                  ' where reply_to=?', n)[0], 0)
        self.assertFalse(panel.talk(self.db1, people.team(self.db1)[1]))

    def test_headers(self):
        p = object.__new__(panel.Page)
        p.server = SimpleNamespace(server_port=4567)
        p.headers = {'Host': 'localhost:4567'}
        p.reply = lambda status, body: status
        self.assertEqual(p.do_POST(), 403)
        p.headers['Origin'] = 'https://example.org'
        self.assertFalse(p.allowed())
        p.headers = {'Host': 'example.org:4567'}
        self.assertFalse(p.allowed())
        p.headers = {'Host': 'localhost:4567'}
        p.path = '/look?agent=abc'
        self.assertEqual(p.do_GET(), 400)
        with patch.object(base, 'projects', return_value=([self.project], None)):
            p.path = '/look?project=other&agent=1'
            self.assertEqual(p.do_GET(), 400)


if __name__ == '__main__':
    unittest.main()
