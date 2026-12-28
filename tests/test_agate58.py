import test_spent as old
from forgeband import spent


class Edges(old.Spent):
    def test_claimed_three_times(self):
        self.begin()
        self.write('claude-1', old.said(0), *[old.answer(t, 1, 1) for t in range(10, 151, 10)])
        for t in (30, 90):
            self.at(old.START + t)
            self.a.run('task', 'release', 1, '先交出')
            self.at(old.START + t + 30)
            self.a.run('task', 'claim', 1)
        self.at(old.START + 150)
        self.assertEqual(self.took()[0][3], 9)

    def test_token_type(self):
        g = self.chat('gemini-1').join()
        self.begin(who=g)
        self.write('transcript', dict(type='PLANNER_RESPONSE', status='DONE',
                   created_at=old.iso(old.START + 2), model='gemini-4-high', input_tokens='5'),
                   folder='.gemini/antigravity/brain/gemini-1/.system_generated/logs')
        self.at(old.START + 4)
        self.took()

    def test_late_log(self):
        self.begin()
        self.end(1, 40)
        self.at(old.START + 110)
        spent.keep(self.project)
        self.write('claude-1', old.said(0), old.answer(30, 5, 1))
        self.at(old.START + 300)
        spent.keep(self.project)
        self.assertEqual(self.took(), [('opus-5-6', 'xhigh', 30, 5, 1, 0)])

    def test_unrelated_row(self):
        g = self.chat('gemini-1').join()
        self.begin(who=g)
        self.write('transcript', dict(type='PLANNER_RESPONSE', status='DONE',
                   created_at=old.iso(old.START + 2), model='gemini-4-high', input_tokens=5),
                   {}, folder='.gemini/antigravity/brain/gemini-1/.system_generated/logs')
        self.at(old.START + 4)
        self.assertEqual(self.took(), [('gemini-4', 'high', 0, 5, 0, 0)])


for name in dir(old.Spent):
    if name.startswith('test_'):
        setattr(Edges,name,None)
