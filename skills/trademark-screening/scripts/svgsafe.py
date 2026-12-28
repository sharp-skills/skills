"""Shared helpers: load SVG as untrusted input, colours, safe output paths.

Standard library only. Imported by the other scripts in this folder.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safeio  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
MAX_BYTES = 5 * 1024 * 1024
MAX_EXPANDED = 20000    # elements once every <use> is followed: a logo has tens, a bomb has millions
MAX_DEPTH = 100         # nesting, <use> hops included
MAX_CANVAS = 4096       # pixels per side of anything rendered here
PAINT_ATTRS = ("fill", "stroke", "stop-color", "flood-color", "lighting-color")

NAMED = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000",
    "blue": "#0000ff", "yellow": "#ffff00", "orange": "#ffa500", "purple": "#800080",
    "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "navy": "#000080",
    "teal": "#008080", "maroon": "#800000", "olive": "#808000", "lime": "#00ff00",
    "aqua": "#00ffff", "cyan": "#00ffff", "fuchsia": "#ff00ff", "magenta": "#ff00ff",
    "pink": "#ffc0cb", "brown": "#a52a2a", "gold": "#ffd700",
}


class SvgError(Exception):
    pass


def die(msg, code=2):
    sys.stderr.write("error: %s\n" % msg)
    sys.exit(code)


def read_text(path):
    """Read an SVG as text; refuse oversized files and entity declarations."""
    if not os.path.isfile(path):
        raise SvgError("%s: file not found" % path)
    if os.path.getsize(path) > MAX_BYTES:
        raise SvgError("%s: larger than 5 MB; a logo file should not be" % path)
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SvgError("%s: not UTF-8 text" % path)
    if re.search(r"<!ENTITY", text, re.I):
        # Entity expansion is the classic XML bomb; logos never need it.
        raise SvgError("%s: declares XML entities; refused" % path)
    return text


def parse(path):
    """Return (root element, text). Raises SvgError on anything that is not SVG."""
    text = read_text(path)
    try:
        root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", text))
    except ET.ParseError as exc:
        raise SvgError("%s: not well-formed XML (%s)" % (path, exc))
    if local(root.tag) != "svg":
        raise SvgError("%s: root element is <%s>, not <svg>" % (path, local(root.tag)))
    n = expanded_size(root)
    if n > MAX_EXPANDED:
        raise SvgError("%s: expands to more than %d elements through <use> references; refused "
                       "(a logo does not need that, and drawing it could exhaust memory)" % (path, MAX_EXPANDED))
    return root, text


def expanded_size(root):
    """Elements a renderer would visit with every local <use> followed, capped at MAX_EXPANDED + 1.

    Depth alone does not bound the work: forty groups that each use the previous one twice
    are small on disk and 2**40 shapes when drawn. Counted with a memo, so the check is linear.
    """
    ids = {}
    for el in root.iter():
        if el.get("id") and el.get("id") not in ids:
            ids[el.get("id")] = el
    cap, memo, on_path = MAX_EXPANDED + 1, {}, set()

    def size(el, depth):
        key = id(el)
        if key in memo:
            return memo[key]
        if key in on_path:
            raise SvgError("a <use> element refers back to its own ancestor; refused")
        if depth > MAX_DEPTH:
            raise SvgError("elements nested deeper than %d levels (with <use> followed); refused" % MAX_DEPTH)
        on_path.add(key)
        total = 1
        for child in el:
            total = min(cap, total + size(child, depth + 1))
        if local(el.tag) == "use":
            ref = next((v for k, v in el.attrib.items() if local(k) == "href"), "")
            target = ids.get(ref[1:]) if ref.startswith("#") else None
            if target is not None:
                total = min(cap, total + size(target, depth + 1))
        on_path.discard(key)
        memo[key] = total
        return total
    return size(root, 0)


def local(tag):
    return tag.split("}", 1)[1] if isinstance(tag, str) and "}" in tag else tag


def style_map(el):
    out = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def parse_paint(value):
    """Return ((r, g, b), alpha 0-1) or None for none/currentColor/url()/unknown.

    The alpha of #rrggbbaa, #rgba and rgb()/rgba() is kept: dropping it would turn a
    fully transparent shape into a solid one.
    """
    if value is None:
        return None
    v = value.strip().lower()
    if v in NAMED:
        v = NAMED[v]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        elif len(h) not in (6, 8):
            return None
        alpha = int(h[6:8], 16) / 255.0 if len(h) == 8 else 1.0
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)), alpha
    m = re.fullmatch(r"rgba?\(([^)]+)\)", v)
    if m:
        parts = [p for p in re.split(r"[,\s/]+", m.group(1).strip()) if p]
        if len(parts) not in (3, 4):
            return None
        try:
            rgb = []
            for p in parts[:3]:
                rgb.append(round(float(p[:-1]) * 2.55) if p.endswith("%") else round(float(p)))
            alpha = 1.0
            if len(parts) == 4:
                alpha = float(parts[3][:-1]) / 100 if parts[3].endswith("%") else float(parts[3])
            if alpha != alpha or any(c != c for c in rgb):      # NaN
                return None
            return tuple(max(0, min(255, c)) for c in rgb), max(0.0, min(1.0, alpha))
        except (ValueError, OverflowError):
            return None
    return None


def parse_colour(value):
    """Return (r, g, b) for a fully opaque colour, else None (also for a colour with alpha:
    callers that want one solid colour, such as a background, must not get a guess)."""
    got = parse_paint(value)
    return got[0] if got and got[1] >= 0.999 else None


def to_hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def luminance(rgb):
    """WCAG 2.x relative luminance."""
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def paints(root):
    """Yield (element, attribute, raw value) for every paint, incl. style=""."""
    for el in root.iter():
        for a in PAINT_ATTRS:
            if el.get(a) is not None:
                yield el, a, el.get(a)
        for k, v in style_map(el).items():
            if k in PAINT_ATTRS:
                yield el, "style:" + k, v


def flatten(root, colour):
    """Return a copy-free in-place flat one-colour version of the tree.

    Every paint that is not 'none' becomes `colour`; gradients, patterns and
    opacity are removed. Overlapping shapes that relied on different colours
    merge into one blob: a one-colour mark often needs its own drawing, so the
    caller must look at the result.
    """
    notes = []
    if any(local(e.tag) == "style" for e in root.iter()):
        notes.append("has a <style> block: CSS colours are not rewritten; inspect the flat file")
    def invisible(v):
        got = parse_paint(v)
        return v.strip().lower() in ("none", "transparent") or (got is not None and got[1] <= 0.001)
    root.set("fill", colour)
    for el in root.iter():
        for a in ("fill", "stroke"):
            v = el.get(a)
            if v is not None and invisible(v):
                el.set(a, "none")       # a shape that was not visible must not become ink
            elif v is not None:
                el.set(a, colour)
        for a in ("opacity", "fill-opacity", "stroke-opacity"):
            if el.get(a) is not None:
                del el.attrib[a]
                notes.append("opacity removed")
        st = style_map(el)
        if st:
            for k in list(st):
                if k in ("fill", "stroke"):
                    st[k] = "none" if invisible(st[k]) else colour
                if k in ("opacity", "fill-opacity", "stroke-opacity"):
                    del st[k]
            el.set("style", ";".join("%s:%s" % kv for kv in st.items()))
    for parent in list(root.iter()):
        for child in list(parent):
            if local(child.tag) in ("linearGradient", "radialGradient", "pattern", "filter"):
                parent.remove(child)
                notes.append("<%s> removed" % local(child.tag))
    return sorted(set(notes))


def prefix_ids(root, prefix):
    """Give every id in the tree a prefix and rewrite the references to it.

    Two SVGs inlined on one page share one id space: a gradient called "g" in
    both makes the second logo take the first one's colours.
    """
    ids = set(el.get("id") for el in root.iter() if el.get("id"))
    if not ids:
        return 0
    for el in root.iter():
        if el.get("id"):
            el.set("id", prefix + el.get("id"))
        for k, v in list(el.attrib.items()):
            if k == "id":
                continue
            if local(k) == "href" and v.startswith("#") and v[1:] in ids:
                el.set(k, "#" + prefix + v[1:])
            elif "url(" in v:
                el.set(k, re.sub(r"url\(\s*['\"]?#([^)'\"\s]+)['\"]?\s*\)",
                                 lambda m: "url(#%s%s)" % (prefix if m.group(1) in ids else "", m.group(1)), v))
            elif local(k) in ("aria-labelledby", "aria-describedby"):
                el.set(k, " ".join(prefix + t if t in ids else t for t in v.split()))
    return len(ids)


def serialise(root):
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK)
    return ET.tostring(root, encoding="unicode")


def safe_stem(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.") or "logo"
    return stem[:60]


def prepare_out_dir(out, inputs, force=False):
    """Create the output folder; never let an output land on an input file.

    Compared after resolving links, so a folder that is a link to the input's folder,
    or an input reached through a link, is caught too.
    """
    out = os.path.abspath(out)
    if os.path.lexists(out) and not os.path.isdir(out):
        raise SvgError("%s is not a folder" % out)
    for p in inputs:
        if safeio.real(os.path.dirname(os.path.abspath(p))) == safeio.real(out):
            raise SvgError("output folder %s holds the input %s; choose another folder so the "
                           "original cannot be overwritten" % (out, os.path.basename(p)))
    if os.path.isdir(out) and os.listdir(out) and not force:
        raise SvgError("output folder %s is not empty; pass --force to write into it "
                       "(existing files with the same names will be replaced)" % out)
    os.makedirs(out, exist_ok=True)
    return out


def out_path(out_dir, *parts):
    """Join and check the result stays inside out_dir (links resolved)."""
    p = os.path.abspath(os.path.join(os.path.abspath(out_dir), *parts))
    if not safeio.inside(p, out_dir):
        raise SvgError("refusing to write outside %s" % out_dir)
    return p


def write_out(path, data, inputs=(), within=None):
    """Write text or bytes through safeio; a refusal becomes an SvgError."""
    try:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return safeio.write_bytes(path, data, inputs, within)
    except safeio.WriteRefused as exc:
        raise SvgError(str(exc))
    except OSError as exc:
        raise SvgError("cannot write %s (%s)" % (path, exc))
