import unittest,json
from unittest.mock import patch
from test_prices import CHATGPT,CLAUDE
from forgeband.adapters import _prices as p
from forgeband import panel,spent
class Prices(unittest.TestCase):
 def test_finite(self):
  models=p.parse('claude',CLAUDE.replace('$20 / MTok','$'+'9'*400+' / MTok'))
  with patch.object(p,'load',return_value={'claude':{'models':models,'at':1}}):
   json.dumps(panel.models(),allow_nan=False)
 def test_partial(self):
  cut=CHATGPT.rsplit('$10.00',1)[0]+'$1'
  self.assertNotIn('gpt-6-3-astra',p.parse('chatgpt',cut))
 def test_header(self):
  page=CLAUDE.replace('Output tokens','Output tokens per thousand').replace('$20 / MTok','$0.02 / KTok')
  self.assertNotIn('claude-opus-5-6',p.parse('claude',page))
 def test_unknown(self):
  with patch.object(p,'load',return_value={}):
   self.assertTrue(spent.priced({'model':'unknown'})['least'])
