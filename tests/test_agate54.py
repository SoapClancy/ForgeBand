from util import Case
import os
from pathlib import Path


class Edges(Case):
    def test_skipped_first(self):
        x = self.chat('gemini-1')
        x.run('join', '--role', '审查')
        x.run('rules', 2)
        self.assertIn('规则有新版', x.run('who'))

    def test_unread_between_ends(self):
        x = self.chat('claude-1', CLAUDE_PID=str(os.getpid())).join()
        y = self.chat('acme-1').join()
        x.run('inbox')
        db = self.db()
        db.execute('UPDATE agents SET wake_ok = 1')
        db.close()
        p = Path(self.tool, 'forgeband', 'cli.py')
        p.write_text(p.read_text().replace('time.sleep(0.5)', 'time.sleep(0.001)'))
        self.assertIn('你没在收信', x.run('end'))
        y.run('send', '--to', x.name, '新来的')
        self.assertIn('新来的', x.run('end'))
        self.assertNotIn('你没在收信', x.run('end'))

    def test_fresh_at_end(self):
        x = self.chat('claude-1').join()
        y = self.chat('acme-1').join()
        x.run('inbox')
        y.run('send', '--to', x.name, '收工时抵达')
        self.assertIn('收工时抵达', x.run('end'))
