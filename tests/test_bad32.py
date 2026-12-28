import contextlib
import io
import os
from unittest.mock import patch
from util import Case
from forgeband import cli, panel


class Broken(Case):
    def test_bad_project(self):
        box = os.path.join(self.project, '.forgeband')
        os.mkdir(box)
        with open(os.path.join(box, 'band.db'), 'wb') as f:
            f.write(b'bad database' * 50)
        out = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), patch.object(panel, 'serve'), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            cli.main(['-C', self.project, 'panel'])
        self.assertIn(self.project, out.getvalue())
