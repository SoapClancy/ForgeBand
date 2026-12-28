import io
import os
import json
from types import SimpleNamespace
from unittest.mock import patch
import test_follows as old
from forgeband import panel


class Checks(old.Follows):
    def post(self, what, n):
        data = json.dumps(dict(do=what, to=dict(project=self.project, item=n), body='反馈')).encode()
        req = SimpleNamespace(path='/do', allowed=lambda: True, rfile=io.BytesIO(data),
                              headers={'X-Band':panel.KEY, 'Content-Length':str(len(data))},
                              reply=lambda status, body: (status, body))
        with patch.dict(os.environ, self.env, clear=True):
            return panel.Page.do_POST(req)

    def test_boolean(self):
        i = self.note('用户待办', '待办', None, '--user')
        self.a.run('item', 'fixed', i, '完成')
        self.post('done', True)
        self.assertEqual(self.states(i), ['fixed'])

    def test_reviewers_issue(self):
        i = self.note('一般：未通过', '问题', self.b)
        self.a.run('item', 'fixed', i, '完成')
        self.post('done', i)
        self.assertEqual(self.states(i), ['fixed'])

    def test_back(self):
        i = self.note('用户待办', '待办', None, '--user')
        self.link(self.begin('工作'), i)
        self.a.run('item', 'fixed', i, '完成')
        self.assertEqual(self.post('undone', i)[1]['bad'], [])
        self.assertEqual(self.one('SELECT '+panel.work.RUNS+' FROM items WHERE id=?', i)[0], 0)


for method in dir(old.Follows):
    if method.startswith('test_'):
        setattr(Checks,method,None)
