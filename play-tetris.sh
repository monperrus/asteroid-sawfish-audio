#!/bin/sh
# Play the Tetris theme on the Sawfish speaker.
#
# Prerequisites on the watch: audio-up.sh has run, PulseAudio is up with the
# droid card, and /var/lib/audio-test/tetris.wav exists. Run as user ceres.
#
# Silent after the card was stopped and started without watch-audio.service: README,
# "When the speaker is silent".
set -u
export XDG_RUNTIME_DIR=/run/user/1000
VOL=${1:-55%}
SONG=${2:-/var/lib/audio-test/tetris.wav}

pactl set-sink-mute sink.primary 0 >/dev/null 2>&1
pactl set-sink-volume sink.primary "$VOL"
pactl list sinks | grep -m1 -A7 'Name: sink.primary' | grep -m1 Volume

gst-launch-1.0 -q filesrc location="$SONG" ! wavparse ! audioconvert \
    ! audioresample ! pulsesink >/dev/null 2>&1
echo "done"
