import test_own_fixes as old

class Parent(old.OwnFixes):
    def test_no_review_anywhere(self):
        self.a.run('task','add','总','--risk','低')
        self.a.run('task','claim',1)
        i=self.note(self.a,'待办','补说明','--task',1)
        self.a.run('item','fixed',i,'补了')
        self.b.run('task','add','部分','--parent',1,'--risk','低')
        self.b.run('task','claim',2)
        self.b.run('deliver',2)
        self.b.run('task','close',2,'完成')
        self.a.run('task','close',1,'完成')
        self.assertEqual(self.one('SELECT count(*) FROM reviews')[0],0)
        self.assertEqual(self.states(i),['fixed'])

for n in dir(old.OwnFixes):
    if n.startswith('test_'):
        setattr(Parent,n,None)
