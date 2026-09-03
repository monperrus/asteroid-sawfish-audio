#!/usr/bin/env python3
"""Drive the machine driver's quat_mi2s_clk_ref counter to a chosen value.

Why this exists: msm_external_pa_put() in sound/soc/msm/msm8952.c only touches
the LPASS clock on the 0->1 (enable) and 1->0 (disable) transitions, and returns
-EINVAL on every other write. The same counter is shared with
msm_quat_mi2s_snd_startup(), which configures the LPASS as I2S *master*
(SND_SOC_DAIFMT_CBS_CFS) only when its own atomic_inc_return() returns 1. Since
the audio HAL raises the counter while setting up a stream, the backend always
starts with it >= 1 and never drives a bit clock.

    python3 extpa-refcount.py 0     # park at 0
    python3 extpa-refcount.py -1    # park at -1

Only the enable transition reports success; the disable path returns an error
even when it runs, because msm_gpioset_suspend() fails. So the zero crossing is
detected from the kernel's own log markers.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "alsa_ctl", os.path.join(os.path.dirname(os.path.abspath(__file__)), "alsa-ctl.py"))
actl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(actl)

MARK = (b"tfa98xx_i2c_gpio_free", b"gpio set cannot be de-activated")
TARGET = int(sys.argv[1]) if len(sys.argv) > 1 else 0
if TARGET > 0:
    sys.exit("target must be 0 or negative")

numid = actl.find("Initial external PA")
if numid is None:
    sys.exit("control 'Initial external PA' not found (is the card bound?)")
km = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)


def drain():
    hit = False
    while True:
        try:
            rec = os.read(km, 8192)
        except OSError:
            return hit
        if any(m in rec for m in MARK):
            hit = True


drain()
for i in range(1, 40001):
    try:
        actl.write(numid, [0])
    except OSError:
        pass
    if drain():
        print("counter hit 0 after %d disable writes" % i)
        break
else:
    sys.exit("never saw the 1->0 marker")

try:
    actl.write(numid, [1])
    print("confirmed at 0 (enable reported success, counter now 1)")
except OSError:
    sys.exit("enable did not succeed, counter is not at 0")
try:
    actl.write(numid, [0])
except OSError:
    pass

for _ in range(-TARGET):
    try:
        actl.write(numid, [0])
    except OSError:
        pass
print("counter parked at %d" % TARGET)
