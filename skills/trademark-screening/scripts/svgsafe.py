"""Shared helpers: load SVG as untrusted input, colours, safe output paths.

Standard library only. Imported by the other scripts in this folder.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
MAX_BYTES = 5 * 1024 * 1024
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
    return root, text


def local(tag):
    return tag.split("}", 1)[1] if isinstance(tag, str) and "}" in tag else tag


def style_map(el):
    out = {}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def parse_colour(value):
    """Return (r, g, b) 0-255 or None for none/currentColor/url()/unknown."""
    if value is None:
        return None
    v = value.strip().lower()
    if v in NAMED:
        v = NAMED[v]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h[:3])
        elif len(h) in (6, 8):
            h = h[:6]
        else:
            return None
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    m = re.fullmatch(r"rgba?\(([^)]+)\)", v)
    if m:
        parts = re.split(r"[,\s/]+", m.group(1).strip())
        try:
            rgb = []
            for p in parts[:3]:
                rgb.append(round(float(p[:-1]) * 2.55) if p.endswith("%") else round(float(p)))
            return tuple(max(0, min(255, c)) for c in rgb)
        except ValueError:
            return None
    return None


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
    root.set("fill", colour)
    for el in root.iter():
        for a in ("fill", "stroke"):
            v = el.get(a)
            if v is not None and v.strip().lower() != "none":
                el.set(a, colour)
        for a in ("opacity", "fill-opacity", "stroke-opacity"):
            if el.get(a) is not None:
                del el.attrib[a]
                notes.append("opacity removed")
        st = style_map(el)
        if st:
            for k in list(st):
                if k in ("fill", "stroke") and st[k].lower() != "none":
                    st[k] = colour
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
    """Create the output folder; never let an output land on an input file."""
    out = os.path.abspath(out)
    for p in inputs:
        ap = os.path.abspath(p)
        if os.path.dirname(ap) == out:
            raise SvgError("output folder %s holds the input %s; choose another folder so the "
                           "original cannot be overwritten" % (out, os.path.basename(p)))
    if os.path.isdir(out) and os.listdir(out) and not force:
        raise SvgError("output folder %s is not empty; pass --force to write into it "
                       "(existing files with the same names will be replaced)" % out)
    os.makedirs(out, exist_ok=True)
    return out


def out_path(out_dir, *parts):
    """Join and check the result stays inside out_dir."""
    out_dir = os.path.abspath(out_dir)
    p = os.path.abspath(os.path.join(out_dir, *parts))
    if os.path.commonpath([p, out_dir]) != out_dir:
        raise SvgError("refusing to write outside %s" % out_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p
