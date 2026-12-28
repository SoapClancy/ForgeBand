from util import Case


class Stop(Case):
    def test_no_next_when_paused(self):
        a = self.chat('claude-1').join()
        a.run('task', 'add', '未领')
        a.run('pause')
        self.assertNotIn('band task next', a.run('end'))
