import util  # noqa: F401 -- finds the package
import io,json,os,tempfile,unittest
from unittest.mock import Mock,patch
from forgeband import panel,base
class Closing(unittest.TestCase):
 def test_disconnected_reply_still_shuts_down(self):
  with tempfile.TemporaryDirectory(dir=os.path.dirname(__file__)) as d,patch.dict(os.environ,BAND_LOCAL=d,BAND_NOTICE=d):
   path=os.path.join(d,'panel.lock')
   with open(path,'a+') as lock:
    self.assertIsNone(panel.running(lock))
    lock.write('http://127.0.0.1:9/\ncode\nkey');lock.flush()
    req=object.__new__(panel.Page)
    req.server=Mock(server_port=9)
    req.path='/do'
    body=json.dumps({'do':'quit'}).encode()
    req.headers={'Host':'127.0.0.1:9','X-Band':panel.KEY,'Content-Length':str(len(body))}
    req.rfile=io.BytesIO(body)
    req.reply=Mock(side_effect=BrokenPipeError('browser closed'))
    with patch.object(panel.threading,'Thread') as thread:
     try:req.do_POST()
     except BrokenPipeError:pass
     with open(path) as saved:self.assertEqual(saved.read(),'')
     with open(path,'a+') as other:self.assertEqual(panel.running(other),['','',''])
     thread.assert_called_once_with(target=req.server.shutdown)
