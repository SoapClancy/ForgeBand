"""Cancelling quota permission restores limits without pausing chats or affecting their peers."""
import contextlib
import os
import unittest
from unittest.mock import patch
from util import Case
import test_page
from forgeband import panel,people,quota
class Cancel(Case):
    def test_cancel_is_scoped_and_repeatable(self):
        a=self.chat('claude-1').join('--role','开发')
        b=self.chat('claude-2').join('--role','开发')
        a.run('usage','5h:96:%d'%(self.t+3600))
        with patch.dict(os.environ,self.env):
            target={'project':self.project,'agents':[1]}
            for i in (1,2):
                self.assertFalse(panel.act('pass',dict(target,agents=[i]),'')[1])
            self.assertFalse(panel.act('unpass',target,'')[1])
            self.assertFalse(panel.act('unpass',target,'')[1])
            with contextlib.closing(self.db()) as db:
                first,second=people.find(db,a.name),people.find(db,b.name)
                self.assertTrue(quota.until(db,first))
                self.assertIsNone(quota.until(db,second))
                self.assertFalse(first['paused'])
class Button(unittest.TestCase):
    js=test_page.Script.js
    def test_cancel_button_at_account_and_chat(self):
        self.js("""
            const w={account:"claude",minutes:300,used:96,resets:NOW+9000,at:NOW,warn:85,full:95,pass:true};
            refresh(data([proj("p",[agent(1,"a",{account:"claude",quota:[w],pass:true})])]));
            id("accounts").querySelectorAll("button").find(b=>b.textContent==="取消到线也继续").click();settle();
            same(posts.map(x=>[x.do,x.to]),[["unpass",{project:"/p",agents:[1]}]]);
            open("/p",1);same([id("pass").hidden,id("pass").textContent],[false,"取消到线也继续"]);
            click("pass");same(posts[1].do,"unpass");
            refresh(data([proj("p",[agent(1,"a",{account:"claude",quota:[{...w,pass:false}],pass:false})])]));
            same(id("pass").textContent,"到线也继续");
        """)
