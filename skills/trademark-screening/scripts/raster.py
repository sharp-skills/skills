"""Raster helpers on top of render.py and pngio.py: ink masks and shape counts."""
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pngio  # noqa: E402
import render  # noqa: E402


MODE = {"plate": False}   # set by mask_of: True when the figure on a solid plate was measured


def mask_of(src, size):
    """Render `src` contained in a size x size box; return rows of 0/1 ink flags.

    Ink = opaque pixels when the image has transparency; otherwise pixels that
    differ from the top-left corner colour (flat background assumed). When the
    art is a figure on a solid plate (a symbol on a tile), ink = the figure.
    """
    tmp = tempfile.mkdtemp(prefix="logo-raster-")
    try:
        png = os.path.join(tmp, "m.png")
        render.render_image(src, png, size)
        w, h, px = pngio.read(png)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not px:
        raise pngio.PngError("%s rendered to an empty picture" % src)
    alphas = px[3::4]
    transparent = min(alphas) < 250
    bg = px[0:3]
    plate = None
    if transparent:
        # A figure on a solid plate (white symbol on a coloured tile): the outline of the
        # plate says nothing, so measure the figure. Plate = one colour covering most of
        # the opaque area, with a second, clearly different colour inside it.
        counts, opaque = {}, 0
        for o in range(0, len(px), 4):
            if px[o + 3] >= 128:
                opaque += 1
                key = (px[o] >> 4, px[o + 1] >> 4, px[o + 2] >> 4)
                counts[key] = counts.get(key, 0) + 1
        if opaque:
            key, n = max(counts.items(), key=lambda kv: kv[1])
            dom = tuple(v * 16 + 8 for v in key)
            other = sum(c for k, c in counts.items()
                        if abs(k[0] - key[0]) + abs(k[1] - key[1]) + abs(k[2] - key[2]) > 6)
            if n >= 0.5 * opaque and other >= 0.02 * opaque and opaque >= 0.6 * w * h:
                plate = dom
    MODE["plate"] = MODE["plate"] or plate is not None
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            o = (y * w + x) * 4
            if plate is not None:
                d = abs(px[o] - plate[0]) + abs(px[o + 1] - plate[1]) + abs(px[o + 2] - plate[2])
                row.append(1 if px[o + 3] >= 128 and d > 96 else 0)
            elif transparent:
                row.append(1 if px[o + 3] >= 128 else 0)
            else:
                d = abs(px[o] - bg[0]) + abs(px[o + 1] - bg[1]) + abs(px[o + 2] - bg[2])
                row.append(1 if d > 96 else 0)
        rows.append(row)
    return rows


def components(rows, value, diagonal):
    """Count connected regions of `value`; also how many do not touch the edge."""
    h, w = len(rows), len(rows[0])
    seen = [[False] * w for _ in range(h)]
    total = enclosed = 0
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if diagonal:
        steps += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    for y in range(h):
        for x in range(w):
            if rows[y][x] != value or seen[y][x]:
                continue
            total += 1
            edge = False
            stack = [(x, y)]
            seen[y][x] = True
            while stack:
                cx, cy = stack.pop()
                if cx in (0, w - 1) or cy in (0, h - 1):
                    edge = True
                for dx, dy in steps:
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx] and rows[ny][nx] == value:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if not edge:
                enclosed += 1
    return total, enclosed


def bbox(rows):
    ys = [y for y, r in enumerate(rows) if any(r)]
    if not ys:
        return None
    xs = [x for r in rows for x, v in enumerate(r) if v]
    return min(xs), ys[0], max(xs) + 1, ys[-1] + 1


def normalise(rows, n=48):
    """Trim to the ink box and resample (nearest) into n x n, keeping proportion."""
    box = bbox(rows)
    if not box:
        return [[0] * n for _ in range(n)]
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    side = max(bw, bh)
    ox, oy = (side - bw) / 2.0, (side - bh) / 2.0
    out = []
    for j in range(n):
        sy = (j + 0.5) * side / n - oy
        row = []
        for i in range(n):
            sx = (i + 0.5) * side / n - ox
            inside = 0 <= sx < bw and 0 <= sy < bh
            row.append(rows[y0 + int(sy)][x0 + int(sx)] if inside else 0)
        out.append(row)
    return out
