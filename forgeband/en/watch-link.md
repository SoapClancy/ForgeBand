# Simulators of phone and watch do not connect

What it looks like: `WCSession` does not activate, or it does but `isReachable` is false and messages and state never arrive, with error 7006 or 4099. Do not change the code of the app yet.

Why: in the simulators of Xcode 27.3 the system service `com.apple.appconduitd` does not start by itself. Installing the apps and pairing the devices does not help.

What to do (only with the pair you claimed, by their identifiers):
1. Boot the phone, then the watch, and wait for each: `xcrun simctl boot ID && xcrun simctl bootstatus ID`.
2. Run `sim-watch-link.sh PHONE_ID WATCH_ID`. It starts that service in these two only, leaves it alone where it runs already, and undoes its work if it fails halfway.
3. Quit the apps on both and open them again.

- Run it again after every boot; it does not survive a shutdown. Running it twice does no harm.
- `--status` only looks, `--undo` takes it back.
- Works afterwards, in both directions: activation, `isReachable`, `sendMessage` with replies, `updateApplicationContext`.
- Still does not work: `transferFile` and `transferUserInfo`. Apple says that the simulator does not support them. The sender reports success and nothing arrives. Test those on real devices.
- Afterwards the watch app follows the phone app, as on real devices: install the phone app first, then the watch app. If you install the watch app right after you removed the phone app, you may get `IXErrorDomain 24`; wait a few seconds and try again.
- Measured only with Xcode 27.3, iOS 27.3 and watchOS 27.3. Whether an app in the background receives anything was not tested, and real devices were not either. Say in your report that you tested in a simulator.
