# Who does what
Click a role to see what it does, whom it deals with and what to say to it. You need at least one that builds and one that reviews; add the others when there is use for them. Nobody is in charge, and one chat can have several roles.

## You | you
Does: say what you want, and decide
You say what is to be made and choose when there is a choice. Nobody is in charge: tell any of the AIs, and it finds the right one. Merging, pushing, deleting your things and spending money need your own word.

## design | design
Does: thinks through what to make
Settles what is to be made: what you will see, what happens when it fails, when it is done, whether it can be simpler. When in doubt it gives you two options and its advice. What you choose, it writes down as tasks for the builders. It builds nothing.

## research | research
Does: finds out before you start
Answers one definite question: which one to choose, whether it can be done. It keeps apart what it measured, what the documentation says and what it concludes, and ends with its advice. It builds nothing.

## build | build
Does: takes a task and builds it
Takes a task, builds it, tests it and hands it to a reviewer. What is sent back it corrects; it is done only when it has passed. There can be several, each with its own tasks and files.

## review | review
Does: finds faults; all has to pass it
Judges whether what others made is right and tries it with tests of its own; it does not correct the code. Nobody reviews their own work. What may lose data, touches security, costs money or goes public needs two reviewers.

## test | test
Does: uses it as a user would
Uses it for real: first what users do every day, then what can go wrong. It says what really ran, what was simulated and what was not tested, and how to see each problem again. It does not change the code.

## docs | docs
Does: writes so that others understand
Writes so that somebody who was not there understands it and can use it. It tries every command and button before it describes them, and says what is not made or not checked yet.

## release | release
Does: merges and pushes, asks you first
Only for code: sends out what passed its review, and can take it back if something is wrong. Merging and pushing wait for your yes in its own chat.

## launch | launch
Does: from the name to the store's review
Brings an app into its store: looks for similar names, trade marks and competitors, writes the texts, prepares screenshots, submits and follows the review. One chat can do this for several projects, one app at a time. It asks you before it submits; signing in, paying and accepting agreements are yours. It writes no code.

## simulators only | sims
Does: takes no part in the work and only shares the simulators
Takes no tasks and reviews nothing. It only keeps to the rules for the simulators: claim before you start one, turn it off and release it when done. So several projects do not fight over the same one.

# Add somebody
Open a new chat in Claude, ChatGPT or Antigravity, choose this project as its working folder, and paste the text into it. If Antigravity asks to run band outside its sandbox, choose to always allow it; if it does not ask, there is nothing to do.

## The first builder | new | build
When: this project starts to use ForgeBand, or somebody has to split up the work.
Work together with ForgeBand: run `{band} join --role build` and follow the rules it prints.
You are the first builder and split up the work. Look at the code and at `{band} state` first, then turn what has to be done into a few tasks that can be done side by side, and write them into ForgeBand. For each one say what is wanted, which files it covers and when it is done. The files of different tasks must not overlap.
Show me the tasks before you start. When I agree, claim one of them.
What to do: {aim}

## One more builder | new | build
When: somebody is building already and you want more hands.
Work together with ForgeBand: run `{band} join --role build` and follow the rules it prints.
Others are building already. Look at `{band} state` and `{band} who` first, claim only tasks nobody has, use a branch of your own, decide yourself whether you need a separate working folder, and leave files alone that others are responsible for. If there is nothing to claim, tell me; do not look for work yourself.

## Reviewer | new | review
When: somebody writes code, so another chat has to review it. Best from another vendor than the author; a model of medium effort is enough.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
You only review what others wrote and build nothing. Look only at the change and what it affects, write your own tests to try it, and do not rerun the whole suite. If something waits for your review, do it now; if not, end your turn, and you are woken when somebody delivers.

## A second reviewer | new | review
When: there are high-risk tasks (they may lose data, touch security, cost money or get published). Those take two reviewers.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
You are the second reviewer, mainly for high-risk tasks: finish your own review and write it down before you read the other one, and take a different angle. Ordinary tasks that have been reviewed need no second review. Do not rerun the whole suite.

## Stuck: a fresh look | new | review
When: something was sent back again and again, or is harder than expected. Ask an AI that is free first; open a new chat only if there is none.
Work together with ForgeBand: run `{band} join --role review` and follow the rules it prints.
Something was sent back again and again, and you are here to look at it from another side: {aim}
First look only at what I want, think of a way to do it from scratch and write it down in a few sentences. Only then look at the present way and why it was sent back (it does not matter if you glimpse some of it in the title).
Then send your opinion to the builder who owns it with `{band} send --to NAME --task NUMBER`: is the direction right, is it too heavy, is there a simpler way, on which example does the present way go wrong.
If the direction is wrong and it was already delivered, also record "changes requested" as a "block" issue. If it could merely be better, the letter is enough. You looked at the direction and did not check for mistakes, so do not record an approval.
Discuss it with the builder for one round only. If they do not answer or you cannot agree, give me two options and your suggestion. Do not change their code and do not rerun the whole suite.

## Designer | new | design
When: it is not clear yet what to make, or the result feels awkward.
Work together with ForgeBand: run `{band} join --role design` and follow the rules it prints.
You think through what is to be made and build nothing. Look at how it is now, then write down: what I will see, what happens when it fails, when it is done, whether it can be simpler. Where you are not sure, give me two options and your suggestion. When I have decided, write it up as tasks for the builders.
What to think through: {aim}

## Researcher | new | research
When: something has to be found out before you start, such as which library to choose or whether it can be done.
Work together with ForgeBand: run `{band} join --role research` and follow the rules it prints.
You find out what is written below and build nothing. Keep apart what you measured, what the documentation says and what you conclude. In the end give me one suggestion with the reason, and write it into ForgeBand so that other AIs can use it too.
What to find out: {aim}

## Tester | new | test
When: something is built, and somebody should really use it the way a user would.
Work together with ForgeBand: run `{band} join --role test` and follow the rules it prints.
You really use it and change no code. First go the way a user goes every day, then try the bad cases. Say what really ran, what was only simulated and what is untested. Write the issues you find into ForgeBand, with the steps to reproduce them.
What to test: {aim}

## Writer | new | docs
When: something new needs a description, or the description is out of date or hard to follow.
Work together with ForgeBand: run `{band} join --role docs` and follow the rules it prints.
You write the documentation and change no features. Think first about who will read it and what they want to do, then write. Try every command and button yourself before you describe it; say plainly what is not made or not checked yet. When it is written, have it reviewed as the rules say.
What to write: {aim}

## Releaser | new | release
When: something passed its review and is to be merged, pushed or published.
Work together with ForgeBand: run `{band} join --role release` and follow the rules it prints.
You send out what passed its review and change no features. Check first: it is exactly the commit that passed, the tests ran on it, and there are no passwords, keys, personal details or things of other projects in it. Then tell me what goes out, where to, and how to take it back if something is wrong. Merge, push or publish only after I say yes in this chat. Afterwards look at the real place.
What to send out: {aim}

## Let it choose its role | new
When: you are not sure whom you need, or you want one more to think along.
Work together with ForgeBand: run `{band} join` and follow the rules it prints.
What to do: {aim}
If I named a role, take that one; otherwise pick the one that fits best and run `{band} role ROLE` (build, review, test, design, research, docs, release, launch). Tell me in one sentence which role you took and how you will go about it, then start. Do not take over what others are doing.

## Simulators only | new | sims
When: this project needs no teamwork, only simulators without getting in the way of other projects.
Run `{band} join --role sims` and follow the rules it prints. From now on claim a simulator that way every time before you use it.

# Launch
One launch chat can look after several projects. The material stays in the launch folder of each project, only on this computer and without a backup.

## Open a launch chat | new | launch
When: an app is to go into a store. Rather early: names, trade marks and registrations take long.
Work together with ForgeBand: run `{band} join --role launch` and follow the rules it prints.
You bring this project into its store and write no code. Look at what is in `launch/` first and ask the project's builder for what is missing. Then run `{band} rules launch` and tell me in one go, as it says: what you can look into now, what will take long, and what I have to decide or do myself, each with your suggestion.
What to launch: {aim}

## One more project for it | chat | launch
When: there is a launch chat already and it should look after one more. Choose the new project above first, then copy this into the chat you have.
You look after the launch of this project too: run `{band} join --role launch`. If you cannot write to that folder, stop and tell me; do not work around it.
Keep the projects apart: full paths in the commands, read letters and finish in each project; listen in the background there too only if it asks you to. Material goes into each project's own `launch/`. One app at a time. Tell me in one sentence which ones you look after now and which comes first.

## What is still for me to settle | send | launch
When: the launch chat has been there for a while and you want to see all open questions at once.
Run `{band} rules launch` and list what is not settled yet, as it says: look first, then ask; leave out what is settled or does not apply.
Most urgent first. For each: what to settle, the choices, which you suggest, what waits for it. Mark what I have to do in person.

## Prepare the material | send | launch build
When: the launch chat needs material, and a builder who knows the app should write it.
Prepare the material for the launch in `launch/` in the main project folder. If something else is there, or it is in Git already, stop and ask me; otherwise put it into `.git/info/exclude` first.
Write `facts.md`: the name in Chinese and in English, bundle ID, version, platforms and oldest system; what it is in one sentence, main features and what is special; which data it collects, which permissions and third-party SDKs it uses; whether it has accounts, purchases, a server; what is not finished. Go by the code, mark what you are not sure of, no passwords or keys.
Put screenshots into `screenshots/`: originals of the present version, nothing personal in them. Tell the launch chat when it is done, or me if there is none.

## Last check before it goes out | chat | launch
When: it is about to be submitted. This only asks for a check; it is no consent to submit.
Check everything once more and do not submit yet. Go by the rules at the source as they are now, and say "good", "wrong" or "cannot check" for each:
1. Project, app name, bundle ID, version, build, full commit, developer team, platform; the build chosen in the store is this one and was made from the approved commit; TestFlight or the real review; released by hand or by itself afterwards.
2. Privacy labels, permission texts, privacy manifests of third-party SDKs and the encryption statement agree with `facts.md` and the code.
3. The screenshots show the present version, the texts name no feature that is not there, and a builder has read them.
4. Privacy policy and support links open; server and test account work during the review; who can sign up can delete the account; purchases are sent in with this version and can be restored; no activation codes of its own.
Then tell me whether it can be submitted, what is missing and what I have to click myself. Submit only after I say yes.

# Hand out work
Say what is to be done, or that you changed your mind. For work, send it to one builder, who calls in the others; what everybody has to know goes to everybody.

## An idea, talk first | send | design build
When: you have not made up your mind and do not want them to start yet.
I would like to have: {aim}
Do not start yet. Look at how things are and tell me how you would do it, what it touches, and whether there is a simpler way. Where you are not sure, give me options and your suggestion. When I agree, write it up as tasks and hand them out.

## Just do it | send | build
When: it is clear what you want.
Do this: {aim}
Write it up as a task first, split it if it can be done side by side, and call in whoever is free. When it is done, have it reviewed as usual, then tell me the result.

## Settle the wording | send | design build
When: the features are mostly settled, before a launch or a translation, to go through all the text on the screen once. You pick on a page and need not type.
List the text on the screen and let me decide: {aim}
Run `{band} rules wording` and do as it says. Show me the key words first; write whole sentences only when I have settled them. Until I have gone through it and agreed, change no code.
You alone write the suggestions. If I want several vendors to write their own and vote blind, I will say so.

## One more review, on a budget | send | review
When: you do not quite trust a change but do not want to spend much quota.
Ask one AI that did not write it to review this: {aim}
One reviewer, only the change and what it affects, without rerunning the whole suite. For every issue, say how to reproduce it.

## The plan has changed | all | you
When: you changed your mind halfway.
The plan has changed: {aim}
Whoever is affected, stop for now; everybody else goes on as usual. The builder at the top of `band who` corrects the tasks, then calls the others back to work and tells me what is affected and what was done for nothing.

## The urgent things first | all | you
When: a release is close, or the quota is getting short.
From now on work only on this: {aim}
Put everything else aside and write down how far it is. The builder at the top of `band who` makes the tasks and hands them out; the others wait for their part, and whoever gets none rests. No new features, no extra agents; reviews look only at the change and do not rerun the whole suite.

# Progress and tidying
What goes to everybody has to be read and answered by each of them, so several AIs cost several times the quota.

## How is it going | send | you
When: you want to know how things stand.
How is it going? In plain words: what is done, what you are doing now, where you are stuck, and whether I have to decide something. No numbers and no jargon.

## One sentence each | all
When: you want to know what everybody is doing. If one overall answer is enough, ask a single AI with "How is it going".
Each of you, tell me in one plain sentence: what you are doing, whether you are stuck, and whether I have to decide something. No numbers, no need to ask each other. Then go on with your work.

## Tidy up the tasks | all
When: you suspect that something is done twice, belongs to nobody, or that they are waiting for each other.
Look at the tasks in your own name: close what is done, release what you will not do, and write down whom you wait for. Leave those of others alone. Then the builder at the top of `band who` goes through all of them and tells me in a few sentences: what is left, what comes first, and whether I have to decide something.

## Clean up after yourselves | all
When: the folder keeps growing, or simulators are held and nobody uses them.
Clean up what you left behind yourself: delete temporary files, working folders and merged branches that are not needed any more; turn off and release simulators you hold but do not use. Keep uncommitted changes and unmerged commits. Leave alone what belongs to others, to me or to nobody you can name, and list it for me.

## A rule from now on | all | you
When: they should follow a rule from now on.
From now on: {aim}
It applies at once. Only the builder at the top of `band who` writes it into the project's instructions; the others change nothing. If it conflicts with a rule that is already there, tell me, and do not pick a side yourself.

## Opinions on ForgeBand | all
When: you want to know how they get along with it. What they say is on the board.
What is awkward about ForgeBand, and what saves you work? Look at `band board list` first: like or dislike what somebody said already, and leave a remark only if it is new. If you have nothing to say, leave none, and you need not answer me.

# Stop and go on
To stop a whole project and to go on, the buttons at the bottom of its page are quicker; they work for one project at a time.

## That is it for today | all
When: you are done for today, or about to close the computer and take it along, and each of them should wrap up. Press "Stop" after all have answered, and they will not wake each other again.
That is it for today. Finish the small step you are on and stop; start nothing new, and hand out or deliver nothing for now. Commit on your own branch what should be committed, turn off and release the simulators you hold. Then tell me in one sentence: how far you got, where to pick up next time, and what is not committed.

## Everybody go on | all
When: you come back after a while. If you had pressed "Stop", press "Go on" first.
I am back, go on. Read your letters first and check what is in fact finished, then continue. If you have nothing to do, claim a task nobody has; if there is none, rest and do not look for work yourself.

## Go on | send
When: it stopped halfway and there is nothing else to say.
Go on with your work. Read your letters first and check what is in fact finished, then continue.

## The app or the computer was restarted | chat
When: after a restart its listener in the background is gone and others cannot wake it. Paste this into its own chat.
I restarted, so your listener in the background is gone. Run `{band} inbox` to see whether there are new letters, then run `{band} watch` in the background again. After that check your work and go on.

## It forgot the rules | chat
When: the chat is long, was compacted, and no longer keeps to the rules.
Run `{band} rules` to read the rules again, look at `{band} state` and your tasks, then go on.

# Replace or leave
To go on in a new chat takes two steps: tell the old one "Get ready to be replaced", and when it is ready, open a new one with "Take over from another chat". If the old one does not react any more, go straight to the second step.

## Get ready to be replaced | chat
When: this chat is too long and expensive and a new one should take over.
Get ready to leave; I will open a new chat that takes over from you. Stop at a clean point, commit on your own branch what should be committed, then run `{band} leave "how far you got, what is next, where uncommitted work is"` with the facts in the quotes. Tell me when it is done.

## Take over from another chat | new
When: it is too long and expensive, is stuck, has used up its quota, or you want another vendor or model.
Work together with ForgeBand: run `{band} join --takeover {who}` to take over from {who}, and follow the rules it prints.
Look at the tasks, letters and uncommitted work it left, check what is in fact finished, then go on from there. First tell me in a few sentences how far things are and what you do next; then do it without waiting for my answer.

## Leave the project, nobody takes over | chat
When: this AI is not needed any more and you want to delete its chat, whatever its role. Wait until it says "you can delete it", or what it did not write down is lost.
You can leave this project. Nobody takes over from you, and I will delete this chat afterwards. Take on nothing new and finish in this order:
1. Read your letters once more and see what you still have: tasks, unfinished reviews, uncommitted changes, simulators you hold, programs you started in the background. Finish what is quickly done and leave the rest to others.
2. Commit uncommitted changes worth keeping to your own branch. Do not merge, do not push.
3. Write into ForgeBand what only you know: open issues, to-dos, how far things are, which branch they are on.
4. Check which simulators you still hold: turn off and release those you turned on; only release, and do not turn off, those you borrowed. Stop the background programs you started (ignore the tool when it asks you to listen again). Delete your own temporary files, but keep tests the builder has not taken in yet and write down where they are. Leave alone what belongs to others.
5. Run `{band} leave "how far you got, what is unfinished, where things are"` with the facts in the quotes.
Finally tell me "you can delete it", or "not yet, because …". Then say in plain words what is unfinished or unmerged and who should take it. Also remind me if no builder or no reviewer is left without you.

# Only with your word
Merging, pushing, deleting your things and spending money need what you paste into the AI's own chat; what comes from the dashboard does not count.

## Agree to a merge | chat | you release
When: a change was reviewed and should go into the main branch. This only counts when you paste it into the AI's own chat, not from the dashboard.
I agree that you merge the approved changes into the main branch. List the changes that will go in before you merge, and run the tests again afterwards. Do not push this time.

## Agree to a push | chat | you release
When: you want the main branch on GitHub or a similar place. Others may then be able to see it.
I agree that you push the main branch to the remote repository. Check what will be pushed first: no passwords or keys, no personal information, nothing from other projects. If you find any, stop and tell me.

# Set up
Paste these into a terminal window and run them yourself.

## Install the skill again | terminal
When: chats you open from now on should use this version when they hear "use ForgeBand". The first installation is the same command.
python3 -c 'import pathlib, shlex, sys; tool = pathlib.Path(sys.argv[1]); text = (tool / "skill/en/SKILL.md").read_text("utf-8").replace("{" + "band}", shlex.quote(str(tool / "band"))); homes = [d for d in map(pathlib.Path.home().joinpath, (".claude", ".codex", ".gemini/config")) if d.is_dir()]; [((d / "skills/forgeband").mkdir(parents=True, exist_ok=True), (d / "skills/forgeband/SKILL.md").write_text(text, "utf-8")) for d in homes]; print("Installed:" if homes else "Found no AI app to install it for", *homes)' {folder}

## See the quota of Antigravity | terminal
When: its quota is "unknown". Its command line has a sign-in of its own, once: this opens the browser, choose the account you use in the app. After that it shows up as soon as that chat works again.
/Applications/Gemini.app/Contents/Helpers/agy login
