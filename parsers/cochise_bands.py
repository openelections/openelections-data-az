"""Row-band OCR for Cochise County's scanned canvass pages.

A page is rendered at 300 dpi, the dotted row underlines and rules are whitened
(mohave_ocr.clean), and text rows are found from the ink profile. Each row band is read
several ways with tesseract (whole row, label only, and every number column on its own with a
digit whitelist), and the reads are cached as JSON under
~/.cache/openelections-az/cochise/bands/pgNNN.json. cochise_summary_parser.py (and later the
precinct parser) vote over these reads and repair cells from the report's identities."""
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from cochise_ocr import CACHE, PDF  # noqa: E402
from mohave_ocr import clean  # noqa: E402

DPI = 300
# right edges (pixels at 300 dpi) of the number columns
COLS = {'total': 830, 'pct': 996, 'ed': 1160, 'ev': 1330, 'prov': 1500,       # contest rows
        's_total': 829, 's_ed': 994, 's_ev': 1162, 's_prov': 1328}           # statistics rows
X0, X1 = 80, 1560
ANCHOR_FN = None         # optional per-page column finder (Gila's scans shift sideways from page to page)
CLEAN = True             # whiten dotted rules (Cochise); the Gila scan has faint grey rules and needs none
BAND_INK = 12            # minimum dark pixels in a row of the page for it to belong to a text band
LABEL_X1 = 690


def render(n):
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, 'p')
        subprocess.run(['pdftoppm', '-r', str(DPI), '-gray', '-f', str(n), '-l', str(n),
                        '-singlefile', PDF, base], check=True)
        return np.array(Image.open(base + '.pgm').convert('L'))


def deskew(a):
    """rotate the page by the small angle that makes the text rows and underlines most horizontal"""
    im = Image.fromarray(a)
    sub = im.crop((X0, 300, X1, a.shape[0] - 400)).point(lambda v: 0 if v < 160 else 255)
    best = (-1, 0.0)
    for ang in np.arange(-0.8, 0.801, 0.05):
        ink = (np.array(sub.rotate(float(ang), resample=Image.BILINEAR, fillcolor=255)) < 160).sum(1).astype(float)
        best = max(best, (float(np.var(ink)), float(ang)))
    return np.array(im.rotate(best[1], resample=Image.BICUBIC, fillcolor=255))


def strip_rules(c, dens=0.33, maxthick=24):
    """whiten the dense (dotted or solid) underlines the standard cleaner leaves behind"""
    c = c.copy()
    ink = (c < 160)[:, X0:X1].sum(1) / (X1 - X0)
    ys = np.where(ink > dens)[0]
    start = None
    groups = []
    for y in ys:
        if start is not None and y - prev <= 1:
            prev = y
            continue
        if start is not None:
            groups.append((start, prev))
        start = prev = y
    if start is not None:
        groups.append((start, prev))
    for g0, g1 in groups:
        if g1 - g0 + 1 <= maxthick:
            c[max(g0 - 2, 0):g1 + 3, :] = 255
    return c


def find_bands(c):
    dark = c < 160
    ink = dark[:, X0:X1].sum(1)
    bands, st = [], None
    for y, v in enumerate(ink):
        if v >= BAND_INK and st is None:
            st = y
        if v < BAND_INK and st is not None:
            if bands and st - bands[-1][1] < 6:
                bands[-1][1] = y
            else:
                bands.append([st, y])
            st = None
    return [b for b in bands if b[1] - b[0] >= 12 and b[0] > 230]


def tess(img, psm, extra=()):
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'c.png')
        img.save(p)
        r = subprocess.run(['tesseract', p, '-', '--psm', str(psm), *extra],
                           capture_output=True, text=True)
    return r.stdout.strip()


def pad(img, m=14):
    out = Image.new('L', (img.width + 2 * m, img.height + 2 * m), 255)
    out.paste(img, (m, m))
    return out


def read_band(c, y0, y1):
    h = c.shape[0]
    ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
    row = Image.fromarray(c[ya:yb, X0:X1])
    out = {'y0': int(y0), 'y1': int(y1), 'label': [], 'row': [], 'cells': {n: ['', ''] for n in COLS}}
    lab = Image.fromarray(c[ya:yb, X0:LABEL_X1])
    out['label'].append(tess(pad(lab), 7))
    numeric = (c[ya:yb, LABEL_X1 + 10:X1] < 160).sum() >= 25
    if not numeric:
        out['row'].append(out['label'][0])
        return out
    out['label'].append(tess(pad(lab.resize((lab.width * 2, lab.height * 2), Image.LANCZOS)), 7))
    out['row'].append(tess(pad(row), 7, ('-c', 'preserve_interword_spaces=1')))
    stat = out['label'][0].startswith(('Regis', 'Ballots', 'Ballot'))
    for name, x1 in COLS.items():
        if name in ('pct', 'total') and False:
            continue
        if stat != name.startswith('s_') and name != 'pct':
            continue
        if name == 'pct':
            continue
        reads = []
        for left, right, sc in ((130, 10, 3), (115, 4, 4)):
            cell = Image.fromarray(c[ya:yb, max(x1 - left, 0):x1 + right])
            cell = cell.resize((cell.width * sc, cell.height * sc), Image.LANCZOS)
            reads.append(tess(pad(cell), 7, ('-c', 'tessedit_char_whitelist=0123456789,.%')))
        out['cells'][name] = reads
    return out


def montage_ocr(crops, psm=6, extra=()):
    """OCR many one-line crops with a single tesseract call: the crops are stacked with white gaps
    and the recognised lines are matched back by order. Returns a list of strings, or None if the
    line count does not match (the caller then falls back to one call per crop)."""
    idx = [i for i, im in enumerate(crops) if im is not None]
    if not idx:
        return [''] * len(crops)
    W = max(crops[i].width for i in idx) + 40
    gap = 50
    H = sum(crops[i].height + gap for i in idx) + gap
    sheet = Image.new('L', (W, H), 255)
    y = gap
    for i in idx:
        sheet.paste(crops[i], (20, y))
        y += crops[i].height + gap
    lines = [l for l in tess(sheet, psm, extra).splitlines() if l.strip()]
    if len(lines) != len(idx):
        return None
    out = [''] * len(crops)
    for i, l in zip(idx, lines):
        out[i] = l.strip()
    return out


def ocr_many(crops, psm=6, extra=()):
    r = montage_ocr(crops, psm, extra)
    if r is None:                       # fall back: one call per crop
        r = [tess(pad(im), 7, extra) if im is not None else '' for im in crops]
    return r


def read_page(c, bands, cols=None):
    cols = cols or COLS
    h = c.shape[0]
    rows, labs, nums = [], [], []
    for y0, y1 in bands:
        ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
        rows.append(Image.fromarray(c[ya:yb, X0:X1]))
        labs.append(Image.fromarray(c[ya:yb, X0:LABEL_X1]))
        nums.append((ya, yb, (c[ya:yb, LABEL_X1 + 10:X1] < 160).sum() >= 25))
    label = ocr_many(labs)
    numeric = [i for i, t in enumerate(nums) if t[2]]
    rowtxt = [''] * len(bands)
    rt = ocr_many([rows[i] for i in numeric], extra=('-c', 'preserve_interword_spaces=1'))
    for i, t in zip(numeric, rt):
        rowtxt[i] = t
    stat = {i for i in numeric if label[i].startswith(('Regis', 'Ballot'))}
    cells = [{n: ['', ''] for n in cols} for _ in bands]
    for name, x1 in cols.items():
        if name == 'pct':
            continue
        who = [i for i in numeric if (i in stat) == name.startswith('s_')]
        if not who:
            continue
        for k, (left, right, sc) in enumerate(((130, 10, 3), (115, 4, 4))):
            crops = []
            for i in who:
                ya, yb, _ = nums[i]
                xi = int(x1[0] + x1[1] * (ya + yb) / 2) if isinstance(x1, tuple) else x1
                arr = c[ya:yb, max(xi - left, 0):xi + right]
                if (arr < 160).sum() < 8:
                    crops.append(None)
                    continue
                cell = Image.fromarray(arr)
                crops.append(cell.resize((cell.width * sc, cell.height * sc), Image.LANCZOS))
            reads = ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.%'))
            for i, t in zip(who, reads):
                cells[i][name][k] = t
    if 'pct' in cols:       # total and vote % read together (Gila): the pair is easier to read than either column alone
        for sc, k in ((3, 0), (4, 1)):
            crops, who = [], []
            for i in numeric:
                ya, yb, _ = nums[i]
                ym = (ya + yb) / 2
                xt = int(cols['total'][0] + cols['total'][1] * ym) if isinstance(cols['total'], tuple) else cols['total']
                xp = int(cols['pct'][0] + cols['pct'][1] * ym) if isinstance(cols['pct'], tuple) else cols['pct']
                arr = c[ya:yb, max(xt - 175, 0):xp + 30]
                if (arr < 160).sum() < 8:
                    continue
                im = Image.fromarray(arr)
                crops.append(im.resize((im.width * sc, im.height * sc), Image.LANCZOS))
                who.append(i)
            reads = ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.% ', '-c', 'preserve_interword_spaces=1'))
            for i, t in zip(who, reads):
                cells[i].setdefault('numreg', ['', ''])[k] = t
    out = []
    for i, (y0, y1) in enumerate(bands):
        out.append({'y0': int(y0), 'y1': int(y1), 'label': [label[i]], 'row': [rowtxt[i] or label[i]],
                    'cells': cells[i]})
    return out


def job(n):
    path = os.path.join(CACHE, 'bands', f'pg{n:03d}.json')
    if os.path.exists(path):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    c = deskew(render(n))
    if CLEAN:
        c = strip_rules(clean(c, dpi=DPI, vertical=False))
    bands = find_bands(c)
    res = {'page': n, 'bands': read_page(c, bands, ANCHOR_FN(c, bands) if ANCHOR_FN else None)}
    json.dump(res, open(path, 'w'))


def augment(n):
    """add reads taken from the un-cleaned (but deskewed) image: the cleaner can eat the tops of
    digits that sit right under a dotted rule. Reads are appended to each band's cell lists."""
    path = os.path.join(CACHE, 'bands', f'pg{n:03d}.json')
    res = json.load(open(path))
    if res.get('raw'):
        return
    raw = deskew(render(n))
    bands = res['bands']
    h = raw.shape[0]
    rows, nums, who_stat = [], [], set()
    for i, b in enumerate(bands):
        ya, yb = max(b['y0'] - 3, 0), min(b['y1'] + 3, h)
        numeric = (raw[ya:yb, LABEL_X1 + 10:X1] < 160).sum() >= 25 and b['row'][0] != b['label'][0]
        nums.append((ya, yb, numeric))
        if numeric and b['label'][0].startswith(('Regis', 'Ballot')):
            who_stat.add(i)
    numeric = [i for i, t in enumerate(nums) if t[2]]
    for name, x1 in COLS.items():
        if name == 'pct':
            continue
        who = [i for i in numeric if (i in who_stat) == name.startswith('s_')]
        if not who:
            continue
        crops = []
        for i in who:
            ya, yb, _ = nums[i]
            cell = Image.fromarray(raw[ya:yb, max(x1 - 130, 0):x1 + 10])
            cell = cell.resize((cell.width * 3, cell.height * 3), Image.LANCZOS)
            crops.append(cell)
        reads = ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.%'))
        for i, t in zip(who, reads):
            bands[i]['cells'][name].append(t)
    rowcrops = [Image.fromarray(raw[nums[i][0]:nums[i][1], X0:X1]) for i in numeric]
    for i, t in zip(numeric, ocr_many(rowcrops, extra=('-c', 'preserve_interword_spaces=1'))):
        bands[i]['row'].append(t)
    res['raw'] = True
    json.dump(res, open(path, 'w'))


def run_augment(pages):
    with ProcessPoolExecutor() as ex:
        list(ex.map(augment, pages))


def run(pages):
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, pages))


def load(n):
    return json.load(open(os.path.join(CACHE, 'bands', f'pg{n:03d}.json')))['bands']


if __name__ == '__main__':
    if sys.argv[1] == 'augment':
        run_augment([int(x) for x in sys.argv[2].split(',')] if ',' in sys.argv[2] else range(int(sys.argv[2]), int(sys.argv[3]) + 1))
    else:
        run(range(int(sys.argv[1]), int(sys.argv[2]) + 1))
