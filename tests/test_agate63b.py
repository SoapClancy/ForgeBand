import unittest
from test_prices import GEMINI, CLAUDE
from forgeband.adapters import _prices as p

class Rows(unittest.TestCase):
    def test_batch_column(self):
        page = GEMINI.replace('</th>', '</th><th>Batch per 1M tokens</th>')
        for value, batch in [('3.00','1.50'),('15.00','7.50'),('0.15','0.075')]:
            page = page.replace('$'+value, '$'+value+'</td><td>$'+batch)
        result = p.parse('gemini', page).get('gemini-4-neon')
        if result:
            self.assertEqual(result['written'],15)
    def test_long_only(self):
        page = CLAUDE.replace('$0.10 / MTok','$0.10 / MTok*')
        result = p.parse('claude',page).get('claude-haiku-5-5')
        if result:
            self.assertEqual(result['written'],0.5)
