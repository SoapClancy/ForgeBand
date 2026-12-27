#!/bin/bash
# Makes WatchConnectivity work between a paired iPhone and Watch simulator on Xcode 27.3 (iOS/watchOS 27.3).
#
#   sim-watch-link.sh <iPhone UUID> <Watch UUID>            start the missing service where it is not running
#   sim-watch-link.sh --status <iPhone UUID> <Watch UUID>   report its state, change nothing
#   sim-watch-link.sh --undo <iPhone UUID> <Watch UUID>     stop it again where this script started it
#
# On 27.3, when the pair connects, nanoregistrylaunchd tries to enable com.apple.appconduitd on both sides and
# launchd refuses ("Failed to enable path: code = 147: The specified service did not ship in the requestor's
# bundle"). Without that service WCSession does not activate (iPhone side, or both), or reports 7006 / 4099.
#
# What this changes, inside the two given simulators only (nothing on the Mac, no runtime files):
# - It loads the service with launchctl where it is not loaded. launchd refuses while the service is disabled, so
#   the script enables it, loads it, and at once puts the enable setting back as it was. (If there was no setting,
#   it is left as "disabled", which is what the service's own plist says.)
# - Before touching a simulator it writes a note in that simulator's tmp folder, so --undo can find the service even
#   if the run was cut short. Both the service and the note go away when the simulator shuts down, so run this
#   after every boot, then relaunch the apps.
# - A service that was already running is left alone, and --undo leaves it alone too. If any step fails or the
#   script is interrupted (INT, TERM, HUP), everything this run changed is put back: each reversal is registered
#   before its change is made and checks the actual state, so a change that was in progress is reversed too.
#
# Works afterwards: activation, reachability, sendMessage with replies, updateApplicationContext.
# Not supported in the Simulator, per Apple's documentation of each method: transferFile and transferUserInfo.
# Test those on paired devices. See watch-link.md next to this script.
set -uo pipefail
label=com.apple.appconduitd
note_name=sim-watch-link.json
usage() { sed -n '4,6p' "$0" | sed 's/^# *//' >&2; exit 64; }
die() { echo "$*" >&2; exit 1; }

mode=start
case "${1:-}" in --status) mode=status; shift ;; --undo) mode=undo; shift ;; -*) usage ;; esac
[ $# -eq 2 ] || usage
phone=$1 watch=$2

# ---- Checks. Nothing is changed unless every one passes.
info=$(xcrun simctl list -j | python3 -c '
import json, sys
data, phone, watch = json.load(sys.stdin), sys.argv[1], sys.argv[2]
def fail(message): print(message, file=sys.stderr); sys.exit(1)
if phone == watch: fail("the two UUIDs are the same")
found = {d["udid"]: (runtime, d) for runtime, devices in data["devices"].items() for d in devices}
for udid in (phone, watch):
    if udid not in found: fail("no simulator with UUID " + udid)
roots = {r["identifier"]: r for r in data["runtimes"]}
rows = []
for udid, kind in ((phone, "iPhone"), (watch, "Watch")):
    runtime, device = found[udid]
    name = device["name"]
    if kind not in device["deviceTypeIdentifier"]:
        fail("%s (%s) is not an %s; give the iPhone first, then the Watch" % (udid, name, kind))
    if device["state"] != "Booted": fail("%s (%s) is not booted" % (udid, name))
    r = roots.get(runtime)
    if not r: fail("runtime %s of %s is not installed" % (runtime, udid))
    rows.append("\t".join((name, r["runtimeRoot"], r["version"], r["buildversion"])))
if not any(p["phone"]["udid"] == phone and p["watch"]["udid"] == watch for p in data["pairs"].values()):
    fail("%s and %s are not paired with each other (see: xcrun simctl list pairs)" % (phone, watch))
print("\n".join(rows))
' "$phone" "$watch") || exit 1
IFS=$'\t' read -r phone_name phone_root phone_version phone_build <<< "$(sed -n 1p <<< "$info")"
IFS=$'\t' read -r watch_name watch_root watch_version watch_build <<< "$(sed -n 2p <<< "$info")"
phone_domain=user/501 watch_domain=system
phone_plist="$phone_root/System/Library/NanoLaunchDaemons/$label.plist"
watch_plist="$watch_root/System/Library/NanoLaunchDaemonsAltAccount/$label.plist"
for f in "$phone_plist" "$watch_plist"; do [ -f "$f" ] || die "missing $f; this runtime is laid out differently"; done
case "$phone_version $watch_version" in "27.3 27.3") ;; *) echo "note: made for iOS/watchOS 27.3; these run $phone_version and $watch_version" >&2 ;; esac

tmpdir() { local d; d=$(xcrun simctl getenv "$1" TMPDIR) && [ -d "$d" ] || die "cannot find the tmp folder of $1"; echo "${d%/}"; }
phone_tmp=$(tmpdir "$phone") || exit 1
watch_tmp=$(tmpdir "$watch") || exit 1

state() { # UUID domain -> running | loaded | absent
    local out
    out=$(xcrun simctl spawn "$1" launchctl print "$2/$label" 2>/dev/null) || { echo absent; return; }
    if grep -qE '^[[:space:]]+pid = [0-9]+' <<< "$out"; then echo running; else echo loaded; fi
}
setting() { # UUID domain -> enabled | disabled | none
    local line
    line=$(xcrun simctl spawn "$1" launchctl print-disabled "$2" 2>/dev/null | grep -F "\"$label\" =>") || { echo none; return; }
    case "$line" in *enabled*) echo enabled ;; *) echo disabled ;; esac
}
noted() { [ -f "$1/$note_name" ]; }
by_script() { if noted "$1"; then echo ", started by this script"; fi; }
report() {
    echo "iPhone $phone_name ($phone, iOS $phone_version $phone_build): $(state "$phone" $phone_domain)$(by_script "$phone_tmp")"
    echo "Watch  $watch_name ($watch, watchOS $watch_version $watch_build): $(state "$watch" $watch_domain)$(by_script "$watch_tmp")"
}

# ---- Every change pushes the command that reverses it; on failure they run newest first.
undo_stack=()
push() { undo_stack+=("$1"); }
# Each entry is "<function> '<UUID>' ...". A note is only removed if every reversal on its simulator succeeded;
# otherwise it stays, so --undo can finish the job.
roll_back() {
    local i entry udid failed=" "
    for ((i = ${#undo_stack[@]} - 1; i >= 0; i--)); do
        entry=${undo_stack[i]}; udid=${entry#* \'}; udid=${udid%%\'*}
        if [ "${entry%% *}" = drop_note ] && [[ "$failed" == *" $udid "* ]]; then
            echo "keeping the note on $udid, so --undo can finish the job" >&2; continue
        fi
        eval "$entry" || { failed="$failed$udid "; echo "could not undo: $entry" >&2; }
    done
    undo_stack=()
}
fail_and_roll_back() { trap '' INT TERM HUP; echo "$1; putting back what this run changed" >&2; roll_back; report >&2; exit 1; }

lock_dir="$phone_tmp/sim-watch-link.lock"
mkdir "$lock_dir" 2>/dev/null || die "another sim-watch-link run is using $phone (remove $lock_dir if none is)"
trap 'rmdir "$lock_dir" 2>/dev/null' EXIT
trap 'fail_and_roll_back "interrupted"' INT TERM HUP

restore_setting() { # UUID domain previous-setting
    [ "$3" = enabled ] || xcrun simctl spawn "$1" launchctl disable "$2/$label"
}
drop_note() { rm -f "$2/$note_name" "$2/$note_name.new"; } # UUID tmp
bootout_if_loaded() { # UUID domain. Only registered for a simulator where the service was not loaded beforehand.
    [ "$(state "$1" "$2")" = absent ] || xcrun simctl spawn "$1" launchctl bootout "$2/$label"
}
write_note() { # tmp domain previous-setting status
    printf '{"label": "%s", "domain": "%s", "settingBefore": "%s", "status": "%s", "at": "%s"}\n' \
        "$label" "$2" "$3" "$4" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$1/$note_name.new" && mv -f "$1/$note_name.new" "$1/$note_name"
}
start_one() { # UUID domain plist tmp. Precondition: the service is not loaded on this simulator.
    local was; was=$(setting "$1" "$2")
    # Register every reversal before making its change, so an interruption in the middle is reversed too.
    push "drop_note '$1' '$4'"
    write_note "$4" "$2" "$was" starting || fail_and_roll_back "could not write $4/$note_name"
    push "restore_setting '$1' '$2' '$was'"
    if [ "$was" != enabled ]; then
        xcrun simctl spawn "$1" launchctl enable "$2/$label" || fail_and_roll_back "could not enable $label on $1"
    fi
    push "bootout_if_loaded '$1' '$2'"
    xcrun simctl spawn "$1" launchctl bootstrap "$2" "$3" || fail_and_roll_back "could not load $label on $1"
    restore_setting "$1" "$2" "$was" || fail_and_roll_back "could not put back the enable setting on $1"
    write_note "$4" "$2" "$was" started || fail_and_roll_back "could not update $4/$note_name"
}

case $mode in
status)
    report
    ;;
start)
    phone_state=$(state "$phone" $phone_domain) watch_state=$(state "$watch" $watch_domain)
    for s in "$phone_state:$phone" "$watch_state:$watch"; do
        [ "${s%%:*}" = loaded ] && die "$label is loaded but not running on ${s#*:}; not touching it (see --status)"
    done
    [ "$phone_state" = running ] || start_one "$phone" $phone_domain "$phone_plist" "$phone_tmp"
    [ "$watch_state" = running ] || start_one "$watch" $watch_domain "$watch_plist" "$watch_tmp"
    sleep "${SIM_WATCH_LINK_SETTLE:-2}"
    for d in "$phone:$phone_domain" "$watch:$watch_domain"; do
        [ "$(state "${d%%:*}" "${d#*:}")" = running ] || fail_and_roll_back "$label did not start on ${d%%:*}"
    done
    undo_stack=()
    report
    echo "Now quit and relaunch the apps on both simulators."
    ;;
undo)
    for d in "$phone:$phone_domain:$phone_tmp" "$watch:$watch_domain:$watch_tmp"; do
        IFS=: read -r udid domain tmp <<< "$d"
        if noted "$tmp"; then
            bootout_if_loaded "$udid" "$domain" || die "could not stop $label on $udid; its note is kept"
            restore_setting "$udid" "$domain" "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("settingBefore", "disabled"))' "$tmp/$note_name")" \
                || die "could not put back the enable setting on $udid; its note is kept"
            rm -f "$tmp/$note_name" "$tmp/$note_name.new"
        else
            echo "$udid: not started by this script since the last boot; leaving it as it is"
        fi
    done
    report
    ;;
esac
