"""Row-band OCR for Gila County's scanned canvass (375 pages, 300-dpi colour JPEG scans; the
Precinct Summary Report is PDF pages 21-332, totals only). Reuses cochise_bands with Gila's file
and column geometry; reads are cached under ~/.cache/openelections-az/gila/bands."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402

cb.PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/2026 Gila GE Canvass Scan SOS.pdf')
cb.CACHE = os.environ.get('GILA_OCR_DIR', os.path.expanduser('~/.cache/openelections-az/gila'))
# right edges (300-dpi pixels) of the number columns: contest rows, vote %, statistics rows
cb.BAND_INK = 12
cb.CLEAN = False
cb.COLS = {'total': 812, 'pct': 970, 's_total': 780}


def anchors(c, bands):
    """column right edges, as x = a + b*y (the scans are slightly rotated even after deskewing), fitted to the
    'TOTAL VOTE %' header bands: the header's right edge is the VOTE % column, TOTAL sits 158 px to its left"""
    import numpy as np
    ys, xs_ = [], []
    for y0, y1 in bands:
        reg = (c[max(y0 - 3, 0):y1 + 3, :] < 160)
        if reg[:, 80:690].sum() > 40 or reg[:, 700:1300].sum() < 40:
            continue
        xs = np.where(reg[:, 700:1300].sum(0) > 0)[0]
        if len(xs) and xs[-1] - xs[0] < 320:
            ys.append((y0 + y1) / 2)
            xs_.append(700 + xs[-1])
    if len(ys) >= 2 and max(ys) - min(ys) > 400:
        b, a = np.polyfit(ys, xs_, 1)
    elif ys:
        b, a = 0.0, float(np.median(xs_))
    else:
        b, a = 0.0, 990.0
    pct = (a - 6, b)
    return {'total': (a - 6 - 158, b), 'pct': pct, 's_total': (a - 6 - 158, b)}


cb.ANCHOR_FN = anchors
CACHE = cb.CACHE
load = cb.load
augment = cb.augment


def job(n):
    cb.job(n)


def aug(n):
    cb.augment(n)


def run(pages):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, pages))


def run_augment(pages):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as ex:
        list(ex.map(aug, pages))


if __name__ == '__main__':
    if sys.argv[1] == 'augment':
        run_augment(range(int(sys.argv[2]), int(sys.argv[3]) + 1))
    else:
        run(range(int(sys.argv[1]), int(sys.argv[2]) + 1))
