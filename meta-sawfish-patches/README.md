# AsteroidOS `meta-sawfish` audio patches

Changes for [AsteroidOS/meta-smartwatch](https://github.com/AsteroidOS/meta-smartwatch)
that make audio work on the Huawei Watch 2 (`sawfish`).

**Upstream: [AsteroidOS/meta-smartwatch#345](https://github.com/AsteroidOS/meta-smartwatch/pull/345),
merged 2026-10-27.**

That pull request carried the first two changes below, the ones with hardware
evidence behind them; both are now in meta-smartwatch, so on a current checkout
only `0013` still applies. The third is kept here but deliberately held back,
because nothing has compiled it yet.

## Contents

```text
recipes-kernel/linux/linux-sawfish/0012-dts-sawshark-drop-legacy-AFE-clock-version-so-audio-w.patch
recipes-kernel/linux/linux-sawfish/0013-ASoC-msm8952-don-t-report-EINVAL-from-msm_external_pa.patch
recipes-kernel/linux/linux-sawfish_n.bb.diff      # adds both to SRC_URI
recipes-android/android/android/60-i2c.rules      # replaces the existing file
```

| Change | Hardware evidence | Merged in #345 |
| --- | --- | --- |
| `0012` devicetree, V2 AFE clock API | yes | yes |
| `60-i2c.rules` | yes | yes |
| `0013` `msm_external_pa_put()` return value | none | no |

Both kernel patches apply with `patch -p1` to a pristine checkout of
`git://android.googlesource.com/kernel/msm` at the recipe's
`SRCREV = 66cf3d5be07a599af417695e4f22f304af667979`.

## 1. Devicetree: drop the legacy AFE clock version (verified)

The sound node inherits `qcom,msm-afe-clk-ver = <1>` from the Qualcomm
reference include `msm8909-mtp.dtsi`, which makes `msm8952.c` call
`afe_set_digital_codec_core_clock()`. The Q6 firmware on this watch rejects
that parameter with `ADSP_EBADPARAM`, so the internal codec core clock never
starts and there is **no working audio path at all**. Deleting the property in
the board overlay makes the driver default to `AFE_CLK_VERSION_V2` and use
`afe_set_lpass_clock_v2()` instead.

Measured on a Huawei Watch 2 before and after:

| | before | after |
| --- | --- | --- |
| `ADSP_EBADPARAM` in dmesg | on every path power-up | none |
| `TERTIARY_MI2S_TX startup failed: -22` (microphone) | yes | gone |
| Amplifier `PLLS` / `CLKS` during playback | never asserted | both asserted |

## 2. Udev: give the audio group the right i2c bus (verified)

`60-i2c.rules` currently reads `KERNEL=="i2c-2", MODE="0666"`. Its comment in
`android_sawfish-n.bb` says "Allow pulseaudio to control I2C devices, for
speaker", which is the right intent, but this board has `i2c-1`, `i2c-3` and
`i2c-5` and no `i2c-2`. The TFA98xx amplifier is on **i2c-5** at 0x34.

Without the corrected rule the HAL fails with

```text
lxI2cInit: Can't open i2c bus:/dev/i2c-5
```

and `module-droid-card` never loads, so PulseAudio has no audio devices. The
replacement narrows the mode from world-writable to the `audio` group, which
`ceres` is already a member of.

## 3. `msm_external_pa_put()` return value (correctness only, not in #345)

The function initialises `ret = -EINVAL` and only assigns it inside the
reference-count transition branches, so an accepted write that does not cross
0→1 or 1→0 reports failure, and the disable path reports failure even when it
ran because `msm_gpioset_suspend()` fails when the gpio set is not active.
The HAL writes this control repeatedly, so in practice nearly every write
lies about its outcome. The patch reports success for an accepted write and
leaves the reference counting and clock sequencing untouched.

This one is **not** in #345. The bug it describes was observed from user
space, but the fix itself has never been compiled or run: the watch runs a
stock kernel with one devicetree value changed, so this code path on it is
upstream's. It is worth proposing separately once a build has exercised it.

## Applying

```sh
git clone https://github.com/AsteroidOS/meta-smartwatch
cd meta-smartwatch
cp .../recipes-kernel/linux/linux-sawfish/00*.patch meta-sawfish/recipes-kernel/linux/linux-sawfish/
cp .../recipes-android/android/android/60-i2c.rules meta-sawfish/recipes-android/android/android/
git apply .../recipes-kernel/linux/linux-sawfish_n.bb.diff
bitbake linux-sawfish
```

That is for a meta-smartwatch checkout older than #345. On a current one,
`0012` and `60-i2c.rules` are already there: copy only `0013` and add only it
to `SRC_URI`.

## No kernel change is needed for the speaker

The amplifier stayed off after a restart of the sound card because the vendor
HAL starts it in full only when it is cold; `../on-off/tfa-mark-cold` takes care
of that from user space (`../README.md`, step 3). The clock is not the cause: the
`Initial external PA` control does start the port with the DSP's acceptance (every
AFE command answered 0, 2027-01-01), and the HAL's first attempt, at `adev_open`,
times out even when the full start that follows with the first stream succeeds.
