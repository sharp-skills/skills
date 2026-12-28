#!/usr/bin/env python3
"""Render an SVG (or an HTML page made by these scripts) to PNG.

Tries, in order: Chrome/Chromium/Edge (headless), rsvg-convert, resvg, Inkscape,
then a built-in pure-Python renderer that needs no program at all. A renderer
that is installed but fails (a browser that cannot start in a sandbox) is
skipped and the next one is used; the script says which one drew the picture.
The built-in one draws solid-colour shapes only and refuses gradients, filters,
masks, text and CSS rather than draw them wrongly. Nothing is installed or
fetched. If nothing can draw the file the script exits 3, so the caller can
report "not rendered" instead of guessing what the mark looks like.
(macOS sips and Quick Look were tested and are not used: sips shifts gradient
colours, Quick Look drops transparency.)

Safety: with a browser, the SVG is shown through <img> inside a wrapper page
with a strict Content-Security-Policy, so scripts inside the SVG do not run and
external files are not loaded. The browser gets its own temporary profile and
only the process started here is ever stopped.

  render.py logo.svg --size 512 --out work/logo-512.png
  render.py logo.svg --size 64 --bg '#111111' --pad 0.1 --out work/dark-64.png
  render.py --which          # print the renderer that would be used
"""
import argparse
import base64
import os
import shutil
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import svgsafe  # noqa: E402

BROWSERS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]
NO_RENDERER = ("no renderer could draw this (tried: %s). Nothing was rendered: report the visual "
               "checks as NOT DONE.")
BROKEN = {}   # renderer kind -> reason it failed in this run; it is not tried again
LAST = {"kind": None}


def find_renderers():
    """Renderers to try, best first: [(kind, path)].

    LOGO_RENDERER=none switches rendering off; LOGO_RENDERER=<kind> forces one of
    browser, rsvg-convert, resvg, inkscape, builtin. LOGO_BROWSER names a browser binary.
    The last entry is always the built-in pure-Python renderer, which needs no program
    but only draws solid-colour shapes and refuses anything else.
    """
    want = os.environ.get("LOGO_RENDERER", "").lower()
    if want == "none":
        return []
    found = []
    env = os.environ.get("LOGO_BROWSER")
    for cand in ([env] if env else []) + BROWSERS:
        path = cand if os.path.isfile(cand) else shutil.which(cand)
        if path:
            found.append(("browser", path))
            break
    for kind in ("rsvg-convert", "resvg", "inkscape"):
        path = shutil.which(kind)
        if path:
            found.append((kind, path))
    found.append(("builtin", "python"))
    if want:
        found = [f for f in found if f[0] == want]
    return found


def find_renderer():
    """First renderer that has not failed in this run: (kind, path) or (None, None)."""
    for kind, path in find_renderers():
        if kind not in BROKEN:
            return kind, path
    return None, None


def _run(cmd, timeout=90):
    """Run a child in its own process group; on timeout stop that group only."""
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            start_new_session=(os.name != "nt"))
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.kill()
        proc.communicate()
        raise svgsafe.SvgError("renderer timed out after %ds" % timeout)
    return proc.returncode, err.decode("utf-8", "replace")


def _browser_shot(browser, html, out_png, width, height):
    try:
        tmp = tempfile.mkdtemp(prefix="logo-render-")
    except OSError as exc:
        raise svgsafe.SvgError("cannot create a temporary folder for the browser profile (%s)" % exc)
    try:
        page = os.path.join(tmp, "page.html")
        with open(page, "w", encoding="utf-8") as fh:
            fh.write(html)
        shot = os.path.join(tmp, "shot.png")
        cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
               "--no-default-browser-check", "--disable-extensions", "--disable-sync",
               "--user-data-dir=" + os.path.join(tmp, "profile"),
               "--force-device-scale-factor=1", "--default-background-color=00000000",
               "--window-size=%d,%d" % (width, height), "--screenshot=" + shot,
               "file://" + page]
        try:
            code, err = _run(cmd)
        except OSError as exc:
            raise svgsafe.SvgError("browser could not be started (%s)" % exc)
        if not os.path.isfile(shot):
            raise svgsafe.SvgError("browser produced no image (exit %s): %s" % (code, err[-300:]))
        shutil.move(shot, out_png)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


CSP = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
       "img-src data:; style-src 'unsafe-inline'\">")


def data_uri(path):
    """data: URI for an SVG or raster file, for use in <img> only."""
    ext = os.path.splitext(path)[1].lower()
    mime = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}.get(ext)
    if not mime:
        raise svgsafe.SvgError("%s: unsupported image type" % path)
    if mime == "image/svg+xml":
        raw = svgsafe.read_text(path).encode("utf-8")
    else:
        if os.path.getsize(path) > 20 * 1024 * 1024:
            raise svgsafe.SvgError("%s: larger than 20 MB" % path)
        with open(path, "rb") as fh:
            raw = fh.read()
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def render_image(src, out_png, width, height=None, bg=None, pad=0.0, circle=False):
    """Render an image file, contained and centred, onto a width x height canvas.

    Tries each available renderer in turn; one that is present but fails (a browser that
    cannot start in a sandbox, for instance) is skipped for the rest of the run.
    Returns the kind that produced the picture.
    """
    height = height or width
    if bg is not None and svgsafe.parse_colour(bg) is None:
        raise svgsafe.SvgError("background colour %r not understood" % bg)
    if not os.path.isfile(src):
        raise svgsafe.SvgError("%s: file not found" % src)
    if src.lower().endswith(".svg"):
        svgsafe.parse(src)      # a bad input is the input's fault, not a renderer's: refuse it here
    tried = []
    for kind, path in find_renderers():
        if kind in BROKEN:
            tried.append("%s (failed earlier: %s)" % (kind, BROKEN[kind]))
            continue
        try:
            _render_with(kind, path, src, out_png, width, height, bg, pad, circle)
            if kind != LAST["kind"]:
                LAST["kind"] = kind
                sys.stderr.write("renderer: %s%s\n" % (kind, "" if not tried else " (after: %s)" % "; ".join(tried)))
            return kind
        except _Unsuitable as exc:
            tried.append("%s (%s)" % (kind, exc))
        except svgsafe.SvgError as exc:
            if kind == "builtin":
                tried.append("builtin (%s)" % exc)
            else:
                BROKEN[kind] = str(exc)[:160]
                tried.append("%s (%s)" % (kind, BROKEN[kind]))
    raise svgsafe.SvgError(NO_RENDERER % ("; ".join(tried) or "nothing available"))


class _Unsuitable(svgsafe.SvgError):
    """This renderer cannot do this particular job; it is not broken."""


def _render_with(kind, path, src, out_png, width, height, bg, pad, circle):
    if kind == "builtin":
        import svgraster
        svgraster.render(src, out_png, width, height, bg, pad, circle)
        return
    if kind == "browser":
        inner_w, inner_h = width * (1 - 2 * pad), height * (1 - 2 * pad)
        css_bg = svgsafe.to_hex(svgsafe.parse_colour(bg)) if bg else "transparent"
        html = ("<!doctype html><meta charset=utf-8>%s<style>html,body{margin:0;background:transparent}"
                "div{width:%dpx;height:%dpx;background:%s;display:flex;align-items:center;"
                "justify-content:center;%s}img{width:%.2fpx;height:%.2fpx;object-fit:contain}"
                "</style><div><img src=\"%s\"></div>"
                % (CSP, width, height, css_bg, "border-radius:50%;" if circle else "",
                   inner_w, inner_h, data_uri(src)))
        _browser_shot(path, html, out_png, width, height)
        return
    if not src.lower().endswith(".svg"):
        raise _Unsuitable("reads SVG only")
    if pad or circle or height != width:
        raise _Unsuitable("no padding, circle crop or non-square canvas")
    _refuse_external(src)
    if kind == "rsvg-convert":
        cmd = [path, "-w", str(width), "-h", str(height), "-a", "-o", out_png]
        if bg:
            cmd += ["-b", bg]
        cmd.append(src)
    elif kind == "resvg":
        cmd = [path, "-w", str(width), "-h", str(height)]
        if bg:
            cmd += ["--background", bg]
        cmd += [src, out_png]
    else:
        cmd = [path, src, "--export-type=png", "--export-filename=" + out_png,
               "-w", str(width), "-h", str(height)]
        if bg:
            cmd += ["--export-background=" + bg]
    code, err = _run(cmd)
    if code != 0 or not os.path.isfile(out_png):
        raise svgsafe.SvgError("exit %s: %s" % (code, err[-200:]))


def _refuse_external(src):
    """Non-browser renderers read the file directly: refuse outside references."""
    root, _ = svgsafe.parse(src)
    for el in root.iter():
        for k, v in el.attrib.items():
            if svgsafe.local(k) == "href" and not v.startswith("#"):
                raise svgsafe.SvgError("%s references %r; refused. Run svg_lint.py." % (src, v[:60]))


def render_html(html, out_png, width, height):
    """Screenshot a page built by these scripts. Needs a working browser."""
    for kind, path in find_renderers():
        if kind != "browser":
            continue
        if kind in BROKEN:
            raise svgsafe.SvgError("the browser failed earlier in this run: %s" % BROKEN[kind])
        try:
            _browser_shot(path, html, out_png, width, height)
            return
        except svgsafe.SvgError as exc:
            BROKEN[kind] = str(exc)[:160]
            raise svgsafe.SvgError("the browser is installed but did not produce a picture: %s" % BROKEN[kind])
    raise svgsafe.SvgError("a page screenshot needs Chrome, Chromium or Edge")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?")
    ap.add_argument("--out")
    ap.add_argument("--size", type=int, default=512, help="canvas width in px (default 512)")
    ap.add_argument("--height", type=int, help="canvas height (default: same as --size)")
    ap.add_argument("--bg", help="background colour; default transparent")
    ap.add_argument("--pad", type=float, default=0.0, help="padding as a fraction of the canvas, 0-0.45")
    ap.add_argument("--circle", action="store_true", help="clip the canvas to a circle (avatar preview)")
    ap.add_argument("--force", action="store_true", help="replace an existing output file")
    ap.add_argument("--which", action="store_true", help="print the renderer and exit")
    a = ap.parse_args()
    if a.which:
        found = find_renderers()
        for kind, path in found:
            print("%s\t%s" % (kind, path))
        if not found:
            print("rendering is switched off (LOGO_RENDERER=none)")
        print("Listed = present, not proven to work: each is tried in this order and skipped if it fails.")
        sys.exit(0 if found else 3)
    if not a.src or not a.out:
        ap.error("src and --out are required")
    if not 1 <= a.size <= 4096 or not 0 <= a.pad <= 0.45:
        ap.error("--size must be 1-4096 and --pad 0-0.45")
    out = os.path.abspath(a.out)
    if os.path.abspath(a.src) == out:
        svgsafe.die("output would overwrite the input")
    if os.path.exists(out) and not a.force:
        svgsafe.die("%s exists; pass --force to replace it" % out)
    if not os.path.isdir(os.path.dirname(out)):
        svgsafe.die("folder %s does not exist" % os.path.dirname(out))
    try:
        kind = render_image(a.src, out, a.size, a.height, a.bg, a.pad, a.circle)
    except svgsafe.SvgError as exc:
        sys.stderr.write("error: %s\n" % exc)
        sys.exit(3 if "no renderer" in str(exc) else 2)
    print("rendered %s (%dx%d) with the %s renderer. Open it and look before saying anything about it."
          % (out, a.size, a.height or a.size, kind))


if __name__ == "__main__":
    main()
