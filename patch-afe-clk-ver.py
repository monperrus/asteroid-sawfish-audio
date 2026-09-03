#!/usr/bin/env python3
"""Patch qcom,msm-afe-clk-ver in a Sawfish boot image's appended devicetree.

The sound node inherits qcom,msm-afe-clk-ver = <1> from the Qualcomm reference
include msm8909-mtp.dtsi, which forces msm8952.c down the legacy V1 clock API:

    ret = of_property_read_u32(np, "qcom,msm-afe-clk-ver", &val);
    if (ret) pdata->afe_clk_ver = AFE_CLK_VERSION_V2;
    else     pdata->afe_clk_ver = val;

The modem DSP rejects the V1 parameter AFE_PARAM_ID_INTERNAL_DIGIATL_CDC_CLK_CONFIG
with ADSP_EBADPARAM, so the codec core clock never starts and there is no
speaker or microphone. Setting the value to 2 (AFE_CLK_VERSION_V2) selects
afe_set_lpass_clock_v2()/Q6AFE_LPASS_CLK_ID_INTERNAL_DIGITAL_CODEC_CORE instead.

The edit is a single 32-bit value, so kernel_size and every offset stay the
same; only the boot header's SHA1 id is recomputed.

    python3 patch-afe-clk-ver.py in.img out.img [--value 2]
    python3 patch-afe-clk-ver.py in.img --show
"""
import hashlib, struct, sys

PROP = b"qcom,msm-afe-clk-ver"
FDT_MAGIC = b"\xd0\x0d\xfe\xed"
FDT_BEGIN_NODE, FDT_END_NODE, FDT_PROP, FDT_NOP, FDT_END = 1, 2, 3, 4, 9


def parse_boot(d):
    if d[:8] != b"ANDROID!":
        sys.exit("not an Android boot image")
    (ks, _ka, rs, _ra, ss, _sa, _ta, page, dts, _osv) = struct.unpack("<10I", d[8:48])

    def pages(n):
        return (n + page - 1) // page

    koff = page
    roff = koff + pages(ks) * page
    soff = roff + pages(rs) * page
    dtoff = soff + pages(ss) * page
    return {"page": page, "kernel": (koff, ks), "ramdisk": (roff, rs),
            "second": (soff, ss), "dt": (dtoff, dts),
            "total": dtoff + pages(dts) * page}


def find_props(dtb, base):
    """Yield (node_path, abs_value_offset, length) for every PROP match."""
    (magic, totalsize, off_struct, off_strings, _off_rsv, _ver, _lastver,
     _boot_cpu, size_strings, size_struct) = struct.unpack(">10I", dtb[:40])
    if struct.pack(">I", magic) != FDT_MAGIC:
        return
    strings = dtb[off_strings:off_strings + size_strings]
    pos, path = off_struct, []
    end = off_struct + size_struct
    while pos < end:
        (tok,) = struct.unpack(">I", dtb[pos:pos + 4])
        pos += 4
        if tok == FDT_BEGIN_NODE:
            nul = dtb.index(b"\0", pos)
            path.append(dtb[pos:nul].decode() or "/")
            pos = nul + 1
            pos = (pos + 3) & ~3
        elif tok == FDT_END_NODE:
            if path:
                path.pop()
        elif tok == FDT_PROP:
            length, nameoff = struct.unpack(">II", dtb[pos:pos + 8])
            pos += 8
            nul = strings.index(b"\0", nameoff)
            name = strings[nameoff:nul]
            if name == PROP:
                yield "/" + "/".join(p for p in path if p != "/"), base + pos, length
            pos += length
            pos = (pos + 3) & ~3
        elif tok == FDT_NOP:
            continue
        elif tok == FDT_END:
            break
        else:
            return


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    src = args[0]
    show = "--show" in args
    value = 2
    if "--value" in args:
        value = int(args[args.index("--value") + 1])
    dst = None if show else (args[1] if len(args) > 1 and not args[1].startswith("-") else None)
    if not show and dst is None:
        sys.exit("need an output path (or --show)")

    d = bytearray(open(src, "rb").read())
    layout = parse_boot(d)
    koff, ks = layout["kernel"]
    kernel = bytes(d[koff:koff + ks])

    starts = []
    i = kernel.find(FDT_MAGIC)
    while i != -1:
        starts.append(i)
        i = kernel.find(FDT_MAGIC, i + 4)
    if not starts:
        sys.exit("no appended devicetree found in the kernel blob")
    print("appended devicetree blobs: %d" % len(starts))

    hits = 0
    for s in starts:
        dtb = kernel[s:]
        for path, off, length in find_props(dtb, koff + s):
            cur = struct.unpack(">I", bytes(d[off:off + 4]))[0] if length == 4 else None
            print("  %s/%s = %s (len %d) at image offset %d"
                  % (path if path != "/" else "", PROP.decode(), cur, length, off))
            if length != 4:
                print("    skipped: unexpected length")
                continue
            hits += 1
            if not show:
                d[off:off + 4] = struct.pack(">I", value)
                print("    -> %d" % value)
    if not hits:
        sys.exit("property not found; nothing to do")
    if show:
        return

    # kernel_size is unchanged, so only the header id needs recomputing
    blobs = [bytes(d[layout[k][0]:layout[k][0] + layout[k][1]])
             for k in ("kernel", "ramdisk", "second")]
    if layout["dt"][1]:
        blobs.append(bytes(d[layout["dt"][0]:layout["dt"][0] + layout["dt"][1]]))
    h = hashlib.sha1()
    for b in blobs:
        h.update(b)
        h.update(struct.pack("<I", len(b)))
    d[576:596] = h.digest()
    d[596:608] = b"\0" * 12
    open(dst, "wb").write(bytes(d[:layout["total"]]))
    print("wrote %s (%d bytes), new id %s" % (dst, layout["total"], h.hexdigest()))


if __name__ == "__main__":
    main()
