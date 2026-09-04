# asteroid-sawfish-audio

Working speaker and microphone on the Huawei Watch 2 (`sawfish`) running
[AsteroidOS](https://asteroidos.org/), which ships with both non-functional.

This repository contains the step-by-step procedure, the tools it needs, and
the same fixes packaged as patches for
[AsteroidOS/meta-smartwatch](https://github.com/AsteroidOS/meta-smartwatch),
proposed upstream as
[meta-smartwatch#345](https://github.com/AsteroidOS/meta-smartwatch/pull/345).

Both the speaker and the microphone work. The microphone needs nothing beyond
bringing the sound card up. The speaker additionally needs one manual step per
playback, until the remaining kernel-side issue described in
[meta-sawfish-patches/](meta-sawfish-patches/) is resolved.

Everything below assumes `adb` access to the watch as root, which is the
default for `adb shell`, and a host with `fastboot`.

## Licensing

The tools and documentation are MIT licensed (see `LICENSE`). The files under
`meta-sawfish-patches/recipes-kernel/` are patches against the Linux kernel
and are therefore GPL-2.0, like the code they modify.

---

## Step 0 — Prerequisites, once per watch

### 0.1 Correct the i2c udev rule

The speaker is driven by an NXP TFA98xx smart amplifier on **i2c-5, address
0x34**, which the vendor audio HAL drives directly through `/dev/i2c-5`.
PulseAudio runs as user `ceres`, so that node must be reachable by the `audio`
group. The shipped rule targets `i2c-2`, which does not exist on this board.

Permanent fix, in `meta-sawfish/recipes-android/android/android/60-i2c.rules`:

```text
KERNEL=="i2c-5", GROUP="audio", MODE="0660"
```

Until that is rebuilt, apply it live each boot (`audio-up.sh` does this for
you):

```sh
adb shell 'chmod 0666 /dev/i2c-5'
```

Without this the HAL fails with `lxI2cInit: Can't open i2c bus:/dev/i2c-5`
and PulseAudio comes up with no audio devices at all.

### 0.2 Flash the devicetree fix

The sound node inherits `qcom,msm-afe-clk-ver = <1>` from a Qualcomm
reference include, which forces the legacy AFE clock API. The Q6 firmware
rejects that API's internal-codec-clock parameter, so the codec core clock
never starts and **nothing** works: no speaker, no microphone. Setting the
value to `2` selects `afe_set_lpass_clock_v2()`.

First save a rollback image and confirm it matches what is flashed:

```sh
adb exec-out 'dd if=/dev/disk/by-partlabel/boot bs=1M count=12' > boot-stock.img
```

Then patch and flash:

```sh
python3 patch-afe-clk-ver.py boot-stock.img boot-afev2.img
adb reboot bootloader
fastboot boot boot-afev2.img            # try it first, writes nothing
fastboot flash boot boot-afev2.img      # then make it permanent
fastboot reboot
```

`patch-afe-clk-ver.py` edits the one 32-bit value in the devicetree appended
to the kernel and recomputes the boot header digest. Nothing moves, so the
whole diff is 21 bytes. Roll back at any time with:

```sh
fastboot flash boot boot-stock.img
```

Confirm afterwards:

```sh
adb shell 'od -An -tu4 --endian=big /proc/device-tree/soc/sound/qcom,msm-afe-clk-ver'
# expect: 2
```

The proper form of this change for AsteroidOS is a devicetree source patch in
the kernel recipe; see [meta-sawfish-patches/](meta-sawfish-patches/).

---

## Step 1 — Bring the sound card up, once per boot

There is no sound card after boot. It has to be created, and the order
matters.

```sh
adb push audio-up.sh alsa-ctl.py tfa-status.py tfa-speakerboost.py play-tetris.sh /tmp/
adb shell 'chmod 0755 /tmp/*.sh /tmp/*.py; /tmp/audio-up.sh'
```

What `audio-up.sh` does, and why each step is required:

1. **Start `lte-rmtfs.service`.** The Q6 needs an EFS storage server before it
   boots, or it fails EFS bring-up and enters a restart loop.
2. **Run `lte-modem-arm`.** Sets `restart_level=RELATED` so a modem crash is
   contained instead of resetting the whole watch, then copies the modem
   firmware from the stock `modem` partition into `/lib/firmware`.
3. **`echo 1 > /sys/kernel/boot_adsp/boot`.** This is the critical one. The
   audio codec's SPMI probe refuses to run until APR reports the Q6 image
   `LOADED`, and the *only* code path that sets that flag is the ADSP
   loader's own `subsystem_get("modem")`. So the modem must be booted **by
   this write**, not by anything else. If something else booted the modem
   earlier in the same uptime, APR is left at `UP` rather than `DOWN`, this
   write becomes a silent no-op, and the card will never appear. Reboot and
   start over if that happens.
4. **Bind the codec:** `echo msm8x16_wcd_codec-14 > /sys/bus/spmi/drivers/wcd-spmi-core/bind`.
   Binding this one triggers a deferred-probe retry that binds `-13` by
   itself, and the codec then registers. Nothing re-runs the deferred probes
   on its own this late in boot, which is why the bind is manual.
5. **Bind the card:** `echo 7702000.sound > /sys/bus/platform/drivers/msm8952-asoc-wcd/bind`.
6. **`chmod 0666 /dev/i2c-5`** (step 0.1).

Verify:

```sh
adb shell 'cat /proc/asound/cards'
# 0 [msm8909pm8916sn]: msm8909-pm8916- - msm8909-pm8916-snd-card

adb shell 'dmesg | grep -c ADSP_EBADPARAM'
# 0   -- anything else means step 0.2 is not in effect
```

Harmless messages you will see and can ignore: `AFE_TOPOLOGY_CAL not
initialized for this port 4102`, `cal_block not found`, `no dapm match for
VOICEMMODE...`, `no sink widget found for WSA_SPK_OUT`, `regulator not
found:cdc-vdd-spkdrv`, `codec dai ... failed`.

---

## Step 2 — Start PulseAudio

PulseAudio starts at boot, before the card exists, so it comes up with only a
null sink. Restart it now that the card is there:

```sh
adb shell 'for p in $(ps -A -o pid,comm | grep pulseaudio | awk "{print \$1}"); do kill -9 $p; done
            rm -f /run/user/1000/pulse/pid
            su ceres -c "export XDG_RUNTIME_DIR=/run/user/1000; systemctl --user start pulseaudio.service"'
```

Verify:

```sh
adb shell 'su ceres -c "export XDG_RUNTIME_DIR=/run/user/1000; pactl list sinks short; pactl list sources short"'
# 0  sink.primary       module-droid-card.c  s16le 2ch 48000Hz
# 1  sink.low_latency   module-droid-card.c  s16le 2ch 48000Hz
# 2  source.droid       module-droid-card.c  s16le 1ch 44100Hz
```

If you get `auto_null` instead, `module-droid-card` failed: check step 0.1.

**The microphone works from here on.** No further steps.

```sh
adb shell 'su ceres -c "export XDG_RUNTIME_DIR=/run/user/1000; \
  gst-launch-1.0 -q pulsesrc device=source.droid ! audioconvert ! audioresample \
  ! audio/x-raw,rate=16000,channels=1 ! wavenc ! filesink location=/tmp/rec.wav"'
```

---

## Step 3 — Play sound on the speaker

Audio only works for user `ceres`. A root `adb shell` cannot use PulseAudio.

```sh
python3 tetris.py
adb push tetris.wav /var/lib/audio-test/
adb shell 'su ceres -c "/tmp/play-tetris.sh 55%"'
```

`play-tetris.sh` starts the file playing, waits two seconds for the backend to
start clocking the amplifier, then runs `tfa-speakerboost.py`, which is the
manual step: it sets the amplifier's `SBSL` (SpeakerBoost startup) bit over
i2c and restores `SYS_CTRL` when the song ends.

That bit is needed because the vendor HAL only attempts SpeakerBoost startup
once, at `adev_open`, when no stream and therefore no bit clock exists. It
never retries, so the amplifier stays configured but switched off. Setting
`SBSL` while a stream is running brings the output stage up.

The amplifier latches `SBSL` until it powers down, so the script's write-back
may not clear it immediately; it reports when that happens. The amplifier
powers itself down when playback stops, which clears the bit, so no cleanup
is needed.

To play anything else, pass the file:

```sh
adb shell 'su ceres -c "/tmp/play-tetris.sh 55% /var/lib/audio-test/other.wav"'
```

### Keep the volume moderate

SpeakerBoost is the speaker's excursion and thermal protection. Setting
`SBSL` by hand starts the amplifier without verifying that the speaker model
from `/system/etc/Tfa98xx.cnt` is resident, so the protection state is
unknown. Runs of 15 to 30 seconds at 15% to 60% volume produced no fault of
any kind, but treat high volume as untested.

### Checking the amplifier

```sh
adb shell 'python3 /tmp/tfa-status.py now'
```

Read the status flags as:

| Flag | Meaning if set |
| --- | --- |
| `VDDS` | supply present |
| `PLLS` | amplifier PLL locked, i.e. it is receiving a bit clock |
| `CLKS` | clocks stable |
| `AREFS` | internal references up |
| `SWS` | output stage switching |
| `AMPS` | amplifier enabled |
| `ACS` | **cold start still required** |
| `SPKS` | speaker error |
| `OCDS` | over current |
| `OTDS` `OVDS` `UVDS` | set means *no* thermal / over-voltage / under-voltage fault |

Working playback looks like `PLLS CLKS AREFS SWS AMPS` set, `ACS` clear, and
no `SPKS`, `OCDS` or `CLIPS`. Idle, the amplifier sits powered down with
`POWERDOWN=1`, which is normal.

---

## Two things that must never be done

- **Never write to `/sys/bus/platform/drivers/msm8952-asoc-wcd/unbind`.** The
  machine driver's remove path dereferences NULL, oopses, and leaves the card
  half-torn-down. Rebinding then fails and reading the stale card hangs, so
  it costs a reboot.
- **Never unbind `msm8x16_wcd_codec-13` or `-14`.** The codec driver's
  registration counter is a static that `remove` never decrements, so the
  codec can never re-register until reboot. Only ever bind devices that are
  currently unbound.

---

## Files

| File | What it does |
| --- | --- |
| `audio-up.sh` | Step 1. Brings the card up from a fresh boot. Run as root. |
| `play-tetris.sh` | Step 3. Plays a file, including the `SBSL` step. Run as `ceres`. |
| `tfa-speakerboost.py` | Sets the amplifier's `SBSL` bit during playback, then restores `SYS_CTRL`. |
| `tfa-status.py` | Reads the amplifier status flags over i2c, read-only. |
| `alsa-ctl.py` | List/get/set ALSA mixer controls by raw ioctl. The image ships no `amixer`. |
| `extpa-refcount.py` | Parks the machine driver's `quat_mi2s_clk_ref` counter. Debugging only. |
| `patch-afe-clk-ver.py` | Step 0.2. Patches the devicetree inside a boot image. |
| `tetris.py` | Generates `tetris.wav`, a chiptune Tetris theme. Stdlib only. |
| `meta-sawfish-patches/` | The same fixes as proper AsteroidOS recipe patches, proposed upstream as [meta-smartwatch#345](https://github.com/AsteroidOS/meta-smartwatch/pull/345). |

## Verifying end to end without listening

Record from the watch's own microphone while it plays, then look for the
melody. This is how the speaker was confirmed:

```sh
adb pull /tmp/rec.wav
python3 - <<'PY'
import wave, struct, math
w = wave.open("rec.wav"); sr = w.getframerate()
x = list(struct.unpack("<%dh" % (w.getnframes()), w.readframes(w.getnframes())))
def goertzel(seg, f):
    k = 2.0 * math.cos(2.0 * math.pi * f / sr); s1 = s2 = 0.0
    for v in seg:
        s0 = v + k * s1 - s2; s2, s1 = s1, s0
    return math.sqrt(abs(s1*s1 + s2*s2 - k*s1*s2)) / len(seg)
notes = {'A4':440,'B4':493.88,'C5':523.25,'D5':587.33,'E5':659.26,'F5':698.46,'G5':784,'A5':880}
win = int(0.12 * sr)
for i in range(0, len(x) - win, win):
    seg = x[i:i+win]
    if math.sqrt(sum(v*v for v in seg)/len(seg)) < 40: continue
    print(max(notes, key=lambda n: goertzel(seg, notes[n])), end=" ")
PY
```
