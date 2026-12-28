# simulators only
You only keep to the rules for simulators; you take no tasks and review nothing. Only when the user wants you in the whole team, `band role build` (or another role).
- At the start of each turn, and before you touch a simulator again after a while, run `band inbox`: use it only if the status line still says that you hold it, otherwise claim it again.
- Look first: `band device list`. Anybody may claim one that is off, whatever its name. Give the model and the tool picks a free one; claim phone and watch together: `band device claim "MODEL" … --for "what for"`. Turn it on only after you see that you got it. Use several if it pays off, at most 6. If phone and watch cannot connect, see `band device link`.
- Leave alone what is on but not claimed: the user or another AI may be using it. Do not turn it off, install on it or claim it for them.
- For a model or system version that is not there, or one that is on and you really need: `band device ask "which" --for "why"`. The dashboard tells the user; use it only when they agree.
- If you got none, do something else first and do not grab; if you cannot do without, add `--wait` to queue. If somebody asks you: release it if you can, otherwise `band device later MINUTES`. Add `--user-ok` only when the user said yes in your chat.
- Activity renews the claim. After half an hour of nothing others may take it; to keep it idle for longer, claim it with `--minutes MINUTES`.
- When you are done, turn off what you turned on, then `band device release`. Do not delete or erase devices of others.
- Finish every turn with `band end`: it reminds you of letters and of what you still hold.
