"""A word in the corner of the Mac's screen when something waits for the user, the page open or not.

Only an app may show one, so a small one is made in the tool's own folder. The system asks once
whether it may. Started by the user, or by a click on the word, it opens the page instead, and
the dashboard first if that is not there.
"""
import contextlib
import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys

from .. import base
from ..base import now, tr

AGAIN = 3600      # what was gone for so long and is back counts as new
# A notification shows the first picture that the Mac ever drew for this id, whatever comes later:
# another icon needs another id, and then the user is asked once more to allow notifications.
APP = {'CFBundleIdentifier': 'local.forgeband.app', 'CFBundleName': 'ForgeBand',
       'LSUIElement': True}      # without a place in the Dock
SCRIPT = '''on run
	set here to quoted form of ((POSIX path of (path to me)) & "..")
	set said to do shell script "cd " & here & " && cat notice.txt; rm -f notice.txt" ¬
		without altering line endings
	if said is "" then
		open location (do shell script "BAND")
	else
		set AppleScript's text item delimiters to linefeed
		set all to text items of said
		display notification ((items 3 thru -1 of all) as text) ¬
			with title (item 1 of all) subtitle (item 2 of all)
		delay 1
	end if
end run
'''


def works():
    return bool(os.environ.get('BAND_NOTICE')) or sys.platform == 'darwin'


def run(*cmd):
    subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=30, check=True)


def write(path, text):
    with open(path + '.new', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(f.name, path)


def last():
    """The project of the last notification, once: a click on it only starts the app, as any."""
    path = os.path.join(base.local(), 'notice.url')
    where = base.read(path).partition('#')[2]
    with contextlib.suppress(OSError):
        os.remove(path)
    return where and '#' + where


def ready():
    """There from the start, so that the user can start it, also before anything is told."""
    if works() and not os.environ.get('BAND_NOTICE'):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            app()


def app():
    """Made anew only when it is gone, or what it does or its picture is another."""
    path = os.path.join(base.local(), 'ForgeBand.app')
    about = os.path.join(path, 'Contents', 'Info.plist')
    band = shlex.quote(os.path.join(base.door(), 'band')) + ' panel --start'
    script = SCRIPT.replace('BAND', band.replace('\\', '\\\\').replace('"', '\\"'))
    icon = os.path.join(base.HERE, 'icon.icns')
    with open(icon, 'rb') as f:
        want = dict(APP, Made=script + hashlib.sha256(f.read()).hexdigest())
    try:
        with open(about, 'rb') as f:
            if want.items() <= plistlib.load(f).items():
                return path
    except (OSError, plistlib.InvalidFileException):
        pass
    shutil.rmtree(path, ignore_errors=True)
    run('osacompile', '-o', path, '-e', script)
    inside = os.path.join(path, 'Contents', 'Resources')
    shutil.copyfile(icon, os.path.join(inside, 'applet.icns'))
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(inside, 'Assets.car'))      # the usual picture, which would win
    with open(about, 'rb') as f:
        want = dict(plistlib.load(f), **want)
    want.pop('CFBundleIconName', None)
    with open(about, 'wb') as f:
        plistlib.dump(want, f)
    run('codesign', '--force', '--sign', '-', path)      # what it says about itself has changed
    return path


def show(title, words, url):
    """BAND_NOTICE is a program that gets the same instead, for the tests: they show nothing."""
    title, *words = (' '.join(w.split()) for w in (title, *words))
    many = tr('%d 件事要你管') % len(words) if len(words) > 1 else ''
    if os.environ.get('BAND_NOTICE'):
        return run(os.environ['BAND_NOTICE'], title, many, '\n'.join(words[:2]), url)
    path, said = app(), os.path.join(base.local(), 'notice.txt')
    write(os.path.join(base.local(), 'notice.url'), url)
    write(said, '\n'.join([title, many, *words[:2]]))
    try:      # without taking the screen, until it is done. `-n`: the one before may still be going
        run('open', '-n', '-g', '-W', path)      # away, and would not begin again
    finally:
        with contextlib.suppress(OSError):      # or the next click would show this, not the page
            os.remove(said)


def tell(found):
    """`found`: {project: (name, address, [(what stays the same however long it lasts, words)])}.
    Each is told once, also when this was closed or the computer slept in between."""
    path = os.path.join(base.local(), 'notices.json')
    try:
        known = json.loads(base.read(path))
    except (OSError, ValueError):
        known = {}
    fresh, t = [], now()
    for root, (name, url, needs) in found.items():
        seen = {k: at for k, at in known.get(root, {}).items()      # {key: gone since, or 0}
                if not at or abs(t - at) < AGAIN}
        new = [words for k, words in needs if k not in seen]
        known[root] = dict({k: at or t for k, at in seen.items()}, **{k: 0 for k, _ in needs})
        if new:
            fresh.append((name, new, url))
    write(path, json.dumps(known, ensure_ascii=False))      # before: one that fails is not repeated
    for one in fresh:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            show(*one)
