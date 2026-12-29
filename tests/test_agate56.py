import test_own_fixes as old
from unittest.mock import patch
from forgeband import panel, base


class Edges(old.OwnFixes):
    def test_no_review(self):
        self.a.run('task','add','查资料','--risk','低')
        self.a.run('task','claim',1)
        i=self.note(self.a,'待办','补说明','--task',1)
        self.a.run('item','fixed',i,'补了')
        self.a.run('deliver',1)
        self.a.run('task','close',1,'完成')
        self.assertEqual(self.states(i),['fixed'])

    def test_reclaim(self):
        a,b=self.begin('甲'),self.begin('乙')
        i=self.note(self.a,'待办','修甲')
        self.a.run('item','fixed',i,'已修','--task',a)
        self.later(10)
        self.a.run('task','release',a,'稍后接着做')
        self.a.run('task','claim',a)
        self.end(b)
        self.assertEqual(self.states(i),['fixed'])

    def test_lookup(self):
        title='<b> " & 测试'
        i=self.note(self.a,'待办',title)
        with patch.dict('os.environ',self.env,clear=True):
            self.assertEqual(panel.look(self.project,item=i)['title'],title)
            self.assertIsNone(panel.look(self.project,item=77))
            with self.assertRaises(base.Stop):
                panel.look(self.tmp,item=i)


for n in dir(old.OwnFixes):
    if n.startswith('test_'):
        setattr(Edges,n,None)
