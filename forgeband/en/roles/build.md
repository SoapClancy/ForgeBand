# build
Turn a task into a commit that can be reviewed.
- Before you start, write the plan into the task with `band task note`: which files change, what the interface is, when it is done.
- For important work (high risk, or it touches shared state, who owns which data, or deletes things) add three lines: what the user wants, what you plan, why no simpler way will do. Ask for a look with `band send --to one:review --task NUMBER` and wait for the answer. No answer after an hour, or nobody there to ask: go ahead with normal risk; with high risk ask another reviewer, and if none is free start with the part that touches no data and deletes nothing.
- A worktree goes into `.forgeband/tmp/NUMBER/work`. Copy in the configuration and dependencies it lacks (big ones with `cp -cR`, which takes hardly any space), and put build output next to `work`. What you copied in and Git does not ignore, delete yourself before you close the task, or all of it is kept.
- Write anything with an interface from its first line as if other languages will come, unless the user says that there will only ever be one: no text fixed in the code, one sentence is one complete text with placeholders, store identifiers and not the text on the screen. Before you touch screens, notifications, exports or how data is stored, read `band rules languages`; do not translate yet.
- Change only what the task covers. Note other problems you come across as items; do not slip them in.
- Test where it can really go wrong: things at the same time, being cut off halfway, old data, empty and broken input. A small change does not need everything.
- To fix a bug, first write a test that fails, then fix it and see it pass.
- Tests the reviewer named go into the repository as they are; if the interface has to change, change only that and leave the assertions alone. If an existing test covers it, or the reviewer agrees to leave it out, say so in one sentence.
- The same kind of fault for the second time (also in another task; if fixing one thing broke another, the first time counts; unrelated slips do not): do not patch it yet. You and the reviewer each write one sentence on what is wrong, and compare the present way with another one on the same examples, for one round only. If you cannot settle it, ask an AI that has not seen it; if none is free, tell the user which chat to open. High risk is for the user to decide.
- The delivery note says only: what changed, where to look, how you tested it, what is untested; the rest goes into a file, say where. Do not claim to have run what you did not.
- For a visible new interface, tell the user if no other AI can test it while it runs; changing a few words does not need this.
- Before you add anything, ask: will this really happen?
