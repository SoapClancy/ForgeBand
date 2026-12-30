import util  # noqa: F401 -- finds the package
import os,tempfile,unittest
from unittest.mock import patch,Mock
from forgeband import panel,base
from forgeband.adapters import _notice
class Start(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=os.path.dirname(__file__))
  self.addCleanup(self.tmp.cleanup)
  env=patch.dict(os.environ,BAND_LOCAL=self.tmp.name,BAND_NOTICE=self.tmp.name)
  env.start();self.addCleanup(env.stop)
 def test_stale_and_competing_lock(self):
  p=os.path.join(self.tmp.name,'panel.lock')
  with open(p,'w') as f:f.write('dead\nold\nsecret')
  with open(p,'a+') as first,open(p,'a+') as second:
   self.assertIsNone(panel.running(first))
   self.assertEqual(panel.running(second),['','',''])
   first.write('http://127.0.0.1:9/\ncode\nkey');first.flush()
   self.assertEqual(panel.running(second),['http://127.0.0.1:9/','code','key'])
  with open(p,'a+') as third:self.assertIsNone(panel.running(third))
 def test_failed_children_bounded(self):
  child=Mock();child.poll.return_value=1
  with patch.object(panel.subprocess,'Popen',return_value=child) as spawn,patch.object(panel.time,'sleep'),self.assertRaises(SystemExit):
   panel.start()
  self.assertEqual(spawn.call_count,3)
 def test_same_code_no_spawn(self):
  with patch.object(panel,'running',return_value=['http://127.0.0.1:9/',panel.COPY,'k']),patch.object(panel.subprocess,'Popen',side_effect=AssertionError),patch.object(panel,'say') as say:
   panel.start()
  say.assert_called_once_with('http://127.0.0.1:9/')
 def test_foreign_origin_and_missing_key(self):
  req=object.__new__(panel.Page);req.server=Mock(server_port=9)
  req.headers={'Host':'127.0.0.1:9','Origin':'https://other.example','X-Band':panel.KEY}
  req.reply=Mock();req.do_POST()
  self.assertEqual(req.reply.call_args.args[0],403)
  req.headers={'Host':'127.0.0.1:9'}
  req.do_POST();self.assertEqual(req.reply.call_args.args[0],403)
