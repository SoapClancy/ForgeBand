"""Shared by the tests: a throwaway project, a clock that can be moved, and fake chats."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, REPO)
sys.dont_write_bytecode = True

START = 1800000000.0

ACME = '''
import json, os
PROVIDER = 'acme'
ACCOUNT = 'acme'
PUSH = True
FILES = os.environ.get('ACME_FILES', '')
def session(env): return env.get('ACME_CHAT')
def child(env): return bool(env.get('ACME_CHILD'))
def told(what, session):
    return any(os.path.exists(os.path.join(FILES, n)) for n in (what, what + '-' + session))
def cut(session): return told('cut', session)
def can_wake(): return os.path.isdir(FILES) and not os.environ.get('ACME_SANDBOX')
def wake_command(session, text): return ['acme', 'poke', session, text]
def wake(session, text):
    if told('refuse', session): return False, 'archived'
    if told('hang', session): __import__('time').sleep(8)
    while told('stuck', session): __import__('time').sleep(.1)
    with open(os.path.join(FILES, 'woken'), 'a') as f: f.write(session + ' ' + text + '\\n')
    return True, 'ok'
def life(session):
    path = os.path.join(FILES, session)
    return float(open(path).read()) if os.path.exists(path) else None
def turn(session):
    path = os.path.join(FILES, 'turn-' + session)
    return tuple(json.load(open(path))) if os.path.exists(path) else None
def quota(session):
    path = os.path.join(FILES, 'quota')
    return json.load(open(path)) if os.path.exists(path) else None
'''


def scratch():
    """Inside the repository when it is writable, so nothing is scattered around the disk."""
    local = os.path.join(REPO, '.local', 'test')
    try:
        os.makedirs(local, exist_ok=True)
        with tempfile.TemporaryFile(dir=local):
            return local
    except OSError:
        return None


class Case(unittest.TestCase):
    """Every test gets its own project, tool copy with one extra vendor, home and clock."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix='t-', dir=scratch()))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tool = os.path.join(self.tmp, 'tool')
        for part in ('band', 'forgeband'):
            src, dst = os.path.join(REPO, part), os.path.join(self.tool, part)
            if os.path.isdir(src):
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__'))
            else:
                os.makedirs(self.tool, exist_ok=True)
                shutil.copy2(src, dst)
        with open(os.path.join(self.tool, 'forgeband', 'adapters', 'acme.py'), 'w') as f:
            f.write(ACME)
        self.files = self.folder('acme-files')
        self.home = self.tmp      # looking for a project never goes above the home folder
        self.project = self.folder('project')
        self.clock = os.path.join(self.tmp, 'clock')
        self.at(START)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(('CLAUDE', 'CODEX', 'ANTIGRAVITY', 'ACME', 'BAND', 'GIT_'))}
        self.env.update(HOME=self.home, BAND_LOCAL=os.path.join(self.tmp, 'local'),
                        BAND_CLOCK=self.clock, BAND_CODEX=os.path.join(self.tmp, 'no-codex'),
                        BAND_PRICES=os.path.join(self.tmp, 'prices'),      # never the real pages
                        BAND_NOTICE=os.path.join(self.tmp, 'no-notice'),      # never on the screen
                        BAND_AGY=os.path.join(self.tmp, 'no-agy'),
                        ACME_FILES=self.files, GIT_CONFIG_GLOBAL='/dev/null',
                        GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')
        self.git('init', '-q', '-b', 'main')
        self.first = self.commit('one')

    def folder(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path, exist_ok=True)
        return path

    def at(self, t):
        self.t = t
        with open(self.clock + '.new', 'w') as f:
            f.write(repr(t))
        os.replace(self.clock + '.new', self.clock)

    def later(self, seconds):
        self.at(self.t + seconds)

    def git(self, *args, cwd=None):
        r = subprocess.run(['git', '-C', cwd or self.project] + list(args), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stderr.decode())      # git may also warn there
        return r.stdout.decode().strip()

    def wait_for(self, *command):
        """A program that runs until the test is over."""
        p = subprocess.Popen(command, stdout=subprocess.DEVNULL)
        self.addCleanup(stop, p)
        return p

    def commit(self, text):
        with open(os.path.join(self.project, 'code.txt'), 'a') as f:
            f.write(text + '\n')
        self.git('add', 'code.txt')
        self.git('commit', '-qm', text)
        return self.git('rev-parse', 'HEAD')

    def chat(self, name, **env):
        """A chat of a vendor whose adapter knows it: 'claude-1', 'chatgpt-1' or 'acme-1'."""
        key = {'claude': 'CLAUDE_CODE_SESSION_ID', 'chatgpt': 'CODEX_THREAD_ID',
               'gemini': 'ANTIGRAVITY_CONVERSATION_ID', 'acme': 'ACME_CHAT'}[name.split('-')[0]]
        return Chat(self, dict({key: name}, **env))

    def db(self):
        from forgeband import base
        return base.raw(os.path.join(self.project, '.forgeband', 'band.db'))

    def one(self, sql, *args):
        db = self.db()
        try:
            return db.execute(sql, args).fetchone()
        finally:
            db.close()

    def woken(self):
        path = os.path.join(self.files, 'woken')
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def tell(self, what):
        """The fake vendor's wake-ups 'refuse' or 'hang', or a turn was 'cut' off at a limit."""
        with open(os.path.join(self.files, what), 'w'):
            pass

    def app(self, chat, runs, t=None):
        """The vendor writes down that a turn of this chat began, or that it ended, at time t."""
        path = os.path.join(self.files, 'turn-' + chat.env['ACME_CHAT'])
        with open(path + '.new', 'w') as f:
            json.dump([runs, t or self.t], f)
        os.replace(path + '.new', path)

    def active(self, chat, t=None):
        """Pretend the vendor's own record of this chat changed at time t."""
        with open(os.path.join(self.files, chat.env['ACME_CHAT']), 'w') as f:
            f.write(repr(t or self.t))


class Chat:
    def __init__(self, case, env):
        self.case, self.env, self.name, self.token = case, env, None, None

    def argv(self, *args):
        out = [sys.executable, os.path.join(self.case.tool, 'band')] + [str(a) for a in args]
        return out + (['--as', self.token] if self.token else [])

    def environ(self):
        return dict(self.case.env, **self.env)

    def run(self, *args, code=0, stdin='', cwd=None):
        r = subprocess.run(self.argv(*args), env=self.environ(), cwd=cwd or self.case.project,
                           input=stdin.encode(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=60)
        out = r.stdout.decode()
        self.case.assertEqual(r.returncode, code, out)
        return out

    def join(self, *args):
        out = self.run('join', *args)
        self.name = re.search('(?:你是|You are) ([^，, ]+)', out).group(1)
        if '--as ' in re.split('规则 |Rules ', out)[0]:
            self.token = out.split('--as ', 1)[1].split('\n', 1)[0].strip()
        return self

    def start(self, *args):
        p = subprocess.Popen(self.argv(*args), env=self.environ(), cwd=self.case.project,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.case.addCleanup(p.stdout.close)
        self.case.addCleanup(stop, p)
        return p

    def watch(self):
        """Start listening and wait until the listener has reported in."""
        p = self.start('watch', '--tick', '0.05')
        until(lambda: p.poll() is not None or self.case.one(
            'SELECT count(*) FROM listeners WHERE pid = ?', p.pid)[0])
        return p


def stop(p):
    if p.poll() is None:
        p.send_signal(signal.SIGKILL)
    p.wait()


def until(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    raise AssertionError('等了 %d 秒也没发生' % seconds)


def ends(p, seconds=15):
    out, _ = p.communicate(timeout=seconds)
    return out.decode()
