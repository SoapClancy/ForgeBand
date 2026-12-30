# launch
What the user has to settle before an app gets into other people's hands, and what is easily missed. For a store as well as for a Mac app offered as a download. Numbers and dates were copied from the official pages on 2026-12-29 (purchases, codes, TestFlight and the version check: 2026-12-30): open the link again before you rely on them.
## How to ask the user
1. Look first: the code, `launch/`, `band item list decision`. Do not ask again what is settled; what you can find out, state as found. Drop what does not apply, never copy this list as it is.
2. Give the rest in one go, most urgent first: what blocks other things, then what takes long, then what only the user can do, last what can be settled any time.
3. For each say four things: what to settle, the choices, which you suggest and why, what waits for it. If you looked and found no answer, say so.
4. Once settled, note it: `band item add decision "…" --user`. Keep the open ones at the top of `launch/log.md` for the next time; do not press for what was already asked.
5. An open question stops only the steps that need it. Go on with the rest.
## For the user to settle
1. **Developer account**: when it runs out and who renews it. Once expired, all apps leave the store, and notarizing, uploading and certificates stop; installed apps go on working. It can be renewed from 30 days before. If something says "expired", ask the user to sign in and look; do not trust an old screenshot. https://developer.apple.com/help/account/membership/renewal/
2. **Person or company**: a personal account shows the legal name in the store and cannot use another; a company's name is entered with its first app and cannot be changed later. Think of whose name the registrations use at the same time. https://developer.apple.com/help/app-store-connect/create-an-app-record/set-your-developer-name/
3. **Which countries and regions**:
   - Mainland China: check first whether this app needs an ICP filing. If so, choose the name and the cloud provider; the user files in person. The provinces usually take 1 to 20 working days, after a first check and a text message. The Simplified Chinese store entry must match the filing. Games, books, news, religion and AI-made content need more; apps already there have a date for their declarations too (2027-01-31). Without it only mainland China waits, other regions can go ahead. https://help.aliyun.com/zh/icp-filing/basic-icp-service/user-guide/icp-filing-application-overview https://developer.apple.com/help/app-store-connect/manage-compliance-information/view-china-mainland-compliance-information/
   - European Union: declare whether you are a "trader". If so, address, phone and email are public on the store page; a person may give a P.O. box. State the facts, the user decides. https://developer.apple.com/help/app-store-connect/manage-compliance-information/manage-european-union-digital-services-act-trader-requirements/
4. **How others get it**: phone app through TestFlight first or straight to the store; Mac app in the store, or notarized and offered as a download. If no outsider has used it yet, suggest TestFlight first: a build can be tested for 90 days, and the first one for outside testers is reviewed too. https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/
5. **Oldest system supported**: has it really run on the version you name? If not, there are two ways: download a simulator of the old system and try (several GB, ask first), or raise the minimum to a version that was tried. That it compiles is not enough to claim support.
6. **Where the web pages live**: a privacy policy address is required, and the app must link to it too; also a support page, and a download page for a Mac app you offer yourself. Choose an address that will last, and write what the code really collects. https://developer.apple.com/app-store/review/guidelines/
7. **Whether the code becomes public**: look through the history for keys, commit email, local paths and names of other projects. Deleting a file leaves it in the history. Without a reason to publish, suggest keeping it private.
8. **How a Mac app you offer yourself tells of a new version**: the store updates apps, your own download does not. Suggest a notice that can be turned off. It goes online, so change "needs no internet" and the privacy policy along with it.
9. **Tests that touch the user's computer or cost money**: sleep, restart, system settings, a real payment. Ask first; say what will happen, how long, and how to get back. Without a yes, write "not tested".
10. **Whether and how to charge**: free, paid, in-app purchase or subscription. In the store version, unlocking digital features needs in-app purchase; what was bought once and subscriptions need "Restore purchases". The first purchase of each type is reviewed together with a new app version. https://developer.apple.com/app-store/review/guidelines/ https://developer.apple.com/help/app-store-connect/manage-submissions-to-app-review/submit-an-in-app-purchase/
11. **Invitation codes**: first find out what the code gives.
   - Paid features, active once typed in: the store version may not use its own licence keys, activation codes or QR codes; it gets rejected. Use Apple's offer codes: they can be free, can be typed in the app (from iOS 16.3, macOS 15) and last six months at most. Real codes need an app that is in the store and an approved purchase, so there are none before the first release; test with sandbox codes. https://developer.apple.com/help/app-store-connect/manage-in-app-purchases/create-offer-codes-for-in-app-purchases/
   - Only who may sign up, nothing paid: the rules do not name this. Call it a risk, do not promise that it passes. Give the reviewers a working code or demo account and explain it in the notes. https://developer.apple.com/app-store/review/guidelines/
   - A Mac app you offer yourself: outside the store, your own codes are fine. Settle who issues them, how many computers one covers, what happens with a new computer, without a network, on withdrawal and on a refund.
   - Both versions: what was bought on your website may work after signing in to the store version, if the app offers the same as an in-app purchase.
## TestFlight
1. Settle who tests: your own team (100 at most) or outsiders (10,000 at most, the first build is reviewed). Test versions follow the review rules too, also for codes. https://developer.apple.com/help/app-store-connect/test-a-beta-version/testflight-overview/
2. Purchases in a test cost nothing. Try buying, cancelling, restoring, expiry and codes; write "not tested" for the rest.
3. A build can be tested for 90 days at most. Note the day it ends and replace it before.
4. Submit the very build that was tested. A new package is a new build: test and check it again.
## Check the version before it goes out
The version is for people, the build tells packages apart, the commit says which code it is. Without all three nobody can tell whether the store has what was approved. https://developer.apple.com/help/app-store-connect/manage-builds/upload-builds/
1. Ask the builder to write the full commit into the app when packaging (an entry in Info.plist, for example), and never to package with uncommitted changes. An older package without it is built again, not completed from memory.
2. Read all three places and note them in `launch/log.md`: the approved commit; what the package says (`plutil -p` on Info.plist); the build chosen in the store. The store does not show the commit: match version and build to that package.
3. The app and the widgets or watch app inside it have the same version and build.
4. If code, package or build change after the check, start again.
5. Release and launch each do this and each note their own result. With one chat only, check once after packaging and once before submitting.
## Easily missed
1. The same thing is often written in several places: readme, store text, privacy policy, download page, the app. When one is settled, check them all and correct what no longer fits.
2. Before uploading, look up which Xcode and SDK are required now, and which new rules are about to start. https://developer.apple.com/news/upcoming-requirements/
3. Download a Mac app you offer yourself from the real page and open it once on a Mac that never had developer tools. If there is no such machine, tell the user it was not tested.
4. After a change of name, look for the old one in web addresses, registrations, icon, screenshots and permission texts.
