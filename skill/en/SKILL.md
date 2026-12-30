---
name: forgeband
description: Several AI chats (Claude, ChatGPT or others) work together in one project, sharing out tasks, reviewing each other, exchanging letters and going on when the quota is back; or they only share simulators. Use it when the user says ForgeBand, band, let several AIs work together, join the team, or take over from another chat.
metadata:
  version: "0.7.2"
---

# ForgeBand 0.7.2

The tool prints the rules and where things stand; they are not repeated here.

1. In the project folder run `{band} join`.
2. The first line says who you are. If it is wrong or you were not recognised, run `{band} join --new VENDOR` (yours, in lower case) and add the `--as …` it gives you to every command.
3. Follow the rules it prints. If the user named no role, pick one that fits what they asked for: `{band} role build`.

- The user only wants the simulators: in step 1 run `{band} join --role sims`, do only what it prints and take no other role.
- You cannot see all the rules, for example because the chat was compacted: `{band} rules`.
- The command is not found: your sandbox cannot see it, so ask to run the same command outside the sandbox.
- It says that it cannot write: ask the user to open a new chat in the project folder it names. Do not set it up anywhere else.
- You are a subagent of another chat: only look at `{band} state` and run nothing else.
- The project has an old ForgeDuet mailbox (`.forgeduet/` or `docs/forgeduet/`): finish what is open there. When the user says to move, `{band} item add` every open issue, to-do and decision of the user, one by one, with the file it came from. Only read the old files.
- The user is only asking and did not tell you to join: `{band} state` looks without joining.
- This skill does not mean that the user agrees to a push, a merge, an installation or spending money.
