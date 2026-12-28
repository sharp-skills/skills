"""SVG geometry in plain Python: shapes and paths as absolute line/curve segments.

Used by the built-in renderer, the one-colour knock-out, the master splitter and
bounding boxes. Supports paths, rect, circle, ellipse, line, polyline, polygon,
groups, transforms, solid fills and strokes, and <use> of a local id. Anything
else it meets (gradients, patterns, filters, masks, clip paths, text, images,
CSS in <style>) is reported in `unsupported`, never silently dropped.
"""
import math
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import svgsafe  # noqa: E402
from svgsafe import local  # noqa: E402

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
SKIP = ("defs", "title", "desc", "metadata", "symbol", "clipPath", "mask", "linearGradient",
        "radialGradient", "pattern", "filter", "marker", "style", "script")
NARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def mul(a, b):
    """Matrix product a*b (apply b first, then a)."""
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


def apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def parse_transform(text):
    m = IDENT
    for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in NUM.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate" and v:
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            a = math.radians(v[0])
            t = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) == 3:
                t = mul(mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX" and v:
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY" and v:
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            raise svgsafe.SvgError("transform %s(%s) not understood" % (name, args))
        m = mul(m, t)
    return m


def arc_to_cubics(p0, rx, ry, phi, large, sweep, p1):
    """Endpoint arc -> list of ('C', c1, c2, end). W3C SVG implementation notes."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [("L", p1)]
    ph = math.radians(phi)
    cp, sp = math.cos(ph), math.sin(ph)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) / 2.0
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) / 2.0

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = ang(1, 0, (x1 - cxp) / rx, (y1 - cyp) / ry)
    dt = ang((x1 - cxp) / rx, (y1 - cyp) / ry, (-x1 - cxp) / rx, (-y1 - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, int(math.ceil(abs(dt) / (math.pi / 2) - 1e-9)))
    out, step = [], dt / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)

    def pt(t):
        return (cx + rx * math.cos(t) * cp - ry * math.sin(t) * sp,
                cy + rx * math.cos(t) * sp + ry * math.sin(t) * cp)

    def der(t):
        return (-rx * math.sin(t) * cp - ry * math.cos(t) * sp,
                -rx * math.sin(t) * sp + ry * math.cos(t) * cp)
    for i in range(n):
        a, b = t1 + i * step, t1 + (i + 1) * step
        pa, pb, da, db = pt(a), pt(b), der(a), der(b)
        out.append(("C", (pa[0] + k * da[0], pa[1] + k * da[1]),
                    (pb[0] - k * db[0], pb[1] - k * db[1]), pb if i < n - 1 else p1))
    return out


def parse_path(d):
    """Path data -> list of subpaths: {'start': p, 'segs': [...], 'closed': bool}."""
    tokens = TOKEN.findall(d or "")
    subs, cur, start, pos = [], None, (0.0, 0.0), (0.0, 0.0)
    last_cmd, last_ctrl = None, None
    i, cmd = 0, None
    while i < len(tokens):
        if tokens[i][0]:
            cmd = tokens[i][0]
            i += 1
            if cmd in "Zz":
                if cur is not None:
                    cur["closed"] = True
                    pos = cur["start"]
                    cur = None
                last_cmd = "Z"
                continue
        elif cmd is None:
            raise svgsafe.SvgError("path data does not start with a command")
        elif cmd in "Zz":
            raise svgsafe.SvgError("numbers after Z in path data")
        up, rel = cmd.upper(), cmd.islower()
        n = NARGS[up]
        if i + n > len(tokens) or any(tokens[j][0] for j in range(i, i + n)):
            raise svgsafe.SvgError("path command %s is missing numbers" % cmd)
        a = [float(tokens[j][1]) for j in range(i, i + n)]
        i += n

        def P(x, y):
            return (pos[0] + x, pos[1] + y) if rel else (x, y)
        if up == "M":
            pos = P(a[0], a[1])
            cur = {"start": pos, "segs": [], "closed": False}
            subs.append(cur)
            cmd = "l" if rel else "L"
            last_cmd = "M"
            continue
        if cur is None:
            cur = {"start": pos, "segs": [], "closed": False}
            subs.append(cur)
        if up == "L":
            pos = P(a[0], a[1])
            cur["segs"].append(("L", pos))
        elif up == "H":
            pos = (pos[0] + a[0] if rel else a[0], pos[1])
            cur["segs"].append(("L", pos))
        elif up == "V":
            pos = (pos[0], pos[1] + a[0] if rel else a[0])
            cur["segs"].append(("L", pos))
        elif up == "C":
            c1, c2, e = P(a[0], a[1]), P(a[2], a[3]), P(a[4], a[5])
            cur["segs"].append(("C", c1, c2, e))
            last_ctrl, pos = c2, e
        elif up == "S":
            c1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_cmd in ("C", "S") else pos
            c2, e = P(a[0], a[1]), P(a[2], a[3])
            cur["segs"].append(("C", c1, c2, e))
            last_ctrl, pos = c2, e
        elif up == "Q":
            c, e = P(a[0], a[1]), P(a[2], a[3])
            cur["segs"].append(("Q", c, e))
            last_ctrl, pos = c, e
        elif up == "T":
            c = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_cmd in ("Q", "T") else pos
            e = P(a[0], a[1])
            cur["segs"].append(("Q", c, e))
            last_ctrl, pos = c, e
        elif up == "A":
            e = P(a[5], a[6])
            cur["segs"].extend(arc_to_cubics(pos, a[0], a[1], a[2], bool(a[3]), bool(a[4]), e))
            pos = e
        last_cmd = up
    return [s for s in subs if s["segs"]]


def _num(el, key, default=0.0):
    raw = el.get(key)
    if raw is None:
        return default
    m = NUM.match(raw.strip())
    if not m or raw.strip().endswith("%"):
        raise svgsafe.SvgError("%s=%r on <%s>: only plain numbers are supported" % (key, raw, local(el.tag)))
    return float(m.group(0))


def shape_subpaths(el):
    tag = local(el.tag)
    if tag == "path":
        return parse_path(el.get("d"))
    if tag == "rect":
        x, y, w, h = _num(el, "x"), _num(el, "y"), _num(el, "width"), _num(el, "height")
        rx = _num(el, "rx", -1)
        ry = _num(el, "ry", -1)
        rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
        rx, ry = max(0, min(rx, w / 2)), max(0, min(ry, h / 2))
        if w <= 0 or h <= 0:
            return []
        if rx == 0 or ry == 0:
            d = "M%f %fH%fV%fH%fZ" % (x, y, x + w, y + h, x)
        else:
            d = ("M%f %fH%fA%f %f 0 0 1 %f %fV%fA%f %f 0 0 1 %f %fH%fA%f %f 0 0 1 %f %fV%fA%f %f 0 0 1 %f %fZ"
                 % (x + rx, y, x + w - rx, rx, ry, x + w, y + ry, y + h - ry, rx, ry, x + w - rx, y + h,
                    x + rx, rx, ry, x, y + h - ry, y + ry, rx, ry, x + rx, y))
        return parse_path(d)
    if tag in ("circle", "ellipse"):
        cx, cy = _num(el, "cx"), _num(el, "cy")
        rx = _num(el, "r") if tag == "circle" else _num(el, "rx")
        ry = rx if tag == "circle" else _num(el, "ry")
        if rx <= 0 or ry <= 0:
            return []
        return parse_path("M%f %fA%f %f 0 1 1 %f %fA%f %f 0 1 1 %f %fZ"
                          % (cx + rx, cy, rx, ry, cx - rx, cy, rx, ry, cx + rx, cy))
    if tag == "line":
        return parse_path("M%f %fL%f %f" % (_num(el, "x1"), _num(el, "y1"), _num(el, "x2"), _num(el, "y2")))
    if tag in ("polyline", "polygon"):
        v = [float(x) for x in NUM.findall(el.get("points") or "")]
        if len(v) < 4:
            return []
        d = "M" + " L".join("%f %f" % (v[k], v[k + 1]) for k in range(0, len(v) - 1, 2))
        return parse_path(d + ("Z" if tag == "polygon" else ""))
    return None


def _xf(sub, m):
    segs = []
    for s in sub["segs"]:
        segs.append((s[0],) + tuple(apply(m, p) for p in s[1:]))
    return {"start": apply(m, sub["start"]), "segs": segs, "closed": sub["closed"]}


def load(path):
    """Return {'viewBox', 'drawables', 'unsupported', 'root'} for an SVG file."""
    root, _ = svgsafe.parse(path)
    vb = root.get("viewBox")
    if vb:
        vals = [float(x) for x in NUM.findall(vb)]
    else:
        vals = [0, 0, _num(root, "width", 0), _num(root, "height", 0)]
    if len(vals) != 4 or vals[2] <= 0 or vals[3] <= 0:
        raise svgsafe.SvgError("%s: no usable viewBox (or width/height)" % path)
    ids = {}
    for el in root.iter():
        if el.get("id") and el.get("id") not in ids:
            ids[el.get("id")] = el
    out, unsupported = [], set()
    budget = [svgsafe.MAX_EXPANDED]     # elements visited, <use> followed: svgsafe.parse checked it, this enforces it

    def prop(el, name, inherited):
        v = svgsafe.style_map(el).get(name, el.get(name))
        return inherited.get(name) if v is None or v.strip() == "inherit" else v.strip()

    def walk(el, m, inh, groups, depth):
        tag = local(el.tag)
        budget[0] -= 1
        if budget[0] < 0 or depth > svgsafe.MAX_DEPTH:
            raise svgsafe.SvgError("%s: too many elements once <use> references are followed; refused" % path)
        if not isinstance(tag, str):
            return
        if tag in SKIP:
            if tag == "style" and (el.text or "").strip():
                unsupported.add("CSS in <style>")
            return
        if tag in ("text", "image", "foreignObject"):
            unsupported.add("<%s>" % tag)
            return
        for bad in ("filter", "mask", "clip-path"):
            if el.get(bad) or bad in svgsafe.style_map(el):
                unsupported.add(bad)
        if el.get("class"):
            unsupported.add("CSS classes")
        m = mul(m, parse_transform(el.get("transform")))
        st = dict(inh)
        for name in ("fill", "fill-rule", "stroke", "stroke-width", "fill-opacity", "stroke-opacity"):
            st[name] = prop(el, name, inh)
        op = svgsafe.style_map(el).get("opacity", el.get("opacity"))
        if op is not None:
            st["opacity"] = inh.get("opacity", 1.0) * _f(op, 1.0)
        if el.get("display") == "none" or svgsafe.style_map(el).get("display") == "none":
            return
        gid = groups + ([el.get("id")] if el.get("id") else [])
        if tag in ("svg", "g", "a"):
            for child in el:
                walk(child, m, st, gid, depth + 1)
            return
        if tag == "use":
            ref = None
            for k, v in el.attrib.items():
                if local(k) == "href":
                    ref = v
            target = ids.get((ref or "")[1:]) if ref and ref.startswith("#") else None
            if target is None:
                unsupported.add("<use> of %s" % (ref or "nothing"))
                return
            walk(target, mul(m, (1, 0, 0, 1, _num(el, "x"), _num(el, "y"))), st, gid, depth + 1)
            return
        subs = shape_subpaths(el)
        if subs is None:
            unsupported.add("<%s>" % tag)
            return
        if not subs:
            return
        d = {"subpaths": [_xf(s, m) for s in subs], "groups": gid, "tag": tag, "el": el, "paint_server": False,
             "rule": "evenodd" if st.get("fill-rule") == "evenodd" else "nonzero",
             "opacity": st.get("opacity", 1.0), "fill": None, "stroke": None,
             "scale": math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))}
        fill = st.get("fill") or "black"
        if fill.lower() not in ("none", "transparent"):
            got = svgsafe.parse_paint(fill)
            if got is None:
                unsupported.add("gradient or pattern paint" if fill.startswith("url(") else "paint %r" % fill[:40])
                d["paint_server"] = True
            elif got[1] > 0:            # the colour's own alpha counts: #00000000 draws nothing
                d["fill"] = got[0]
                d["fill_opacity"] = _f(st.get("fill-opacity"), 1.0) * got[1]
        stroke = st.get("stroke")
        if stroke and stroke.lower() not in ("none", "transparent"):
            got = svgsafe.parse_paint(stroke)
            if got is None:
                unsupported.add("gradient or pattern paint" if stroke.startswith("url(") else "paint %r" % stroke[:40])
            elif got[1] > 0:
                d["stroke"] = got[0]
                d["stroke_width"] = _f(st.get("stroke-width"), 1.0) * d["scale"]
                d["stroke_opacity"] = _f(st.get("stroke-opacity"), 1.0) * got[1]
        if d["fill"] is not None or d["stroke"] is not None or d["paint_server"]:
            out.append(d)

    walk(root, IDENT, {"opacity": 1.0}, [], 0)
    return {"viewBox": vals, "drawables": out, "unsupported": sorted(unsupported), "root": root}


def _f(raw, default):
    if raw is None:
        return default
    try:
        raw = raw.strip()
        return float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)
    except ValueError:
        return default


def flatten(sub, tol=0.05):
    """Subpath -> list of points (curves cut into short lines)."""
    pts = [sub["start"]]
    for s in sub["segs"]:
        p0 = pts[-1]
        if s[0] == "L":
            pts.append(s[1])
            continue
        ctrl = s[1:]
        length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip((p0,) + ctrl[:-1], ctrl))
        n = max(2, min(200, int(math.sqrt(length / max(tol, 1e-6)) * 1.5) + 1))
        for k in range(1, n + 1):
            t = k / float(n)
            u = 1 - t
            if s[0] == "Q":
                c, e = ctrl
                pts.append((u * u * p0[0] + 2 * u * t * c[0] + t * t * e[0],
                            u * u * p0[1] + 2 * u * t * c[1] + t * t * e[1]))
            else:
                c1, c2, e = ctrl
                pts.append((u ** 3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * e[0],
                            u ** 3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * e[1]))
    return pts


def bbox(drawables, tol=0.05):
    xs, ys = [], []
    for d in drawables:
        grow = d.get("stroke_width", 0) / 2.0 if d.get("stroke") else 0
        for sub in d["subpaths"]:
            for x, y in flatten(sub, tol):
                xs += [x - grow, x + grow]
                ys += [y - grow, y + grow]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def fmt(v):
    s = ("%.2f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def to_d(subpaths):
    """Subpaths -> compact absolute path data."""
    out = []
    for sub in subpaths:
        out.append("M%s %s" % (fmt(sub["start"][0]), fmt(sub["start"][1])))
        for s in sub["segs"]:
            out.append(s[0] + " ".join("%s %s" % (fmt(p[0]), fmt(p[1])) for p in s[1:]))
        if sub["closed"]:
            out.append("Z")
    return "".join(out)


def moved(d, scale, dx, dy):
    """Copy of a drawable, scaled then shifted."""
    m = (scale, 0, 0, scale, dx, dy)
    out = dict(d)
    out["subpaths"] = [_xf(sub, m) for sub in d["subpaths"]]
    if d.get("stroke"):
        out["stroke_width"] = d["stroke_width"] * scale
    return out


def drawable_svg(d, fill=None):
    """One drawable as a <path> element with absolute coordinates."""
    attrs = []
    if d["fill"] is not None:
        attrs.append('fill="%s"' % (fill or svgsafe.to_hex(d["fill"])))
        op = d.get("fill_opacity", 1.0) * d["opacity"]
        if op < 1:
            attrs.append('fill-opacity="%s"' % fmt(op))
    else:
        attrs.append('fill="none"')
    if d["rule"] == "evenodd":
        attrs.append('fill-rule="evenodd"')
    if d.get("stroke"):
        attrs.append('stroke="%s" stroke-width="%s" stroke-linejoin="round" stroke-linecap="round"'
                     % (fill or svgsafe.to_hex(d["stroke"]), fmt(d["stroke_width"])))
    return '<path %s d="%s"/>' % (" ".join(attrs), to_d(d["subpaths"]))
