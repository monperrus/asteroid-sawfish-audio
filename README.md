# asteroid-sawfish-audio

Working speaker and microphone on the Huawei Watch 2 (`sawfish`) running
[AsteroidOS](https://asteroidos.org/), which ships with both non-functional.

This repository contains the step-by-step procedure, the tools it needs, and
the same fixes packaged as patches for
[AsteroidOS/meta-smartwatch](https://github.com/AsteroidOS/meta-smartwatch).
The devicetree fix and the i2c udev rule are **merged upstream** as
[meta-smartwatch#345](https://github.com/AsteroidOS/meta-smartwatch/pull/345)
(2026-10-27): a `sawfish` image built after that date already has both, and
Step 0 below is only for older images. Check with the `od` command at the end
of 0.2; `2` (or no such file) means the image is fixed.

Both the speaker and the microphone work once the sound card is up (step 1; the
speaker needs step 4's unit from the second time on, see step 3). Audio can be
switched off again without a reboot, to save battery, and back on (step 4).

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

On images built from meta-smartwatch after #345 the property is deleted from
the board overlay, so the file is absent and the driver defaults to V2; this
step is not needed there. The source patch is in
[meta-sawfish-patches/](meta-sawfish-patches/).

---

## Step 1 — Bring the sound card up, once per boot

There is no sound card after boot. It has to be created, and the order
matters.

```sh
adb push audio-up.sh alsa-ctl.py tfa-status.py play-tetris.sh /tmp/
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
4. **Bind the codec, then the card.**
   `echo msm8x16_wcd_codec-14 > /sys/bus/spmi/drivers/wcd-spmi-core/bind`:
   binding this one triggers a deferred-probe retry that binds `-13` by
   itself, and the codec then registers. Nothing re-runs the deferred probes
   on its own this late in boot, which is why the bind is manual. Then
   `echo 7702000.sound > /sys/bus/platform/drivers/msm8952-asoc-wcd/bind`.
5. **`chmod 0666 /dev/i2c-5`** (step 0.1).
6. **Install `/etc/pulse/daemon.conf.d/50-asteroid-no-idle-exit.conf`.**
   Without it PulseAudio enters a respawn loop as soon as the card exists, at
   a cost of roughly three times the watch's idle power. See
   [Battery](#battery). The script writes the file itself if the repo's
   `pulse/` directory is not beside it, which is the normal case when only
   `audio-up.sh` was pushed to the watch.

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
null sink. Restart it now that the card is there — but only after step 6 of
`audio-up.sh` has installed `50-asteroid-no-idle-exit.conf`, or PulseAudio
enters a respawn loop that burns the battery (see [Battery](#battery)):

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

### When the speaker is silent: a warm amplifier

The amplifier's output stage switches on only when its `SBSL` (SpeakerBoost
startup) bit is set. The vendor HAL sets it at the end of its complete start,
after loading the speaker model, and it runs that start only when it opens a
stream and finds the amplifier cold (status bit `ACS`; it then logs
`coldstart`). The amplifier was cold at the first start of the card after a
boot. When the card is stopped and started again, the HAL clears `SBSL`, finds the
amplifier warm, and plays into an output stage that is off.

So `watch-audio-down` (step 4) runs `on-off/tfa-mark-cold` before it stops
PulseAudio: with silence playing, to give the amplifier its clock, it puts the
amplifier's DSP in reset and marks it cold (1 in the DSP's I/O register
`0x8100`). At the next start of the card the HAL does the rest by itself, and
`SBSL` stays set for every stream until PulseAudio is restarted.

Two ways that fail: marking without the reset, as the running DSP program
clears the bit again; and marking right after PulseAudio started, as the
HAL is then using the amplifier too, which left it misconfigured.

Measured on 2027-01-01 with silent streams, from the amplifier's registers:
off in 2 of 2 streams after a card restart without it; `check.sh` with it, on
after 6 of 6 restarts. Heard by the watch's own microphone on 2027-01-02: a
sentence played 1.5 s into a stream after a card restart came out whole, from
its first word.

If PulseAudio was restarted by other means, or the watch rebooted with the
amplifier warm, stop and start `watch-audio` once.

To play anything else, pass the file:

```sh
adb shell 'su ceres -c "/tmp/play-tetris.sh 55% /var/lib/audio-test/other.wav"'
```

### Volume

SpeakerBoost is the speaker's excursion and thermal protection. After
a cold start the HAL loads the speaker model from
`/system/etc/Tfa98xx.cnt` itself before it switches the output on.
`tfa-speakerboost.py` sets `SBSL` by hand instead, without knowing whether the
model is loaded: a diagnostic, for moderate volumes only. Runs of 15 to 30 seconds at
15% to 60% volume produced no fault; high volume is untested.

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

## Step 4 — Switch audio off and on again (battery)

Steps 1-2 leave the Q6 DSP running for the rest of the uptime. It can be
stopped and started again without a reboot, which `on-off/` packages as a
systemd unit:

```sh
on-off/install.sh                              # installs watch-audio.service, switches audio on
adb shell 'systemctl stop watch-audio'         # off: PulseAudio stopped, Q6 OFFLINE, rmtfs stopped
adb shell 'systemctl start watch-audio'        # on again, about 10 s
adb shell 'sh /usr/local/lib/watch-audio/check.sh 3'   # 3 off/on cycles; ALL PASS
```

The unit is not enabled: audio is off after every boot until started. Its
start runs `audio-up.sh` (safe to rerun) and restarts PulseAudio as `ceres`;
the first start of a boot does the whole bring-up, later ones only boot the
Q6 again.

How off works, in the kernel this port builds (`kernel/msm` `66cf3d5be07a`):
`echo 0 > /sys/kernel/boot_adsp/boot` calls `adsp_loader_unload()` →
`subsystem_put("modem")`, which stops the Q6 when nothing else holds it.
The APR modem notifier ignores only the first two notifications after
power-on (`boot_count = 2`, see step 1.3), so this shutdown's
`SUBSYS_BEFORE_SHUTDOWN` sets the APR modem state back to `DOWN`, and the
next `echo 1` boots the Q6 again through `subsystem_get`. The codec and the
card stay bound throughout: nothing is unbound (see the next section).

`watch-audio-down`, in order:

1. Marks the amplifier cold with `tfa-mark-cold` (step 3; about 3 s, no wait if a
   stream is playing).
2. Writes `/etc/pulse/client.conf.d/50-watch-audio-off.conf`
   (`autospawn = no`). Otherwise any PulseAudio client (`pactl`, an app
   checking for the microphone) autospawns `pulseaudio --start`, which opens
   the card with the DSP off (`ASoC: ... BE open failed -19`) and still lists
   `source.droid`.
3. Stops PulseAudio (socket and service, as `ceres`): with the card bound it
   must not idle-exit (see [Battery](#battery)), and nothing may stream while
   the DSP goes away.
4. `echo 0 > /sys/kernel/boot_adsp/boot`, waits for `subsys2` `OFFLINE`
   (within a second; `pil-q6v5-mss ... Port ... halt timeout` is the only
   warning).
5. Stops `lte-rmtfs.service`.

`watch-audio-up` removes the autospawn block again. Both write the state
(`activating`, `active`, `deactivating`, `inactive`) to `ceres`'s dconf key
`/desktop/asteroid/quickpanel/watch-audio-state`, for a UI to display: this
image's Nemo.DBus returns D-Bus variants to QML unconverted, so a QML toggle
cannot read the unit's `ActiveState` itself.

`on-off/50-watch-audio.rules` lets `ceres` start, stop and restart this one
unit through polkit, so the UI (the launcher runs as `ceres`) can switch it
over D-Bus: `org.freedesktop.systemd1.Manager.StartUnit/StopUnit`
(`"watch-audio.service", "replace"`).

Sound on demand: the card is up only while something uses it.

- `on-off/watch-audio-ensure [TIMEOUT]` (as `ceres`), for apps to run before
  they play or record: starts the unit when it is down and waits until
  PulseAudio answers (about 13 s). Exit 0 up, 1 failed, 2 sound switched off:
  `ceres`'s dconf key `/desktop/asteroid/quickpanel/sound-off` is `true`, and
  nothing is started.
- `on-off/watch-audio-idle` with `watch-audio-idle.timer` (`ceres`'s user
  units, every 30 s): stops the unit after 3 min with no sink-input (a paused
  track counts) and no source-output, unless LTE runs.
- The switch is the sound tile in
  [asteroid-launcher-ruby](https://github.com/monperrus/asteroid-launcher-ruby)'s
  quick panel: a tap sets `sound-off` and stops the unit, or clears it.
- `on-off/tests/test-on-demand.sh` checks both scripts on the host.

Off stops the Q6 for everything that uses it, including LTE: hence the idle
stop's LTE check (`lte-modem.service`, `lte-bearer.service`).

Verified on 2026-12-13: `watch-audio-ensure` with the unit down, exit 0 after
11 s; with nothing playing the unit stopped 3 min 52 s later (180 s plus up to
two 30 s timer periods). A paused Local Music track keeps its stream (uncorked),
so Local Music itself stops a track paused for 3 min, and the card goes down
3–4 min after that.

Verified on 2026-11-28: three off/on cycles by hand, then `check.sh`
(as `ceres` through polkit) all pass, each with modem crash count 0, no
oops, and speaker and microphone working afterwards. Cost measured
overnight, see [Battery](#battery).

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

## Shared with LTE: one Q6 core, one firmware, one `rmtfs`

On this SoC (MSM8909) there is no separate audio DSP. The audio DSP runs on
the same Qualcomm Q6 core as the LTE modem, from the same firmware image.
Audio and LTE ([asteroid-sawfish-lte](https://github.com/monperrus/asteroid-sawfish-lte))
therefore share every piece below the sound card:

| Shared piece | What it is | Audio uses it | LTE uses it |
|---|---|---|---|
| the Q6 core, kernel subsystem `modem` (`/sys/bus/msm_subsys/devices/subsys2`) | runs the modem image, audio DSP included | booted by `echo 1 > /sys/kernel/boot_adsp/boot` | held powered by `lte-modem.service` (`/dev/subsys_modem` open) |
| the firmware in `/lib/firmware` (`mba.mbn`, `modem.*`) | copied from the stock `modem` partition, removed at boot | armed by `audio-up.sh` (`lte-modem-arm`) | armed by `lte-modem.service`, disarmed when it stops |
| `rmtfs` (`lte-rmtfs.service`) | the EFS storage server the Q6 needs | started first by `audio-up.sh`, stopped by `watch-audio-down` | the first unit of the LTE chain |

What follows from that:

- **`subsys2` `ONLINE` does not mean LTE.** With audio on and every LTE unit
  stopped, the "modem" is up: it is the audio DSP. Battery logs that record
  the modem state (`battery-logger`'s `ctx.modem`) read the same way.
- **Never stop `lte-rmtfs` on its own while audio is on.** It pulls the EFS
  server from under a live Q6. To turn audio off use `systemctl stop
  watch-audio`, which stops PulseAudio, the Q6, then `rmtfs`, in that order.
  (`systemctl stop lte-rmtfs` is how the LTE side tears its chain down; with
  audio on it takes audio's `rmtfs` too.)
- **Audio must be the one that boots the Q6.** The codec probe waits for the
  ADSP loader's own boot (step 1.3); if LTE booted the Q6 earlier in the same
  uptime, the `boot_adsp` write is a silent no-op and the sound card never
  appears until a reboot. So: audio first, then LTE, if both are wanted.
  Whether LTE then works on the Q6 that audio booted, and what stopping one
  does to the other, is not verified.
- **The Q6 goes `OFFLINE` only when nobody holds it**: audio releases it with
  `echo 0 > /sys/kernel/boot_adsp/boot`, LTE by closing `/dev/subsys_modem`.
- **Firmware armed is not the same as the Q6 running**: `watch-audio-down`
  leaves `/lib/firmware` armed; `lte-firmware-disarm.service` removes it at
  the next boot.

---

## Battery

**Binding the card without `pulse/50-asteroid-no-idle-exit.conf` in place
costs roughly three times the watch's whole idle power budget.** The drop-in
is installed by step 6 of `audio-up.sh`; do not skip it.

PulseAudio's default `exit-idle-time` is 20 s. With the droid card bound it
segfaults on that idle exit — in the vendor TFA98xx HAL teardown — and the
user unit's `Restart=on-failure` starts it again immediately:

```text
pulseaudio[27197]: PrintAssert:tfaRunColdStartup (tfa98xxRuntime.c:560) WaitForState_TimedOut
systemd[592]: pulseaudio.service: Main process exited, code=dumped, status=11/SEGV
systemd[592]: pulseaudio.service: Scheduled restart job, restart counter is at 27.
```

That is a permanent ~21 s respawn loop. Each start re-runs
`tfaRunColdStartup`, which times out after ~5.4 s holding the MI2S mclk and
the TFA i2c gpios, and takes an `mce` CPU keepalive that blocks suspend. Both
halves are visible from the outside:

```sh
# who is holding the CPU awake, per minute
journalctl --since '-10 min' | grep cka_session_finish | grep pulseaudio
# the audio path opening with nothing playing
dmesg | grep msm8952_tfa98xx_i2c_gpio_request
```

Measured on 2026-09-05, idle, no clients, screen off:

| | respawns | CPU keepalive | audio-path opens |
| --- | --- | --- | --- |
| card bound, stock config | ~3 / min | **~19 s of every 60 s** | 12 / min |
| card bound, drop-in installed | 0 | 0 | 0 (195 s observed) |

With the drop-in the sinks reach `SUSPENDED` and stay there, and playback
still works — the amplifier comes up normally, because a sink suspended by
PulseAudio's own idle timeout is resumed automatically.

The segfault itself is still there and still unreported; this only stops
the daemon walking into it.

What audio on costs, with the drop-in, measured with `on-off/power-probe`
(coulomb counter, 1 mAh steps) overnight on 2026-11-28/29, watch off USB and
mostly suspended:

| Audio (step 4) | Length | Used | Mean current |
| --- | --- | --- | --- |
| off | 1.68 h | 33 mAh | 19.6 mA |
| on, idle | 0.50 h | 13 mAh | 25.8 mA (24-28 with the 1 mAh step) |

So the whole stack (Q6, rmtfs, PulseAudio with the card) costs about 6 mA
(±2), some 30 % on top of a sleeping watch: worth switching off when not
needed (step 4). One cycle only; the probe's phases stretch while the watch
suspends (`sleep` skips suspended time), and its sampled `current_now` sees
only the awake moments, so its coulomb means are the numbers to use.

Symptom to recognise: `pactl list short sinks` shows `IDLE` rather than
`SUSPENDED` with zero clients connected, and `pgrep pulseaudio` returns a
different PID every time you run it.

---

## Files

| File | What it does |
| --- | --- |
| `audio-up.sh` | Step 1. Brings the card up from a fresh boot. Run as root. |
| `play-tetris.sh` | Step 3. Plays a file. Run as `ceres`. |
| `on-off/tfa-mark-cold` | Step 3. Makes the vendor HAL start the amplifier in full at the next card start. `watch-audio-down` runs it. |
| `tfa-speakerboost.py` | Diagnostic. Sets the amplifier's `SBSL` bit during playback, then restores `SYS_CTRL`. |
| `tfa-status.py` | Reads the amplifier status flags over i2c, read-only. |
| `alsa-ctl.py` | List/get/set ALSA mixer controls by raw ioctl. The image ships no `amixer`. |
| `extpa-refcount.py` | Parks the machine driver's `quat_mi2s_clk_ref` counter. Debugging only. |
| `patch-afe-clk-ver.py` | Step 0.2. Patches the devicetree inside a boot image. |
| `tetris.py` | Generates `tetris.wav`, a chiptune Tetris theme. Stdlib only. |
| `on-off/` | Step 4. `watch-audio.service` (`watch-audio-up`, `watch-audio-down`), the polkit rule for `ceres`, `install.sh`, `check.sh` (off/on cycles), `power-probe` (what audio on costs). |
| `pulse/50-asteroid-no-idle-exit.conf` | Stops PulseAudio exiting on idle, which it does by segfaulting. See "Battery". |
| `meta-sawfish-patches/` | The same fixes as proper AsteroidOS recipe patches; `0012` and `60-i2c.rules` merged upstream as [meta-smartwatch#345](https://github.com/AsteroidOS/meta-smartwatch/pull/345). |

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
