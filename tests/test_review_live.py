from types import SimpleNamespace
from unittest.mock import patch
import test_live_state      # first: it knows where the tool is
from forgeband import cli
from forgeband import mail,people,base

class Race(test_live_state.Live):
    def test_pause_before_finish(self):
        with self.db() as db, self.db() as panel:
            me=people.team(db)[1]
            with base.tx(panel):
                mail.post(panel,None,[2],'user','稍后处理')
                mail.pause(panel,[2])
            cli.c_end(db,SimpleNamespace(me=me))
            self.assertEqual(mail.unread(db,2),1)

    def test_leave_before_claim(self):
        self.x.run('end')
        with self.db() as db, patch.object(mail,'reachable',return_value=True):
            with base.tx(db):
                mail.post(db,None,[2],'user','交给接替者')
            target=people.team(db)[1]
            self.assertTrue(mail.due(db,target))
            self.x.run('leave','交班')
            self.assertIsNotNone(self.one('select left_at from agents where id=2')[0])
            self.assertFalse(mail._claim(db,target,1))


class Stop(test_live_state.Live):
    def test_stop_end(self):
        self.x.run('usage','5h:95:%d'%(self.t+3600),'--stop','接着画')
        self.assertIn('收工了', self.x.run('end'))
        self.assertIs(self.state()[0],False)
        self.later(4000)
        self.assertIn('接着画',self.x.run('inbox'))


class Extra(test_live_state.Live):
    def test_pause_resume(self):
        with self.db() as db, self.db() as panel:
            before=people.team(db)[1]
            with base.tx(panel):
                n=mail.post(panel,None,[2],'user','稍后')
                mail.pause(panel,[2])
            paused=people.team(db)[1]
            self.assertTrue(mail.finish(db,before))
            self.assertFalse(mail._claim(db,before,1))
            with base.tx(panel):
                mail.resume(panel,[2])
            self.assertFalse(mail.finish(db,paused))
            self.assertEqual([m['id'] for m in mail.inbox(db,2)[1]].count(n),1)
            self.assertFalse(mail.inbox(db,2)[1])
