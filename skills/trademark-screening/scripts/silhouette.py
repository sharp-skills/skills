#!/usr/bin/env python3
"""Coarse numeric comparison of two marks' silhouettes.

Renders both images (SVG, PNG or JPG), trims each to its ink, scales to the
same box and reports the overlap (intersection over union, 0-1), taking the
best of: as drawn, mirrored, and quarter turns. 1.00 = same silhouette.

This is a screen, not a legal test and not calibrated on any register: it
catches "same outline, mirrored" early and gives a number to put beside a
picture. Low overlap does NOT mean the marks are dissimilar (an eagle and
another eagle can score low); high overlap of two plain circles means little.
Always look at both and read the register record.

Exit 1 when overlap >= --threshold (default 0.75), 3 without a renderer.

  silhouette.py ours.svg theirs.png
  silhouette.py ours.svg a.png b.svg c.jpg --threshold 0.7
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pngio  # noqa: E402
import raster  # noqa: E402
import svgsafe  # noqa: E402

N = 48


def variants(m):
    def rot(g):
        return [list(r) for r in zip(*g[::-1])]
    out = [("as drawn", m), ("mirrored", [r[::-1] for r in m])]
    r = m
    for name in ("turned 90", "turned 180", "turned 270"):
        r = rot(r)
        out.append((name, r))
    return out


def iou(a, b):
    inter = union = 0
    for ra, rb in zip(a, b):
        for x, y in zip(ra, rb):
            inter += x & y
            union += x | y
    return inter / float(union) if union else 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ours")
    ap.add_argument("others", nargs="+")
    ap.add_argument("--threshold", type=float, default=0.75, help="0-1 (default 0.75)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not 0 <= a.threshold <= 1:
        ap.error("--threshold is a number from 0 to 1")
    try:
        base = raster.normalise(raster.mask_of(a.ours, 192), N)
        results = []
        for other in a.others:
            om = raster.normalise(raster.mask_of(other, 192), N)
            score, how = max((iou(base, v), name) for name, v in variants(om))
            results.append({"file": other, "overlap": round(score, 2), "best_match": how,
                            "close": score >= a.threshold})
    except (svgsafe.SvgError, pngio.PngError, OSError) as exc:
        sys.stderr.write("error: %s\n" % exc)
        sys.exit(3 if "no renderer" in str(exc) else 2)
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print("%.2f  %-11s %s%s" % (r["overlap"], r["best_match"], r["file"],
                                       "   <-- CLOSE: compare by eye, open its live site and register record"
                                       if r["close"] else ""))
    note = sys.stderr if a.json else sys.stdout      # --json: the output is the JSON and nothing else
    if raster.MODE["plate"]:
        note.write("At least one image is a figure on a solid tile: the figure was compared, not the tile's outline.\n")
    note.write("Coarse silhouette overlap only. A low number is not a finding of dissimilarity.\n")
    sys.exit(1 if any(r["close"] for r in results) else 0)


if __name__ == "__main__":
    main()
