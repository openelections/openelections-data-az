"""Row-band OCR for Navajo County's scanned canvass (259 pages, 300-dpi 1-bit scans). PDF pages 23-193 are the
precinct Summary Results Report (19 precincts x 9 pages, TOTAL column only); pages 2-22 the countywide report.
Reuses cochise_bands with Navajo's file and geometry; cached under ~/.cache/openelections-az/navajo/bands."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402

cb.PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/Navajo CanvassGE2026recordedA.pdf')
cb.CACHE = os.environ.get('NAVAJO_OCR_DIR', os.path.expanduser('~/.cache/openelections-az/navajo'))
cb.CLEAN = False
cb.LABEL_X1 = 900          # named write-in labels run long


def anchors(c, bands):
    """TOTAL column right edge as x = a + b*y, fitted to the 'TOTAL' header bands (numbers sit 47 px right of it)"""
    ys, xs_ = [], []
    for y0, y1 in bands:
        reg = (c[max(y0 - 3, 0):y1 + 3, :] < 160)
        if reg[:, 80:900].sum() > 30 or reg[:, 900:1500].sum() < 40:
            continue
        xs = np.where(reg[:, 900:1500].sum(0) > 0)[0]
        if len(xs) and xs[-1] - xs[0] < 140:
            ys.append((y0 + y1) / 2)
            xs_.append(900 + xs[-1])
    if len(ys) >= 2 and max(ys) - min(ys) > 400:
        b, a = np.polyfit(ys, xs_, 1)
    elif ys:
        b, a = 0.0, float(np.median(xs_))
    else:
        b, a = 0.0, 1005.0
    t = (a + 47, b)
    return {'total': t, 's_total': t}


cb.ANCHOR_FN = anchors
CACHE = cb.CACHE
load = cb.load


def job(n):
    cb.job(n)


def run(pages):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, pages))


if __name__ == '__main__':
    run(range(int(sys.argv[1]), int(sys.argv[2]) + 1))
