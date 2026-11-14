#!/bin/sh
# Bring up the Sawfish (Huawei Watch 2) sound card from a fresh boot.
# See ../plan-kernel-audio.md. Run as root on the watch.
#
# The codec's SPMI probe refuses to run until APR reports the Q6 image
# LOADED, and only adsp-loader's own subsystem_get("modem") sets that. So the
# modem must be booted *by* /sys/kernel/boot_adsp/boot, not by anything else.
set -u
SUB=/sys/bus/msm_subsys/devices/subsys2
say() { echo "== $*"; }

say "0. preconditions"
[ -e /proc/asound/cards ] || { echo "no ALSA"; exit 1; }
mount -t debugfs none /sys/kernel/debug 2>/dev/null

say "1. rmtfs (EFS server) must serve before the modem boots"
systemctl start lte-rmtfs.service || exit 1

say "2. arm: restart_level=RELATED + firmware from the stock modem partition"
/usr/local/bin/lte-modem-arm || exit 1

say "3. boot the Q6 via adsp-loader so APR reports the image LOADED"
echo 1 > /sys/kernel/boot_adsp/boot
i=0
while [ "$(cat $SUB/state)" != ONLINE ]; do
    i=$((i + 1)); [ $i -gt 40 ] && { echo "modem never came ONLINE"; exit 1; }
    sleep 1
done
echo "modem=$(cat $SUB/state) crash_count=$(cat $SUB/crash_count)"

say "4. bind the codec (binding core1 auto-probes core0), then the card"
echo msm8x16_wcd_codec-14 > /sys/bus/spmi/drivers/wcd-spmi-core/bind 2>/dev/null
echo msm8x16_wcd_codec-13 > /sys/bus/spmi/drivers/wcd-spmi-core/bind 2>/dev/null
cat /sys/kernel/debug/asoc/codecs
i=0
while [ ! -e /sys/devices/platform/soc/7702000.sound/driver ] && [ $i -lt 5 ]; do
    echo 7702000.sound > /sys/bus/platform/drivers/msm8952-asoc-wcd/bind 2>/dev/null
    i=$((i + 1)); sleep 1
done
# The driver link appears before ALSA registers the card: wait for the card.
i=0
while ! grep -q '^ *[0-9]' /proc/asound/cards && [ $i -lt 10 ]; do
    i=$((i + 1)); sleep 0.5
done
cat /proc/asound/cards

say "5. the TFA98xx amplifier is on i2c-5; PulseAudio runs as ceres"
chmod 0666 /dev/i2c-5

# With the card bound, PulseAudio segfaults on its 20 s idle exit and
# Restart=on-failure respawns it forever -- a loop that costs ~19 s of blocked
# suspend per minute. Must be in place before PulseAudio is restarted.
say "6. stop PulseAudio exiting on idle (battery: see README, 'Battery')"
DROPIN=/etc/pulse/daemon.conf.d/50-asteroid-no-idle-exit.conf
SRC="$(dirname "$0")/pulse/50-asteroid-no-idle-exit.conf"
mkdir -p "$(dirname "$DROPIN")"
if [ -e "$SRC" ]; then
    # Running from a checkout: install the documented copy.
    cp "$SRC" "$DROPIN"
elif ! grep -qs '^exit-idle-time' "$DROPIN"; then
    # This script is normally pushed to the watch on its own, without the rest
    # of the repository, so it has to be able to write the setting itself.
    cat > "$DROPIN" <<'EOF'
# Installed by audio-up.sh. Canonical copy, with the full explanation, is
# pulse/50-asteroid-no-idle-exit.conf in the asteroid-sawfish-audio repo.
#
# PulseAudio segfaults on its 20 s idle exit once the droid card is bound, and
# the user unit's Restart=on-failure respawns it forever.
exit-idle-time = -1
EOF
fi
grep -h '^exit-idle-time' "$DROPIN" 2>/dev/null \
    || echo "warning: could not install $DROPIN -- expect a respawn loop"

exit 0
