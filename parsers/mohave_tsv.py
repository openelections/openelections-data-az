"""Helpers: read tesseract TSV into lines of tokens (inches coordinates)."""
import csv, os, re
from mohave_ocr import CACHE, VARIANTS, BAND_VARIANTS


def words(var, n):
    dpi = VARIANTS[var][0] if var in VARIANTS else BAND_VARIANTS[var]
    path = os.path.join(CACHE, var, f'pg{n:03d}.tsv')
    rows = list(csv.reader(open(path), delimiter='\t', quoting=csv.QUOTE_NONE))
    h = rows[0]
    out = []
    for r in rows[1:]:
        if len(r) != len(h):
            continue
        d = dict(zip(h, r))
        t = d['text'].strip()
        if not t or d['level'] != '5':
            continue
        l, tp, w, ht = (int(d[k]) for k in ('left', 'top', 'width', 'height'))
        s = 100.0 / dpi
        out.append({'t': t, 'l': l * s, 'r': (l + w) * s, 'y': (tp + ht / 2) * s, 'h': ht * s})
    return out


def lines(ws, tol=1.6):
    """group words into lines by y (units: 1/100 in)."""
    ws = sorted(ws, key=lambda w: w['y'])
    out = []
    for w in ws:
        if out and abs(out[-1]['y'] - w['y']) <= tol:
            out[-1]['w'].append(w)
            out[-1]['y'] = sum(x['y'] for x in out[-1]['w']) / len(out[-1]['w'])
        else:
            out.append({'y': w['y'], 'w': [w]})
    for l in out:
        l['w'].sort(key=lambda w: w['l'])
    return out
