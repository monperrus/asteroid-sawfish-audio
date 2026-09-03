#!/usr/bin/env python3
"""Set the TFA98xx SBSL (SpeakerBoost startup) bit while a stream is running.

The HAL only attempts SpeakerBoost startup at adev_open, when no stream and
therefore no bit clock exists, so SBSL never gets set and the output stage
never switches on. This sets it by hand and restores SYS_CTRL afterwards.
Run at low volume: with SBSL set the amplifier runs, and if the speaker model
is not resident then it runs without excursion/thermal protection.
"""
import fcntl, os, sys, time

I2C_SLAVE, BUS, ADDR = 0x0703, 5, 0x34
STATUS, SYS_CTRL = 0x00, 0x09
SBSL = 1 << 5
BITS = [(0, "VDDS"), (1, "PLLS"), (2, "OTDS"), (3, "OVDS"), (4, "UVDS"),
        (5, "OCDS"), (6, "CLKS"), (7, "CLIPS"), (8, "MTPB"), (9, "DCCS"),
        (10, "SPKS"), (11, "ACS"), (12, "SWS"), (13, "WDS"), (14, "AMPS"),
        (15, "AREFS")]


def _fd():
    fd = os.open("/dev/i2c-%d" % BUS, os.O_RDWR)
    fcntl.ioctl(fd, I2C_SLAVE, ADDR)
    return fd


def rd(reg):
    fd = _fd()
    try:
        os.write(fd, bytes([reg]))
        d = os.read(fd, 2)
        return (d[0] << 8) | d[1]
    finally:
        os.close(fd)


def wr(reg, val):
    fd = _fd()
    try:
        os.write(fd, bytes([reg, (val >> 8) & 0xFF, val & 0xFF]))
    finally:
        os.close(fd)


def show(tag):
    st = rd(STATUS)
    on = " ".join(n for b, n in BITS if st & (1 << b))
    print("%-9s STATUS=0x%04x [%s]  SYS_CTRL=0x%04x" % (tag, st, on, rd(SYS_CTRL)))
    return st


hold = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
orig = rd(SYS_CTRL)
show("before")
if rd(STATUS) & (1 << 1) == 0:
    print("WARNING: PLL not locked -- no bit clock, aborting so the amp is not "
          "started blind")
    sys.exit(1)
try:
    wr(SYS_CTRL, orig | SBSL)
    print("SBSL set (SYS_CTRL 0x%04x -> 0x%04x)" % (orig, orig | SBSL))
    t0 = time.time()
    while time.time() - t0 < hold:
        time.sleep(1.5)
        st = show("+%4.1fs" % (time.time() - t0))
        if st & (1 << 10):
            print("SPKS asserted (speaker error) -- stopping early")
            break
finally:
    wr(SYS_CTRL, orig)
    back = rd(SYS_CTRL)
    show("restored")
    if back & SBSL:
        # The amplifier latches SBSL until it is powered down, so the bit can
        # survive the write-back. It clears itself when the amplifier powers
        # down at idle. Reported rather than fought, so the state is never
        # misrepresented.
        print("note: SBSL still latched (SYS_CTRL=0x%04x); it clears when the "
              "amplifier powers down at idle" % back)
