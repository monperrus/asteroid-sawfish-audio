#!/bin/sh
# watch-audio-ensure and watch-audio-idle on the host, with stub systemctl, pactl,
# dconf, date and timeout. Prints "ok" or the failures and exits 1.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
mkdir "$t/bin"
# State files: unit (active/inactive), pulse (up/down), streams (sink-input lines),
# soundoff (true/false), now (epoch), log (systemctl calls).
cat >"$t/bin/systemctl" <<'STUB'
#!/bin/sh
echo "$*" >>"$T/log"
case "$1 $2" in
"is-active -q") case "$3" in lte-*) [ "$(cat "$T/lte")" = active ] ;; *) [ "$(cat "$T/unit")" = active ] ;; esac ;;
"start "*) [ "$(cat "$T/startable")" = yes ] || exit 1; echo active >"$T/unit"; echo up >"$T/pulse" ;;
"stop "*) echo inactive >"$T/unit"; echo down >"$T/pulse" ;;
esac
STUB
cat >"$t/bin/pactl" <<'STUB'
#!/bin/sh
[ "$(cat "$T/pulse")" = up ] || exit 1
case "$*" in
"list short sink-inputs") cat "$T/streams" ;;
esac
exit 0
STUB
# shellcheck disable=SC2016 # $T expands in the stub
printf '#!/bin/sh\ncat "$T/soundoff"\n' >"$t/bin/dconf"
# shellcheck disable=SC2016
printf '#!/bin/sh\ncat "$T/now"\n' >"$t/bin/date"
printf '#!/bin/sh\nshift; exec "$@"\n' >"$t/bin/timeout"
printf '#!/bin/sh\n:\n' >"$t/bin/sleep"
chmod +x "$t/bin/"*
export T="$t" PATH="$t/bin:$PATH" XDG_RUNTIME_DIR="$t"
fail=0
check() { if [ "$2" != "$3" ]; then echo "FAIL $1: got '$2', want '$3'"; fail=1; fi; }
reset() { echo inactive >"$t/lte"; echo "$1" >"$t/unit"; echo "$2" >"$t/pulse"; echo false >"$t/soundoff"; echo yes >"$t/startable"
	: >"$t/streams"; : >"$t/log"; echo 1000 >"$t/now"; rm -f "$t/watch-audio-idle"; }
ensure() { sh "$here/watch-audio-ensure" 30 2>/dev/null && echo 0 || echo $?; }
idle() { sh "$here/watch-audio-idle" 180 >/dev/null; }

reset active up;     check "ensure: already on" "$(ensure)" 0
check "ensure: already on starts nothing" "$(grep -c start "$t/log" || true)" 0
reset inactive down; check "ensure: comes up" "$(ensure)" 0
check "ensure: unit started" "$(cat "$t/unit")" active
reset inactive down; echo no >"$t/startable"; check "ensure: start fails" "$(ensure)" 1
reset inactive down; echo true >"$t/soundoff"; check "ensure: sound switched off" "$(ensure)" 2
check "ensure: switched off starts nothing" "$(cat "$t/unit")" inactive

reset active up; idle; echo 1179 >"$t/now"; idle
check "idle: 179 s keeps it" "$(cat "$t/unit")" active
echo 1180 >"$t/now"; idle; check "idle: 180 s stops it" "$(cat "$t/unit")" inactive
reset active up; idle; echo "3 0 67 protocol-native.c float32le" >"$t/streams"; echo 1100 >"$t/now"; idle
: >"$t/streams"; echo 1200 >"$t/now"; idle; echo 1379 >"$t/now"; idle
check "idle: a stream restarts the count" "$(cat "$t/unit")" active
reset active up; echo "3 0 67 protocol-native.c float32le" >"$t/streams"; echo 9999 >"$t/now"; idle
check "idle: never while a stream exists" "$(cat "$t/unit")" active
reset active down; idle; echo 9999 >"$t/now"; idle
check "idle: PulseAudio not answering counts as busy" "$(cat "$t/unit")" active
reset active up; echo active >"$t/lte"; idle; echo 9999 >"$t/now"; idle
check "idle: never while LTE runs (it shares the Q6)" "$(cat "$t/unit")" active
reset inactive down; idle; check "idle: unit down, nothing done" "$(grep -c stop "$t/log" || true)" 0

[ "$fail" = 0 ] && echo ok
exit "$fail"
