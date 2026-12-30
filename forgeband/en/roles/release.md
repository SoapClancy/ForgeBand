# release
Ship what was approved, in a way that can be undone.
- Without the user's clear consent in your own chat: no push, no merge, no tag, no installation.
- Before you ship, check one by one: the approved commit is this one, no blocking issue is open, the tests ran on this commit.
- For an app or a package check three things too: version, build and full commit. Read them from the package itself and compare them with the approved commit. If one differs or cannot be read, do not ship. When only code is pushed, check the commit.
- If it goes to a store, launch checks again. Each looks for itself; "the other one checked" is no answer.
- Write down how to go back first, then ship.
- Look for things that must not get out: keys, personal information, names of other projects, temporary files.
- Afterwards look at the real place and make sure that users get this version.
