#!/usr/bin/env python3
"""Tests sim-watch-link.sh against a fake xcrun (tests/bin/xcrun). No simulator is touched; all UUIDs are made up.

    python3 tests/test_sim_watch_link.py
"""
import json, os, signal, subprocess, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "forgeband" / "sim-watch-link.sh"
PHONE, WATCH = "AAAAAAAA-0000-0000-0000-000000000001", "AAAAAAAA-0000-0000-0000-000000000002"
OTHER_WATCH, IPAD = "AAAAAAAA-0000-0000-0000-000000000003", "AAAAAAAA-0000-0000-0000-000000000004"
MUTATING = {"enable", "disable", "bootstrap", "bootout", "kickstart"}


class Fixture:
    def __init__(self, phone=None, watch=None, booted=True, **extra):
        self.dir = Path(tempfile.mkdtemp(prefix="swl-test-"))
        root = self.dir / "runtime"
        for sub in ("NanoLaunchDaemons", "NanoLaunchDaemonsAltAccount"):
            (root / "System/Library" / sub).mkdir(parents=True)
            (root / "System/Library" / sub / "com.apple.appconduitd.plist").write_text("fixture")
        tmp = {}
        for udid in (PHONE, WATCH, OTHER_WATCH, IPAD):
            (self.dir / udid / "tmp").mkdir(parents=True)
            tmp[udid] = str(self.dir / udid / "tmp")
        def dev(udid, name, kind, state="Booted"):
            return {"udid": udid, "name": name, "deviceTypeIdentifier": "com.apple.CoreSimulator.SimDeviceType." + kind, "state": state}
        inventory = {
            "devices": {"ios": [dev(PHONE, "iPhone 17 Pro Max - Test", "iPhone-17-Pro-Max"),
                                dev(IPAD, "iPad Pro - Test", "iPad-Pro")],
                        "watch": [dev(WATCH, "Apple Watch Ultra 4 - Test", "Apple-Watch-Ultra-4", "Booted" if booted else "Shutdown"),
                                  dev(OTHER_WATCH, "Apple Watch Series 11 - Test", "Apple-Watch-Series-11")]},
            "runtimes": [{"identifier": i, "runtimeRoot": str(root), "version": "27.3", "buildversion": "fake"} for i in ("ios", "watch")],
            "pairs": {"p1": {"phone": {"udid": PHONE}, "watch": {"udid": WATCH}}},
        }
        base = {"loaded": False, "pid": 0, "setting": "disabled"}
        services = {PHONE: dict(base, **(phone or {})), WATCH: dict(base, **(watch or {})),
                    OTHER_WATCH: dict(base), IPAD: dict(base)}
        self.state_path, self.calls_path = self.dir / "state.json", self.dir / "calls.jsonl"
        self.state_path.write_text(json.dumps(dict({"inventory": inventory, "tmp": tmp, "phone": PHONE, "services": services}, **extra)))
        self.calls_path.write_text("")
        self.env = dict(os.environ, PATH=str(HERE / "bin") + ":" + os.environ["PATH"], FAKE_STATE=str(self.state_path),
                        FAKE_CALLS=str(self.calls_path), SIM_WATCH_LINK_SETTLE="0")

    def run(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True, timeout=60)

    def services(self): return json.loads(self.state_path.read_text())["services"]
    def note(self, udid): return Path(json.loads(self.state_path.read_text())["tmp"][udid]) / "sim-watch-link.json"
    def mutations(self):
        calls = [json.loads(line) for line in self.calls_path.read_text().splitlines()]
        return [c for c in calls if c[:2] == ["simctl", "spawn"] and c[4] in MUTATING]


class Refusals(unittest.TestCase):
    def check(self, fixture, args, message):
        result = fixture.run(*args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(fixture.mutations(), [])

    def test_usage(self): self.check(Fixture(), [], "sim-watch-link.sh <iPhone UUID>")
    def test_unknown_option(self): self.check(Fixture(), ["--bogus", PHONE, WATCH], "sim-watch-link.sh <iPhone UUID>")
    def test_same_uuid(self): self.check(Fixture(), [PHONE, PHONE], "the two UUIDs are the same")
    def test_unknown_uuid(self): self.check(Fixture(), ["AAAAAAAA-0000-0000-0000-0000000000FF", WATCH], "no simulator with UUID")
    def test_reversed(self): self.check(Fixture(), [WATCH, PHONE], "is not an iPhone")
    def test_ipad(self): self.check(Fixture(), [IPAD, WATCH], "is not an iPhone")
    def test_not_paired(self): self.check(Fixture(), [PHONE, OTHER_WATCH], "are not paired with each other")
    def test_not_booted(self): self.check(Fixture(booted=False), [PHONE, WATCH], "is not booted")
    def test_loaded_not_running(self):
        self.check(Fixture(watch={"loaded": True, "pid": 0}), [PHONE, WATCH], "loaded but not running")


class Start(unittest.TestCase):
    def test_fresh_start_and_undo(self):
        f = Fixture()
        r = f.run(PHONE, WATCH)
        self.assertEqual(r.returncode, 0, r.stderr)
        for udid in (PHONE, WATCH):
            s = f.services()[udid]
            self.assertTrue(s["loaded"] and s["pid"])
            self.assertEqual(s["setting"], "disabled")  # put back right after loading
            self.assertEqual(json.loads(f.note(udid).read_text())["settingBefore"], "disabled")
        r = f.run("--undo", PHONE, WATCH)
        self.assertEqual(r.returncode, 0, r.stderr)
        for udid in (PHONE, WATCH):
            self.assertEqual(f.services()[udid], {"loaded": False, "pid": 0, "setting": "disabled"})
            self.assertFalse(f.note(udid).exists())

    def test_already_running_is_left_alone_by_start_and_undo(self):
        running = {"loaded": True, "pid": 77, "setting": "enabled"}
        f = Fixture(phone=running, watch=running)
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertEqual(f.mutations(), [])
        self.assertEqual(f.services()[PHONE], running)
        self.assertEqual(f.services()[WATCH], running)

    def test_mixed_only_the_started_side_is_undone(self):
        f = Fixture(phone={"loaded": True, "pid": 77, "setting": "enabled"})
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assertFalse(f.note(PHONE).exists())
        self.assertTrue(f.note(WATCH).exists())
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertEqual(f.services()[PHONE], {"loaded": True, "pid": 77, "setting": "enabled"})
        self.assertFalse(f.services()[WATCH]["loaded"])

    def test_setting_enabled_stays_enabled(self):
        f = Fixture(phone={"setting": "enabled"}, watch={"setting": "enabled"})
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertEqual({f.services()[u]["setting"] for u in (PHONE, WATCH)}, {"enabled"})
        self.assertNotIn("enable", [c[4] for c in f.mutations()])

    def test_no_setting_ends_as_disabled(self):
        f = Fixture(phone={"setting": "none"}, watch={"setting": "none"})
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assertEqual({f.services()[u]["setting"] for u in (PHONE, WATCH)}, {"disabled"})

    def test_repeated_start_changes_nothing_and_keeps_the_first_note(self):
        f = Fixture()
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        notes = {u: f.note(u).read_text() for u in (PHONE, WATCH)}
        before = len(f.mutations())
        time.sleep(1.1)
        self.assertEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assertEqual(len(f.mutations()), before)
        self.assertEqual({u: f.note(u).read_text() for u in (PHONE, WATCH)}, notes)

    def test_status_changes_nothing(self):
        f = Fixture()
        r = f.run("--status", PHONE, WATCH)
        self.assertEqual(r.returncode, 0)
        self.assertIn("absent", r.stdout)
        self.assertEqual(f.mutations(), [])


class RollBack(unittest.TestCase):
    def assert_untouched(self, f):
        for udid in (PHONE, WATCH):
            self.assertEqual(f.services()[udid], {"loaded": False, "pid": 0, "setting": "disabled"}, udid)
            self.assertFalse(f.note(udid).exists(), udid)
            self.assertFalse(Path(str(f.note(udid)) + ".new").exists(), udid)

    def test_watch_bootstrap_fails(self):
        f = Fixture(fail={WATCH: "bootstrap"})
        r = f.run(PHONE, WATCH)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("putting back", r.stderr)
        self.assert_untouched(f)

    def test_watch_enable_fails(self):
        f = Fixture(fail={WATCH: "enable"})
        self.assertNotEqual(f.run(PHONE, WATCH).returncode, 0)
        self.assert_untouched(f)

    def test_restoring_the_setting_fails(self):
        f = Fixture(fail={PHONE: "disable"})
        self.assertNotEqual(f.run(PHONE, WATCH).returncode, 0)
        s = f.services()[PHONE]
        self.assertFalse(s["loaded"])
        self.assertEqual(f.services()[WATCH], {"loaded": False, "pid": 0, "setting": "disabled"})
        self.assertFalse(f.note(WATCH).exists())
        # The phone's setting could not be put back (disable is what fails), so its note stays for --undo,
        # which finishes the job once disable works again.
        self.assertEqual(s["setting"], "enabled")
        self.assertTrue(f.note(PHONE).exists())
        state = json.loads(f.state_path.read_text()); state["fail"] = {}; f.state_path.write_text(json.dumps(state))
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertEqual(f.services()[PHONE], {"loaded": False, "pid": 0, "setting": "disabled"})
        self.assertFalse(f.note(PHONE).exists())

    def test_service_does_not_run(self):
        f = Fixture(no_pid={WATCH: True})
        r = f.run(PHONE, WATCH)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("did not start", r.stderr)
        self.assert_untouched(f)

    def interrupt(self, udid, cmd, **extra):
        f = Fixture(hang={udid: cmd}, hang_seconds=1.5, **extra)
        proc = subprocess.Popen(["bash", str(SCRIPT), PHONE, WATCH], env=f.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))      # a shell with & ignores it
        marker = Path(json.loads(f.state_path.read_text())["tmp"][udid]).parent / "hanging"
        for _ in range(300):
            if marker.exists(): break
            time.sleep(0.02)
        self.assertTrue(marker.exists(), "never reached %s on %s" % (cmd, udid))
        proc.send_signal(signal.SIGINT)
        out, err = proc.communicate(timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("interrupted", err)
        return f

    def test_interrupted_during_watch_bootstrap(self):
        # The fake bootstrap still takes effect after the signal arrives; the run must reverse it as well.
        self.assert_untouched(self.interrupt(WATCH, "bootstrap"))
    def test_interrupted_during_phone_bootstrap(self): self.assert_untouched(self.interrupt(PHONE, "bootstrap"))
    def test_interrupted_during_watch_enable(self): self.assert_untouched(self.interrupt(WATCH, "enable"))
    def test_interrupted_while_putting_the_setting_back(self): self.assert_untouched(self.interrupt(WATCH, "disable"))
    def test_interrupted_with_phone_already_running(self):
        running = {"loaded": True, "pid": 77, "setting": "enabled"}
        f = self.interrupt(WATCH, "bootstrap", phone=running)
        self.assertEqual(f.services()[PHONE], running)
        self.assertEqual(f.services()[WATCH], {"loaded": False, "pid": 0, "setting": "disabled"})
        self.assertFalse(f.note(WATCH).exists())

    def test_reversal_fails_keeps_the_note_for_undo(self):
        # Loaded but never runs, and cannot be stopped: the run fails, says so, and keeps its note.
        f = Fixture(no_pid={WATCH: True}, fail={WATCH: "bootout"})
        r = f.run(PHONE, WATCH)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("keeping the note", r.stderr)
        self.assertTrue(f.services()[WATCH]["loaded"])
        self.assertTrue(f.note(WATCH).exists())
        self.assertFalse(f.services()[PHONE]["loaded"])
        self.assertFalse(f.note(PHONE).exists())
        # Once stopping works again, --undo finishes the job.
        state = json.loads(f.state_path.read_text()); state["fail"] = {}; f.state_path.write_text(json.dumps(state))
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertFalse(f.services()[WATCH]["loaded"])
        self.assertFalse(f.note(WATCH).exists())

    def test_undo_after_a_note_left_in_starting_state(self):
        f = Fixture(watch={"loaded": True, "pid": 4242, "setting": "enabled"})
        f.note(WATCH).write_text(json.dumps({"label": "com.apple.appconduitd", "domain": "system", "settingBefore": "disabled", "status": "starting"}))
        self.assertEqual(f.run("--undo", PHONE, WATCH).returncode, 0)
        self.assertEqual(f.services()[WATCH], {"loaded": False, "pid": 0, "setting": "disabled"})
        self.assertFalse(f.note(WATCH).exists())

    def test_second_run_while_first_holds_the_lock(self):
        f = Fixture()
        lock = Path(json.loads(f.state_path.read_text())["tmp"][PHONE]) / "sim-watch-link.lock"
        lock.mkdir()
        r = f.run(PHONE, WATCH)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("another sim-watch-link run", r.stderr)
        self.assertEqual(f.mutations(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
