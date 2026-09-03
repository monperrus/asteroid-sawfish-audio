#!/usr/bin/env python3
"""Read the NXP TFA98xx smart-amplifier status over i2c (read-only).

The Huawei Watch 2 speaker is driven by a TFA98xx on i2c-5, address 0x34.
PLLS/CLKS tell you whether the amplifier receives an I2S clock at all;
POWERDOWN/AMPE tell you whether the audio HAL has enabled it.
"""
import fcntl, os, sys

I2C_SLAVE, BUS, ADDR = 0x0703, 5, 0x34
STATUS, REV, SYS_CTRL = 0x00, 0x03, 0x09

BITS = [(0, "VDDS"), (1, "PLLS"), (2, "OTDS"), (3, "OVDS"), (4, "UVDS"),
        (5, "OCDS"), (6, "CLKS"), (7, "CLIPS"), (8, "MTPB"), (9, "DCCS"),
        (10, "SPKS"), (11, "ACS"), (12, "SWS"), (13, "WDS"), (14, "AMPS")]


def rd(reg):
    fd = os.open("/dev/i2c-%d" % BUS, os.O_RDWR)
    try:
        fcntl.ioctl(fd, I2C_SLAVE, ADDR)
        os.write(fd, bytes([reg]))
        d = os.read(fd, 2)
        return (d[0] << 8) | d[1]
    finally:
        os.close(fd)


label = sys.argv[1] if len(sys.argv) > 1 else ""
st, sysctrl = rd(STATUS), rd(SYS_CTRL)
print("%-12s STATUS=0x%04x [%s]"
      % (label, st, " ".join(n for b, n in BITS if st & (1 << b))))
print("%-12s SYS_CTRL=0x%04x POWERDOWN=%d AMPE=%d DCA=%d REV=0x%04x"
      % ("", sysctrl, sysctrl & 1, (sysctrl >> 3) & 1, (sysctrl >> 4) & 1, rd(REV)))
