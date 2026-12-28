"""Minimal PNG reader/writer (standard library only).

Reads 8-bit, non-interlaced PNGs (grey, grey+alpha, RGB, RGBA, palette) into
RGBA bytes; writes RGBA. Enough for the renders this skill produces itself.
Anything else raises PngError with a plain message instead of guessing.
"""
import struct
import zlib

SIG = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 4096 * 4096      # 64 MB of RGBA at most
MAX_FILE = 20 * 1024 * 1024


class PngError(Exception):
    pass


def read(path):
    """Return (width, height, bytearray of RGBA)."""
    try:
        return _read(path)
    except (struct.error, IndexError, zlib.error, OSError) as exc:
        raise PngError("%s: damaged or unreadable PNG (%s)" % (path, exc))


def probe(path):
    """Refuse a PNG that is not what its header says, whatever will draw it later (a browser
    included): wrong signature, a size beyond the limit, or more pixel data than the size needs."""
    try:
        import os
        if os.path.getsize(path) > MAX_FILE:
            raise PngError("%s: larger than 20 MB" % path)
        with open(path, "rb") as fh:
            data = fh.read()
        if data[:8] != SIG or data[12:16] != b"IHDR" or len(data) < 33:
            raise PngError("%s is not a PNG file" % path)
        w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
        chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
        if chans is None or depth not in (1, 2, 4, 8, 16):
            raise PngError("%s: not a valid PNG header" % path)
        if w < 1 or h < 1 or w * h > MAX_PIXELS:
            raise PngError("%s: image size %dx%d is outside what is read here (up to 4096x4096 pixels)" % (path, w, h))
        need = h * ((w * chans * depth + 7) // 8 + 1)
        if interlace:
            need += 8 * h + 64          # seven passes, each row with its own filter byte
        pos, idat = 8, []
        while pos + 8 <= len(data):
            length, kind = struct.unpack(">I4s", data[pos:pos + 8])
            if kind == b"IDAT":
                idat.append(data[pos + 8:pos + 8 + length])
            pos += 12 + length
        z = zlib.decompressobj()
        raw = z.decompress(b"".join(idat), need)
        if z.unconsumed_tail or (not interlace and len(raw) < need):
            raise PngError("%s: pixel data does not match the %dx%d size in its header; refused" % (path, w, h))
    except (struct.error, zlib.error, OSError) as exc:
        raise PngError("%s: damaged or unreadable PNG (%s)" % (path, exc))


def _read(path):
    import os
    if os.path.getsize(path) > MAX_FILE:
        raise PngError("%s: larger than 20 MB" % path)
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != SIG:
        raise PngError("%s is not a PNG file" % path)
    pos, idat, plte, trns, hdr = 8, [], None, None, None
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif ctype == b"PLTE":
            plte = body
        elif ctype == b"tRNS":
            trns = body
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if not hdr:
        raise PngError("%s has no header" % path)
    w, h, depth, ctype, _, _, interlace = hdr
    if depth != 8 or interlace:
        raise PngError("%s: only 8-bit non-interlaced PNG is supported" % path)
    if w < 1 or h < 1 or w * h > MAX_PIXELS:
        raise PngError("%s: image size %dx%d is outside what is read here (up to 4096x4096 pixels)" % (path, w, h))
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if bpp is None:
        raise PngError("%s: unsupported colour type %d" % (path, ctype))
    stride = w * bpp
    # The header only promises a size; the stream may hold far more. Decompress at most the
    # bytes that size needs and treat anything left over as a refusal, not as data.
    need = h * (stride + 1)
    z = zlib.decompressobj()
    raw = z.decompress(b"".join(idat), need)
    if z.unconsumed_tail or len(raw) < need:
        raise PngError("%s: pixel data does not match the %dx%d size in its header; refused" % (path, w, h))
    out = bytearray(w * h * 4)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        row = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 255
        elif f != 0:
            raise PngError("%s: bad filter byte" % path)
        o = y * w * 4
        if ctype == 6:
            out[o:o + w * 4] = row
        elif ctype == 2:
            for x in range(w):
                out[o + x * 4:o + x * 4 + 4] = row[x * 3:x * 3 + 3] + b"\xff"
        elif ctype == 0:
            for x in range(w):
                g = row[x]
                out[o + x * 4:o + x * 4 + 4] = bytes((g, g, g, 255))
        elif ctype == 4:
            for x in range(w):
                g, a = row[x * 2], row[x * 2 + 1]
                out[o + x * 4:o + x * 4 + 4] = bytes((g, g, g, a))
        else:
            if plte is None:
                raise PngError("%s: palette missing" % path)
            for x in range(w):
                i = row[x]
                if (i + 1) * 3 > len(plte):
                    raise PngError("%s: pixel refers to a colour missing from the palette" % path)
                a = trns[i] if trns and i < len(trns) else 255
                out[o + x * 4:o + x * 4 + 4] = plte[i * 3:i * 3 + 3] + bytes((a,))
        prev = row
    return w, h, out


def write(path, w, h, rgba):
    """Write RGBA bytes as a PNG."""
    def chunk(ctype, body):
        return (struct.pack(">I", len(body)) + ctype + body +
                struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF))
    stride = w * 4
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]
    import safeio
    safeio.write_bytes(path, SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
                       chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def crop(w, h, rgba, x0, y0, x1, y1):
    """Return (w, h, rgba) of the box [x0,x1) x [y0,y1)."""
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    out = bytearray()
    for y in range(y0, y1):
        out += rgba[(y * w + x0) * 4:(y * w + x1) * 4]
    return x1 - x0, y1 - y0, out


def size(path):
    """Width and height from the header only."""
    with open(path, "rb") as fh:
        head = fh.read(24)
    if head[:8] != SIG:
        raise PngError("%s is not a PNG file" % path)
    return struct.unpack(">II", head[16:24])
