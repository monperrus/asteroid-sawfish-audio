#!/bin/sh
# Play the Tetris theme on the Sawfish speaker.
#
# Prerequisites on the watch: audio-up.sh has run, PulseAudio is up with the
# droid card, and /var/lib/audio-test/tetris.wav exists. Run as user ceres.
#
# The final step is manual: the vendor HAL only attempts the TFA98xx
# SpeakerBoost startup at adev_open, when no stream and therefore no bit clock
# exists, so SBSL never gets set and the output stage never switches on.
# tfa-speakerboost.py sets it while the stream is running and restores
# SYS_CTRL afterwards. Keep the volume moderate: SpeakerBoost is the speaker's
# excursion and thermal protection and its state is not verified here. The
# proper fix is a kernel patch so a clock exists before the HAL initialises.
set -u
export XDG_RUNTIME_DIR=/run/user/1000
VOL=${1:-55%}
SONG=${2:-/var/lib/audio-test/tetris.wav}

pactl set-sink-mute sink.primary 0 >/dev/null 2>&1
pactl set-sink-volume sink.primary "$VOL"
pactl list sinks | grep -m1 -A7 'Name: sink.primary' | grep -m1 Volume

gst-launch-1.0 -q filesrc location="$SONG" ! wavparse ! audioconvert \
    ! audioresample ! pulsesink >/dev/null 2>&1 &
PID=$!
sleep 2                      # let the backend start and clock the amplifier
python3 "$(dirname "$0")/tfa-speakerboost.py" 28
wait $PID 2>/dev/null
echo "done"
