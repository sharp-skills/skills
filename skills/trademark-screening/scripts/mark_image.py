#!/usr/bin/env python3
"""Make the image of a figurative mark for a trade mark application.

Renders the mark on white, trims the surrounding white, and writes PNG plus
JPG (JPG needs `sips` on macOS or ImageMagick). The input is only read.

What is sourced (USPTO, special form drawings, read 2026-12-27,
https://www.uspto.gov/trademarks/basics/mark-drawings-trademarks):
JPG; 5 MB or smaller; file name under 256 characters; as little white space as
possible around the design; RGB, not CMYK; black on white unless colour is
claimed, colour on white if it is. The script checks size and name length.
UKIPO and EUIPO image rules were NOT verified: read the office's upload page.

A word mark in standard characters needs no image at all.

  mark_image.py logo.svg --out work/filing
  mark_image.py logo.svg --black --out work/filing     # repaint every shape black
"""
import argparse
import os
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pngio  # noqa: E402
import render  # noqa: E402
import safeio  # noqa: E402
import svgsafe  # noqa: E402


def trimmed_on_white(src, dst_png, longest=900, margin=0.03, inputs=()):
    work = safeio.scratch_dir("mark-image-")
    try:
        tmp = os.path.join(work, "full.png")
        render.render_image(src, tmp, longest, bg="#ffffff")
        w, h, px = pngio.read(tmp)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    xs, ys = [], []
    for y in range(h):
        row = px[y * w * 4:(y + 1) * w * 4]
        hit = [x for x in range(w) if min(row[x * 4:x * 4 + 3]) < 245]
        if hit:
            ys.append(y)
            xs += [hit[0], hit[-1]]
    if not ys:
        raise svgsafe.SvgError("the mark renders blank on white (white-only artwork?). Use the black version.")
    m = int(max(max(xs) - min(xs), ys[-1] - ys[0]) * margin) + 1
    cw, ch, cpx = pngio.crop(w, h, px, min(xs) - m, ys[0] - m, max(xs) + m + 1, ys[-1] + m + 1)
    safeio.check_target(dst_png, inputs, force=True)
    pngio.write(dst_png, cw, ch, cpx)
    return cw, ch


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mark", help="SVG (preferred) or PNG/JPG of the mark")
    ap.add_argument("--out", required=True, help="output folder")
    ap.add_argument("--black", action="store_true", help="SVG only: repaint all shapes black first")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    try:
        out = svgsafe.prepare_out_dir(a.out, [a.mark], a.force)
        src = a.mark
        if a.black:
            if not a.mark.lower().endswith(".svg"):
                raise svgsafe.SvgError("--black needs an SVG input")
            root, _ = svgsafe.parse(a.mark)
            for note in svgsafe.flatten(root, "#000000"):
                print("note: " + note)
            src = svgsafe.out_path(out, "mark-black.svg")
            svgsafe.write_out(src, svgsafe.serialise(root), [a.mark], out)
            print("note: black version made by repainting; shapes of different colours that touched are "
                  "now one. Look at it: it must still be the mark as used.")
        png = svgsafe.out_path(out, "mark-on-white.png")
        w, h = trimmed_on_white(src, png, inputs=[a.mark])
        print("wrote %s (%dx%d)" % (png, w, h))
        jpg = svgsafe.out_path(out, "mark-on-white.jpg")
        work = safeio.scratch_dir("mark-jpg-")     # the converter writes here, never straight into the folder
        try:
            tmp_jpg = os.path.join(work, "mark.jpg")
            if shutil.which("sips"):
                cmd = ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "95", png, "--out", tmp_jpg]
            elif shutil.which("magick"):
                cmd = ["magick", png, "-background", "white", "-flatten", "-quality", "95", tmp_jpg]
            else:
                cmd = None
            made = bool(cmd) and subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                timeout=60).returncode == 0 and os.path.isfile(tmp_jpg)
            if made:
                safeio.place(tmp_jpg, jpg, [a.mark], out)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if made:
            size = os.path.getsize(jpg)
            ok = size <= 5 * 1024 * 1024 and len(os.path.basename(jpg)) < 256
            print("wrote %s (%d bytes) %s" % (jpg, size, "within the USPTO size and name limits" if ok
                                               else "OVER the USPTO 5 MB limit"))
        else:
            print("JPG NOT made: no sips or ImageMagick here. Convert the PNG before a USPTO filing.")
            sys.exit(3)
        print("Open the image and compare it with the mark as actually used: the drawing must match the "
              "specimen. UKIPO/EUIPO format rules not verified here.")
    except (svgsafe.SvgError, pngio.PngError, safeio.WriteRefused, OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write("error: %s\n" % exc)
        sys.exit(3 if "no renderer" in str(exc) else 2)


if __name__ == "__main__":
    main()
