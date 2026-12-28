"""The board is shared by all projects, and some still run an older version of this tool."""
import contextlib
import os
import sqlite3
import unittest

import test_board


class Part(test_board.Board):
    def test_an_older_tool_can_still_read_the_board(self):
        """Up to 0.6.9 `board list` ends with a KeyError at a state it does not know."""
        self.x.run('board', 'say', '希望有清单可以勾')
        self.show()
        self.rule(1, '只做清单', 'part')
        self.assertEqual(self.board()[0]['state'], 'part')
        with contextlib.closing(sqlite3.connect(os.path.join(
                self.project, '.local', 'machine.db'))) as db:
            self.assertIn(db.execute('SELECT state FROM remarks').fetchone()[0],
                          ('open', 'yes', 'no', 'done'))


for name in dir(test_board.Board):
    if name.startswith('test_'):
        setattr(Part, name, None)
del test_board
if __name__ == '__main__':
    unittest.main()
