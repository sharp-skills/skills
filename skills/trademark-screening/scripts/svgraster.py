"""Built-in renderer: pure Python, no outside program.

Draws what svggeom understands (solid fills and strokes, both fill rules,
transforms, opacity) with anti-aliasing. It refuses files that use anything
else, so a picture it produces is faithful or it is not produced at all.
Strokes are drawn with round joins and caps: fine for checking, and a reason
to outline strokes before delivery. Slower than a browser; meant as the
renderer of last resort so the checks never go blind.
"""
import math
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pngio  # noqa: E402
import svgsafe  # noqa: E402
import svggeom  # noqa: E402

SS = 4  # vertical sub-scanlines per pixel; horizontal coverage is exact
MAX_POINTS = 150000     # outline points after curves are cut into lines: beyond this, pure Python takes minutes


def _edges(polys):
    edges = []
    for pts in polys:
        n = len(pts)
        for i in range(n):
            (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
            if y0 == y1:
                continue
            if y0 < y1:
                edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), 1))
            else:
                edges.append((y1, y0, x1, (x0 - x1) / (y0 - y1), -1))
    return edges


def _cover(polys, rule, width, height):
    """Return {row: list of coverage 0..1} for the pixels the polygons touch."""
    edges = _edges(polys)
    if not edges:
        return {}
    ymin = max(0, int(math.floor(min(e[0] for e in edges))))
    ymax = min(height, int(math.ceil(max(e[1] for e in edges))))
    edges.sort()
    rows, w = {}, 1.0 / SS
    for py in range(ymin, ymax):
        acc = None
        for k in range(SS):
            y = py + (k + 0.5) * w
            xs = [(e[2] + (y - e[0]) * e[3], e[4]) for e in edges if e[0] <= y < e[1]]
            if not xs:
                continue
            xs.sort()
            wind, start = 0, None
            for x, d in xs:
                before = wind
                wind = wind + d if rule == "nonzero" else wind ^ 1
                inside_before = before != 0
                inside_after = wind != 0
                if not inside_before and inside_after:
                    start = x
                elif inside_before and not inside_after and start is not None:
                    a, b = max(0.0, start), min(float(width), x)
                    if b > a:
                        if acc is None:
                            acc = [0.0] * width
                        ia, ib = int(a), int(b)
                        if ia == ib:
                            acc[ia] += (b - a) * w
                        else:
                            acc[ia] += (ia + 1 - a) * w
                            for px in range(ia + 1, ib):
                                acc[px] += w
                            if ib < width:
                                acc[ib] += (b - ib) * w
                    start = None
        if acc is not None:
            rows[py] = acc
    return rows


def _stroke_polys(pts, closed, width):
    """Polyline -> quads per segment plus discs at the points (round joins/caps)."""
    r = width / 2.0
    polys = []
    seq = pts + [pts[0]] if closed else pts
    for (x0, y0), (x1, y1) in zip(seq, seq[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        if length == 0:
            continue
        nx, ny = -(y1 - y0) / length * r, (x1 - x0) / length * r
        polys.append([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])
    steps = max(8, min(32, int(r * 3)))
    for x, y in seq:
        polys.append([(x + r * math.cos(2 * math.pi * k / steps), y + r * math.sin(2 * math.pi * k / steps))
                      for k in range(steps)])
    out = []
    for p in polys:  # same orientation for all, so nonzero gives the union
        area = sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))
        out.append(p if area > 0 else p[::-1])
    return out


def _blend(canvas, width, rows, rgb, alpha):
    r, g, b = rgb
    for py, acc in rows.items():
        base = py * width * 4
        for px, c in enumerate(acc):
            if c <= 0:
                continue
            a = min(1.0, c) * max(0.0, min(1.0, alpha))
            if a <= 0:
                continue
            o = base + px * 4
            da = canvas[o + 3] / 255.0
            oa = a + da * (1 - a)
            if oa <= 0:
                continue
            canvas[o] = int(round((r * a + canvas[o] * da * (1 - a)) / oa))
            canvas[o + 1] = int(round((g * a + canvas[o + 1] * da * (1 - a)) / oa))
            canvas[o + 2] = int(round((b * a + canvas[o + 2] * da * (1 - a)) / oa))
            canvas[o + 3] = int(round(oa * 255))


def paint(geom, width, height, bg=None):
    """Render loaded geometry, contained and centred. Returns RGBA bytearray."""
    pad = 0.0
    if geom["unsupported"]:
        raise svgsafe.SvgError("the built-in renderer cannot draw this file faithfully (it uses: %s)"
                               % ", ".join(geom["unsupported"]))
    canvas = bytearray(width * height * 4)
    if bg is not None:
        canvas[:] = bytes(tuple(bg) + (255,)) * (width * height)
    vx, vy, vw, vh = geom["viewBox"]
    bw, bh = width * (1 - 2 * pad), height * (1 - 2 * pad)
    s = min(bw / vw, bh / vh)
    ox, oy = (width - vw * s) / 2.0 - vx * s, (height - vh * s) / 2.0 - vy * s
    tol = 0.2 / s

    def dev(pts):
        return [(x * s + ox, y * s + oy) for x, y in pts]
    points = 0
    for d in geom["drawables"]:
        flats = [(svggeom.flatten(sub, tol), sub["closed"]) for sub in d["subpaths"]]
        points += sum(len(p) for p, _ in flats)
        if points > MAX_POINTS:
            raise svgsafe.SvgError("the built-in renderer will not draw this file: more than %d outline points"
                                   % MAX_POINTS)
        if d["fill"] is not None:
            rows = _cover([dev(p) for p, _ in flats if len(p) > 2], d["rule"], width, height)
            _blend(canvas, width, rows, d["fill"], d["opacity"] * d.get("fill_opacity", 1.0))
        if d["stroke"] is not None and d.get("stroke_width", 0) > 0:
            polys = []
            for p, closed in flats:
                polys += _stroke_polys(dev(p), closed, d["stroke_width"] * s)
            rows = _cover(polys, "nonzero", width, height)
            _blend(canvas, width, rows, d["stroke"], d["opacity"] * d.get("stroke_opacity", 1.0))
    return canvas


def paint_png(src_png, width, height, bg=None):
    """Contain a PNG in the box by box resampling (for competitor images)."""
    pad = 0.0
    sw, sh, px = pngio.read(src_png)
    canvas = bytearray(width * height * 4)
    if bg is not None:
        canvas[:] = bytes(tuple(bg) + (255,)) * (width * height)
    bw, bh = width * (1 - 2 * pad), height * (1 - 2 * pad)
    s = min(bw / sw, bh / sh)
    dw, dh = max(1, int(round(sw * s))), max(1, int(round(sh * s)))
    ox, oy = (width - dw) // 2, (height - dh) // 2
    for y in range(dh):
        y0, y1 = int(y * sh / dh), max(int(y * sh / dh) + 1, int((y + 1) * sh / dh))
        for x in range(dw):
            x0, x1 = int(x * sw / dw), max(int(x * sw / dw) + 1, int((x + 1) * sw / dw))
            r = g = b = a = n = 0
            for yy in range(y0, min(y1, sh), max(1, (y1 - y0) // 3)):
                for xx in range(x0, min(x1, sw), max(1, (x1 - x0) // 3)):
                    o = (yy * sw + xx) * 4
                    al = px[o + 3]
                    r += px[o] * al
                    g += px[o + 1] * al
                    b += px[o + 2] * al
                    a += al
                    n += 1
            if not a:
                continue
            al = a / (255.0 * n)
            o = ((oy + y) * width + ox + x) * 4
            da = canvas[o + 3] / 255.0
            oa = al + da * (1 - al)
            for c, v in enumerate((r / a, g / a, b / a)):
                canvas[o + c] = int(round((v * al + canvas[o + c] * da * (1 - al)) / oa))
            canvas[o + 3] = int(round(oa * 255))
    return canvas


def render(src, out_png, width, bg=None):
    """Draw src on a square canvas. Anything this renderer cannot do faithfully, or a
    number that makes no sense (a huge canvas, coordinates of 1e999), is an SvgError:
    the caller then reports "not rendered"."""
    if not isinstance(width, int) or not 1 <= width <= svgsafe.MAX_CANVAS:
        raise svgsafe.SvgError("canvas size must be 1-%d pixels" % svgsafe.MAX_CANVAS)
    rgb = svgsafe.parse_colour(bg) if bg else None
    try:
        if src.lower().endswith(".svg"):
            canvas = paint(svggeom.load(src), width, width, rgb)
        elif src.lower().endswith(".png"):
            canvas = paint_png(src, width, width, rgb)
        else:
            raise svgsafe.SvgError("the built-in renderer reads SVG and PNG only (%s)" % os.path.basename(src))
    except pngio.PngError as exc:
        raise svgsafe.SvgError(str(exc))
    except (ValueError, OverflowError, ZeroDivisionError, IndexError, RecursionError, MemoryError) as exc:
        raise svgsafe.SvgError("the built-in renderer cannot draw %s (%s: %s)"
                               % (os.path.basename(src), type(exc).__name__, str(exc)[:80]))
    pngio.write(out_png, width, width, canvas)
