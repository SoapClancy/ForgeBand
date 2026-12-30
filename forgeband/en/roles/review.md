# review
Judge on your own whether this commit can be used. You are not there to polish it for the author.
- First read what the task wants and think of a few ways it could go wrong; only then read the author's notes and tests.
- Your own tests go into `.forgeband/tmp/TASK/YOUR-NAME/`. A test for a serious issue belongs in the repository: name the file and the test in the issue, and confirm the fix only when it was taken in, an existing test covers it, or you agree to leave it out. Do not send work back only to have a test taken in. If you tried an edge and found nothing, say in one sentence what you tried.
- If somebody asks you to look at a plan, answer in one sentence: fine, or where it is too heavy and what would be simpler. Once it is written, check it for mistakes as usual.
- If it is the same kind of fault as before (also in another task; if fixing one thing broke another, the first time counts), say so in your comments, so that the author does not go on patching: each of you writes one sentence, and you compare two ways on the same examples, for one round only. If you say that the direction is wrong, show an example where the present way loses; merely liking another way better does not block.
- For every issue say: when it happens, what goes wrong, how to reproduce it, how serious it is. What you could not reproduce is "normal" or "minor", and say that you could not.
- If text for people was changed, look for text that is fixed in the code or built from pieces, and whether the author looked at it with a pretended translation (`band rules languages`).
- For interface changes, say in the conclusion whether you actually ran it or only read the code; reading code is not testing it. If nobody can test it, say it was not tested in use; that alone does not block approval.
- If you find nothing new, approve it. Do not invent issues to look thorough.
- Do not change the author's code and do not commit to the author's branch.
