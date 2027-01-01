#!/bin/sh
# Install the audio on/off unit on the watch over adb (root adb shell) and
# switch audio on through it. Run from the repository root: on-off/install.sh
# Not enabled at boot: audio stays off after every boot until an app starts it
# (watch-audio-ensure); watch-audio-idle.timer (ceres) stops it after 3 min idle.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
lib=/usr/local/lib/watch-audio
[ "$(adb get-state 2>/dev/null)" = device ] || { echo "install: no watch on adb" >&2; exit 1; }

adb shell "umask 022; mkdir -p $lib/pulse /etc/polkit-1/rules.d"
adb push "$here/watch-audio-up" "$here/watch-audio-down" "$here/watch-audio-ensure" "$here/watch-audio-idle" "$here/tfa-mark-cold" \
    "$here/check.sh" "$here/power-probe" \
    "$here/../audio-up.sh" "$lib/" >/dev/null
adb push "$here/../pulse/50-asteroid-no-idle-exit.conf" "$lib/pulse/" >/dev/null
adb push "$here/watch-audio.service" /etc/systemd/system/watch-audio.service >/dev/null
adb push "$here/50-watch-audio.rules" /etc/polkit-1/rules.d/50-watch-audio.rules >/dev/null
adb shell "mkdir -p /home/ceres/.config/systemd/user"
adb push "$here/watch-audio-idle.service" "$here/watch-audio-idle.timer" /home/ceres/.config/systemd/user/ >/dev/null
# this adbd exits 0 whatever the command did: check the printed state instead
state=$(adb shell "chown -R root:root $lib /etc/systemd/system/watch-audio.service /etc/polkit-1/rules.d/50-watch-audio.rules
  chmod -R go-w $lib  # adb push gives everyone the owner's rights, and root runs these
  chmod 755 $lib/watch-audio-up $lib/watch-audio-down $lib/watch-audio-ensure $lib/watch-audio-idle $lib/tfa-mark-cold $lib/power-probe
  chown ceres:ceres /home/ceres/.config/systemd/user/watch-audio-idle.service /home/ceres/.config/systemd/user/watch-audio-idle.timer
  runuser -u ceres -- env XDG_RUNTIME_DIR=/run/user/1000 systemctl --user daemon-reload
  runuser -u ceres -- env XDG_RUNTIME_DIR=/run/user/1000 systemctl --user enable --now watch-audio-idle.timer >/dev/null 2>&1
  chmod 644 /etc/systemd/system/watch-audio.service /etc/polkit-1/rules.d/50-watch-audio.rules
  systemctl daemon-reload; systemctl start watch-audio.service; systemctl is-active watch-audio.service" | tr -d '\r' | tail -n 1)
[ "$state" = active ] || { echo "install: watch-audio.service is '$state'" >&2; exit 1; }
echo "installed; audio on (systemctl stop watch-audio.service turns it off)"
