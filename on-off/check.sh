#!/bin/sh
# On-watch check of watch-audio.service, run as root: `sh check.sh [CYCLES]`.
# Switches the unit as ceres (as the quick panel does, through polkit) CYCLES
# times off and on, and prints PASS/FAIL per check. Leaves audio on.
set -u
S=/sys/bus/msm_subsys/devices/subsys2
n=${1:-3}
fails=0
as_ceres() { runuser -u ceres -- env XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus "$@"; }
tile() { as_ceres dconf read /desktop/asteroid/quickpanel/watch-audio-state; }  # what the quick panel shows
verdict() {  # name, expected, actual
    if [ "$2" = "$3" ]; then
        echo "PASS $1"
    else
        echo "FAIL $1: want '$2', got '$3'"
        fails=$((fails + 1))
    fi
}
oops0=$(dmesg | grep -c -i -E 'oops|unable to handle')
c=1
while [ "$c" -le "$n" ]; do
    as_ceres systemctl stop watch-audio.service
    verdict "cycle $c off (ceres via polkit)" "OFFLINE inactive 'inactive'" \
        "$(cat $S/state) $(systemctl is-active watch-audio.service) $(tile)"
    if as_ceres pactl list short sources >/dev/null 2>&1; then spawned=yes; else spawned=no; fi
    verdict "cycle $c off: pactl does not autospawn PulseAudio" "no 0" "$spawned $(pgrep -x pulseaudio | wc -l)"
    as_ceres systemctl start watch-audio.service
    verdict "cycle $c on (ceres via polkit)" "ONLINE active 1 'active'" \
        "$(cat $S/state) $(systemctl is-active watch-audio.service) $(as_ceres pactl list short sources | grep -c source.droid) $(tile)"
    verdict "cycle $c on: the amplifier switches on with a stream" 0 \
        "$(sleep 7; "$(dirname "$0")/tfa-mark-cold" --check >/dev/null 2>&1; echo $?)"
    c=$((c + 1))
done
verdict "modem crash_count" 0 "$(cat $S/crash_count)"
verdict "oops count in dmesg" "$oops0" "$(dmesg | grep -c -i -E 'oops|unable to handle')"
if as_ceres systemctl start systemd-tmpfiles-clean.service 2>/dev/null; then
    verdict "polkit: ceres may not start systemd-tmpfiles-clean.service" denied allowed
else
    verdict "polkit: ceres may not start systemd-tmpfiles-clean.service" denied denied
fi
if [ "$fails" -eq 0 ]; then
    echo "ALL PASS"
else
    echo "$fails FAILED"
    exit 1
fi
