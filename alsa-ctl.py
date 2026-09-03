#!/usr/bin/env python3
"""List/read/write ALSA mixer controls with raw ioctls.

The Sawfish image ships no alsa-utils, so there is no amixer/tinymix on the
watch. This talks to /dev/snd/controlC0 directly.

    python3 alsa-ctl.py list [substring]
    python3 alsa-ctl.py get "Initial external PA"
    python3 alsa-ctl.py set "Initial external PA" 1
"""
import ctypes, os, sys

libc = ctypes.CDLL("libc.so.6", use_errno=True)
CARD = 0


class ElemId(ctypes.Structure):
    _fields_ = [("numid", ctypes.c_uint), ("iface", ctypes.c_int),
                ("device", ctypes.c_uint), ("subdevice", ctypes.c_uint),
                ("name", ctypes.c_char * 44), ("index", ctypes.c_uint)]


class ElemList(ctypes.Structure):
    _fields_ = [("offset", ctypes.c_uint), ("space", ctypes.c_uint),
                ("used", ctypes.c_uint), ("count", ctypes.c_uint),
                ("pids", ctypes.POINTER(ElemId)),
                ("reserved", ctypes.c_ubyte * 50)]


def iowr(nr, size):
    return 0xC0000000 | ((size & 0x3FFF) << 16) | (0x55 << 8) | nr


def call(fd, req, ptr):
    if libc.ioctl(fd, ctypes.c_ulong(req), ptr) < 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def _open():
    return os.open("/dev/snd/controlC%d" % CARD, os.O_RDWR)


def controls():
    fd = _open()
    try:
        req = iowr(0x10, ctypes.sizeof(ElemList))
        lst = ElemList()
        call(fd, req, ctypes.byref(lst))
        buf = (ElemId * lst.count)()
        lst.offset, lst.space, lst.pids = 0, lst.count, buf
        call(fd, req, ctypes.byref(lst))
        return [(buf[i].numid, buf[i].name.decode("utf-8", "replace"))
                for i in range(lst.used)]
    finally:
        os.close(fd)


INFO_SIZES = (272, 264, 280, 288)
VALUE_SIZES = (712, 704, 720, 696)


def info(numid):
    fd = _open()
    try:
        for size in INFO_SIZES:
            buf = ctypes.create_string_buffer(size)
            ctypes.memmove(buf, ctypes.byref(ElemId(numid=numid)), 64)
            try:
                call(fd, iowr(0x11, size), buf)
            except OSError as e:
                if e.errno in (25, 22):
                    continue
                raise
            raw = buf.raw
            return {"size": size,
                    "type": int.from_bytes(raw[64:68], "little"),
                    "count": int.from_bytes(raw[72:76], "little"),
                    "items": int.from_bytes(raw[80:84], "little")}
        raise OSError("no matching snd_ctl_elem_info size")
    finally:
        os.close(fd)


def enum_name(numid, index, size):
    fd = _open()
    try:
        buf = ctypes.create_string_buffer(size)
        ctypes.memmove(buf, ctypes.byref(ElemId(numid=numid)), 64)
        buf[84:88] = index.to_bytes(4, "little")
        call(fd, iowr(0x11, size), buf)
        return buf.raw[88:152].split(b"\0")[0].decode("utf-8", "replace")
    finally:
        os.close(fd)


def _value_op(nr, numid, values=None, only_size=None):
    fd = _open()
    try:
        for size in (only_size,) if only_size else VALUE_SIZES:
            buf = ctypes.create_string_buffer(size)
            ctypes.memmove(buf, ctypes.byref(ElemId(numid=numid)), 64)
            for i, v in enumerate(values or ()):
                buf[72 + 4 * i:76 + 4 * i] = int(v).to_bytes(4, "little", signed=True)
            try:
                call(fd, iowr(nr, size), buf)
            except OSError as e:
                if only_size or e.errno not in (25, 22):
                    raise
                continue
            return ([int.from_bytes(buf.raw[72 + 4 * i:76 + 4 * i], "little", signed=True)
                     for i in range(8)], size)
        raise OSError("no matching snd_ctl_elem_value size")
    finally:
        os.close(fd)


def read(numid):
    return _value_op(0x12, numid)


def write(numid, values):
    """Note: a driver put() handler may legitimately return -EINVAL; see
    msm_external_pa_put() in the plan notes."""
    _, size = read(numid)
    return _value_op(0x13, numid, values, only_size=size)


def find(name):
    for numid, n in controls():
        if n == name:
            return numid
    return None


def _resolve(arg):
    return find(arg) or int(arg)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "list":
        pat = sys.argv[2].lower() if len(sys.argv) > 2 else None
        got = controls()
        print("total controls: %d" % len(got))
        for numid, name in got:
            if pat is None or pat in name.lower():
                print("%5d  %s" % (numid, name))
    elif cmd == "get":
        numid = _resolve(sys.argv[2])
        meta, vals = info(numid), read(numid)[0]
        print("numid=%d type=%d count=%d items=%d value=%s"
              % (numid, meta["type"], meta["count"], meta["items"],
                 vals[:meta["count"]]))
        if meta["items"]:
            names = [enum_name(numid, i, meta["size"]) for i in range(meta["items"])]
            print("  enum:", ", ".join("%d=%s" % p for p in enumerate(names)))
    elif cmd == "set":
        numid = _resolve(sys.argv[2])
        vals = [int(x) for x in sys.argv[3:]]
        write(numid, vals)
        print("set numid=%d -> %s" % (numid, read(numid)[0][:len(vals)]))
    else:
        print(__doc__)
        sys.exit(2)
