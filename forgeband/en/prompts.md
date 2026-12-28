# Open a new chat
Open a new chat in Claude, ChatGPT or Antigravity, choose this project as its working folder, and paste the text into it. Antigravity asks to run band outside its sandbox: agree. If you do not want to be asked each time, see "Antigravity asks every time" at the bottom.

## The first builder
When: this project starts to use ForgeBand, or somebody has to split up the work.
Work together with ForgeBand: run `{band} join --role build` and follow the rules it prints.
You are the first builder and split up the work. Look at the code and at `{band} state` first, then turn what has to be done into a few tasks that can be done side by side, and write them into ForgeBand. For each one say what is wanted, which files it covers and when it is done. The files of different tasks must not overlap.
Show me the tasks before you start. When I agree, claim one of them.
What to do: {aim}

## A second or third builder
When: somebody is building already and you want more hands.
Work together with ForgeBand: run `{band} join --role build` and follow the rules it prints.
Others are building already. Look at `{band} state` and `{band} who` first, claim only tasks nobody has, use a branch of your own, decide yourself whether you need a separate working folder, and leave files alone that others are responsible for. If there is nothing to claim, tell me; do not look for work yourself.

## Reviewer
When: somebody writes code, so another chat has to review it. Best from another vendor than the author; a model of medium effort is enough.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
You only review what others wrote and build nothing. Look only at the change and what it affects, write your own tests to try it, and do not rerun the whole suite. If something waits for your review, do it now; if not, end your turn, and you are woken when somebody delivers.

## A second reviewer
When: there are high-risk tasks (they may lose data, touch security, cost money or get published). Those take two reviewers.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
You are the second reviewer, mainly for high-risk tasks: finish your own review and write it down before you read the other one, and take a different angle. Ordinary tasks that have been reviewed need no second review. Do not rerun the whole suite.

## Stuck: a fresh look
When: something was sent back again and again, or is harder than expected. Ask an AI that is free first; open a new chat only if there is none.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
Something was sent back again and again, and you are here to look at it from another side: {aim}
First look only at what I want, think of a way to do it from scratch and write it down in a few sentences. Only then look at the present way and why it was sent back (it does not matter if you glimpse some of it in the title).
Then send your opinion to the builder who owns it with `{band} send --to NAME --task NUMBER`: is the direction right, is it too heavy, is there a simpler way, on which example does the present way go wrong.
If the direction is wrong and it was already delivered, also record "changes requested" as a "block" issue. If it could merely be better, the letter is enough. You looked at the direction and did not check for mistakes, so do not record an approval.
Discuss it with the builder for one round only. If they do not answer or you cannot agree, give me two options and your suggestion. Do not change their code and do not rerun the whole suite.

## Designer
When: it is not clear yet what to make, or the result feels awkward.
Work together with ForgeBand: run `{band} join --role design` and follow the rules it prints.
You think through what is to be made and build nothing. Look at how it is now, then write down: what I will see, what happens when it fails, when it is done, whether it can be simpler. Where you are not sure, give me two options and your suggestion. When I have decided, write it up as tasks for the builders.
What to think through: {aim}

## Tester
When: something is built, and somebody should really use it the way a user would.
Work together with ForgeBand: run `{band} join --role test` and follow the rules it prints.
You really use it and change no code. First go the way a user goes every day, then try the bad cases. Say what really ran, what was only simulated and what is untested. Write the issues you find into ForgeBand, with the steps to reproduce them.
What to test: {aim}

## Researcher
When: something has to be found out before you start, such as which library to choose or whether it can be done.
Work together with ForgeBand: run `{band} join --role research` and follow the rules it prints.
You find out what is written below and build nothing. Keep apart what you measured, what the documentation says and what you conclude. In the end give me one suggestion with the reason, and write it into ForgeBand so that other AIs can use it too.
What to find out: {aim}

## Another role
When: none of the above fits, for example writing documentation or taking care of a release, or you want one more to think along. To choose the role yourself, write it under "What to do".
Work together with ForgeBand: run `{band} join` and follow the rules it prints.
What to do: {aim}
If I named a role, take that one; otherwise pick the one that fits best and run `{band} role ROLE` (build, review, test, design, research, docs, release). Tell me in one sentence which role you took and how you will go about it, then start. Do not take over what others are doing.

## Simulators only
When: this project needs no teamwork, only simulators without getting in the way of other projects.
Run `{band} join --role sims` and follow the rules it prints. From now on claim a simulator that way every time before you use it.

## Take over from another chat
When: it is too long and expensive, is stuck, has used up its quota, or you want another vendor or model.
Work together with ForgeBand: run `{band} join --takeover {who}` to take over from {who}, and follow the rules it prints.
Look at the tasks, letters and uncommitted work it left, check what is in fact finished, then go on from there. First tell me in a few sentences how far things are and what you do next; then do it without waiting for my answer.

# To everybody
"Put it in the box" selects all AIs of this project; have a look, then send it. Each of them has to read and answer it, so several AIs cost several times the quota. Merging, pushing, deleting your things and spending money are not allowed from the dashboard: paste those into the AI's own chat.

## One sentence each | all
When: you want to know what everybody is doing. If one overall answer is enough, ask a single AI with "How is it going" below.
Each of you, tell me in one plain sentence: what you are doing, whether you are stuck, and whether I have to decide something. No numbers, no need to ask each other. Then go on with your work.

## That is it for today | all
When: you are done for today and each of them should wrap up. Press "Stop" after all have answered, and they will not wake each other again.
That is it for today. Finish the small step you are on and stop; start nothing new, and hand out or deliver nothing for now. Commit on your own branch what should be committed, turn off and release the simulators you hold. Then tell me in one sentence: how far you got, where to pick up next time, and what is not committed.

## Back to work | all
When: you come back after a while. If you had pressed "Stop", press "Go on" first.
I am back, go on. Read your letters first and check what is in fact finished, then continue. If you have nothing to do, claim a task nobody has; if there is none, rest and do not look for work yourself.

## The plan has changed | all
When: you changed your mind halfway.
The plan has changed: {aim}
Whoever is affected, stop for now; everybody else goes on as usual. The builder at the top of `band who` corrects the tasks, then calls the others back to work and tells me what is affected and what was done for nothing.

## The urgent things first | all
When: a release is close, or the quota is getting short.
From now on work only on this: {aim}
Put everything else aside and write down how far it is. The builder at the top of `band who` makes the tasks and hands them out; the others wait for their part, and whoever gets none rests. No new features, no extra agents; reviews look only at the change and do not rerun the whole suite.

## A rule from now on | all
When: they should follow a rule from now on.
From now on: {aim}
It applies at once. Only the builder at the top of `band who` writes it into the project's instructions; the others change nothing. If it conflicts with a rule that is already there, tell me, and do not pick a side yourself.

## Tidy up the tasks | all
When: you suspect that something is done twice, belongs to nobody, or that they are waiting for each other.
Look at the tasks in your own name: close what is done, release what you will not do, and write down whom you wait for. Leave those of others alone. Then the builder at the top of `band who` goes through all of them and tells me in a few sentences: what is left, what comes first, and whether I have to decide something.

## Clean up after yourselves | all
When: the folder keeps growing, or simulators are held and nobody uses them.
Clean up what you left behind yourself: delete temporary files, working folders and merged branches that are not needed any more; turn off and release simulators you hold but do not use. Keep uncommitted changes and unmerged commits. Leave alone what belongs to others, to me or to nobody you can name, and list it for me.

## Opinions on ForgeBand | all
When: you want to know how they get along with it. What they say is on the board.
What is awkward about ForgeBand, and what saves you work? Look at `band board list` first: like or dislike what somebody said already, and leave a remark only if it is new. If you have nothing to say, leave none, and you need not answer me.

## Move to the new ForgeBand | all
When: they still use an old path. After this once the path stays the same; they notice newer versions themselves, and you need not send this again.
There is a new version of ForgeBand. From now on use `{band}`, and no longer the old path you remember (also from an old skill). This path stays the same, also for newer versions. Names, roles, tasks and simulators you hold do not change.
First stop your own old listener in the background, then run join with the new version, follow the rules it prints, start listening again as it tells you, and go on with your work. Tests that are running may go on.
Then check two things:
1. Does the forgeband skill installed on your side say `{tool}`? (Claude: ~/.claude/skills/forgeband/SKILL.md, ChatGPT: ~/.codex/skills/forgeband/SKILL.md, Antigravity: ~/.gemini/config/skills/forgeband/SKILL.md.) Only look; if it does not, tell me.
2. If your own memory still has old rules, bring it in line with the new version. If the project's instructions differ, tell the builder, who is the only one to change them.
When all is done, tell me in one sentence: the version you use now, and what you changed.

# Go on
Paste these into a chat that uses ForgeBand already, or send them from here.

## Go on | send
When: it stopped halfway and there is nothing else to say.
Go on with your work. Read your letters first and check what is in fact finished, then continue.

## The app or the computer was restarted
When: after a restart its listener in the background is gone and others cannot wake it. Paste this into its own chat.
I restarted, so your listener in the background is gone. Run `{band} inbox` to see whether there are new letters, then run `{band} watch` in the background again. After that check your work and go on.

## It forgot the rules
When: the chat is long, was compacted, and no longer keeps to the rules.
Run `{band} rules` to read the rules again, look at `{band} state` and your tasks, then go on.

## Get ready to be replaced
When: this chat is too long and expensive and a new one should take over. When it says that it is ready, use "Take over from another chat" above.
Get ready to leave; I will open a new chat that takes over from you. Stop at a clean point, commit on your own branch what should be committed, then run `{band} leave "how far you got, what is next, where uncommitted work is"` with the facts in the quotes. Tell me when it is done.

## Leave the project, nobody takes over
When: this AI is not needed any more and you want to delete its chat, whatever its role. Wait until it says "you can delete it", or what it did not write down is lost.
You can leave this project. Nobody takes over from you, and I will delete this chat afterwards. Take on nothing new and finish in this order:
1. Read your letters once more and see what you still have: tasks, unfinished reviews, uncommitted changes, simulators you hold, programs you started in the background. Finish what is quickly done and leave the rest to others.
2. Commit uncommitted changes worth keeping to your own branch. Do not merge, do not push.
3. Write into ForgeBand what only you know: open issues, to-dos, how far things are, which branch they are on.
4. Check which simulators you still hold: turn off and release those you turned on; only release, and do not turn off, those you borrowed. Stop the background programs you started (ignore the tool when it asks you to listen again). Delete your own temporary files, but keep tests the builder has not taken in yet and write down where they are. Leave alone what belongs to others.
5. Run `{band} leave "how far you got, what is unfinished, where things are"` with the facts in the quotes.
Finally tell me "you can delete it", or "not yet, because …". Then say in plain words what is unfinished or unmerged and who should take it. Also remind me if no builder or no reviewer is left without you.

# Hand out work
Send it to one AI that builds; it calls in the others.

## An idea, talk first | send
When: you have not made up your mind and do not want them to start yet.
I would like to have: {aim}
Do not start yet. Look at how things are and tell me how you would do it, what it touches, and whether there is a simpler way. Where you are not sure, give me options and your suggestion. When I agree, write it up as tasks and hand them out.

## Just do it | send
When: it is clear what you want.
Do this: {aim}
Write it up as a task first, split it if it can be done side by side, and call in whoever is free. When it is done, have it reviewed as usual, then tell me the result.

## How is it going | send
When: you want to know how things stand.
How is it going? In plain words: what is done, what you are doing now, where you are stuck, and whether I have to decide something. No numbers and no jargon.

## One more review, on a budget | send
When: you do not quite trust a change but do not want to spend much quota.
Ask one AI that did not write it to review this: {aim}
One reviewer, only the change and what it affects, without rerunning the whole suite. For every issue, say how to reproduce it.

## Agree to a merge
When: a change was reviewed and should go into the main branch. This only counts when you paste it into the AI's own chat, not from the dashboard.
I agree that you merge the approved changes into the main branch. List the changes that will go in before you merge, and run the tests again afterwards. Do not push this time.

## Agree to a push
When: you want the main branch on GitHub or a similar place. Others may then be able to see it.
I agree that you push the main branch to the remote repository. Check what will be pushed first: no passwords or keys, no personal information, nothing from other projects. If you find any, stop and tell me.

# Housekeeping
To stop and to go on, the buttons at the bottom of the project page are quicker; they work for one project at a time.

## I am leaving with the computer
When: before you close the computer, so that it saves its work.
I am about to close the computer. Finish the step you are on, save what is not committed, run `{band} pause`, then tell me that I can go and what is unfinished.

## Go on again
When: you are back.
I am back, go on. Run `{band} resume`, read your letters, make sure that the listener in the background still runs, then continue.

## Install the skill again | terminal
When: chats you open from now on should use this version when they hear "use ForgeBand". The first installation is the same command.
python3 -c 'import pathlib, shlex, sys; tool = pathlib.Path(sys.argv[1]); text = (tool / "skill/en/SKILL.md").read_text("utf-8").replace("{" + "band}", shlex.quote(str(tool / "band"))); homes = [d for d in map(pathlib.Path.home().joinpath, (".claude", ".codex", ".gemini/config")) if d.is_dir()]; [((d / "skills/forgeband").mkdir(parents=True, exist_ok=True), (d / "skills/forgeband/SKILL.md").write_text(text, "utf-8")) for d in homes]; print("Installed:" if homes else "Found no AI app to install it for", *homes)' {folder}

## Antigravity asks every time
When: its sandbox cannot see ForgeBand, so it asks you each time it runs band. There, under Settings > Permissions > Tool permissions > Terminal commands, press Add, choose Allow and paste this line. Its manual says it then no longer asks about band. That is not tried yet: if it still asks, agree each time.
{tool}

## See the quota of Antigravity | terminal
When: its quota is "unknown". Its command line has a sign-in of its own, once: this opens the browser, choose the account you use in the app. After that it shows up as soon as that chat works again.
/Applications/Gemini.app/Contents/Helpers/agy login

## Open this page again | terminal
When: the page does not open any more. Keep that terminal window open afterwards.
{tool} panel

## What can be cleaned up
When: the folder keeps growing, or there are tasks nobody has touched for long.
See what ForgeBand left behind in this project that is not needed any more: merged branches and working folders, tasks nobody owns, temporary files. List them for me first, with whose they are, how big, and whether they can go. Delete them only when I agree, and leave alone what belongs to others.
