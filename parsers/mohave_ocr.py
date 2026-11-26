"""OCR helper for Mohave's scanned canvass: renders pages, strips the dotted
gridlines, and caches tesseract TSV output per page and variant."""
import os, subprocess, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from PIL import Image

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/Mohave County Canvass to SOS.pdf')
CACHE = os.environ.get('MOHAVE_OCR_DIR', os.path.expanduser('~/.cache/openelections-az/mohave'))
VARIANTS = {'a': (300, 6), 'b': (400, 6), 'c': (250, 4), 'd': (350, 11), 'e': (500, 6), 'f': (300, 6), 'g': (360, 6)}
NO_VERTICAL = {'f'}      # f: gridlines removed horizontally only
RAW = {'g'}              # g: no line removal at all
PAGES = range(2, 65)
EXTRA_PAGES = range(17, 53)      # variants e-g only for the canvass tables


def _groups(idx):
    out = []
    for i in idx:
        if out and i - out[-1][1] <= 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


def clean(a, dpi=300, vertical=True, hthr=0.06, vthr=0.05):
    dark = a < 160
    h, w = dark.shape
    sc = max(1, round(8 * dpi / 300))
    lim = round(7 * dpi / 300)
    d = dark.copy()
    for s in range(1, sc + 1):
        d[:, s:] |= dark[:, :-s]
    a2 = a.copy()
    rf = d.sum(1) / w
    for g0, g1 in _groups(np.where(rf > hthr)[0]):
        if g1 - g0 + 1 <= lim:
            a2[max(g0 - 1, 0):g1 + 2, :] = 255
    if not vertical:
        return a2
    dv = dark.copy()
    for s in range(1, sc + 1):
        dv[s:, :] |= dark[:-s, :]
    cf = dv.sum(0) / h
    for g0, g1 in _groups(np.where(cf > vthr)[0]):
        if g1 - g0 + 1 <= lim:
            a2[:, max(g0 - 1, 0):g1 + 2] = 255
    return a2


def job(args):
    var, n = args
    dpi, psm = VARIANTS[var]
    out = os.path.join(CACHE, var, f'pg{n:03d}.tsv')
    if os.path.exists(out):
        return
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, 'p')
        subprocess.run(['pdftoppm', '-r', str(dpi), '-gray', '-f', str(n), '-l', str(n), '-singlefile', PDF, base], check=True)
        a = np.array(Image.open(base + '.pgm').convert('L'))
        if var in RAW:
            img = Image.fromarray(a)
        else:
            img = Image.fromarray(clean(a, dpi=dpi, vertical=n >= 17 and var not in NO_VERTICAL))
        img.save(base + 'c.png')
        tsv = subprocess.run(['tesseract', base + 'c.png', '-', '--psm', str(psm), 'tsv'], capture_output=True, text=True).stdout
    open(out, 'w').write(tsv)


def run():
    jobs = []
    for v in VARIANTS:
        os.makedirs(os.path.join(CACHE, v), exist_ok=True)
        jobs += [(v, n) for n in (EXTRA_PAGES if v in 'efg' else PAGES)]
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, jobs))


if __name__ == '__main__' and len(sys.argv) == 1:
    run()


# --- row-band rescue: some table lines are dropped by tesseract's page layout analysis in
# several variants, so each text line is also cut out and read on its own (psm 7) -------------
BAND_VARIANTS = {'h': 400, 'i': 300}


def line_ys(n):
    """y centres (1/100 inch) of text lines seen in any page variant, with gaps in the regular
    row pitch filled in."""
    from mohave_tsv import words, lines
    ys = []
    for v in 'abcdefg':
        try:
            for l in lines(words(v, n)):
                ys.append(l['y'])
        except FileNotFoundError:
            pass
    ys.sort()
    rows = []
    for y in ys:
        if rows and abs(rows[-1][-1] - y) <= 6.5:
            rows[-1].append(y)
        else:
            rows.append([y])
    cs = [sum(r) / len(r) for r in rows if len(r) >= 2]
    diffs = sorted(b - a for a, b in zip(cs, cs[1:]) if 12 < b - a < 25)
    if not diffs:
        return cs
    pitch = diffs[len(diffs) // 2]
    out = []
    for a, b in zip(cs, cs[1:]):
        out.append(a)
        gap = b - a
        k = round(gap / pitch)
        if k >= 2 and abs(gap - k * pitch) < 0.2 * pitch * k:
            out += [a + gap * j / k for j in range(1, k)]
    out.append(cs[-1])
    return out


def band_job(args):
    var, n = args
    dpi = BAND_VARIANTS[var]
    out = os.path.join(CACHE, var, f'pg{n:03d}.tsv')
    if os.path.exists(out):
        return
    ys = [100 + 8.7 * j for j in range(0, 75)]      # overlapping bands over the table area
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, 'p')
        subprocess.run(['pdftoppm', '-r', str(dpi), '-gray', '-f', str(n), '-l', str(n), '-singlefile', PDF, base], check=True)
        a = np.array(Image.open(base + '.pgm').convert('L'))
        a = clean(a, dpi=dpi, vertical=True)
        Image.fromarray(a).save(base + 'c.png')
        header, body = None, []
        for k, y in enumerate(ys):
            py = int(y * dpi / 100)
            h = int(9 * dpi / 100)
            top = max(py - h, 0)
            band = a[top:py + h, :]
            Image.fromarray(band).save(f'{base}_b.png')
            tsv = subprocess.run(['tesseract', f'{base}_b.png', '-', '--psm', '7', 'tsv'], capture_output=True, text=True).stdout
            rows = [r.split('\t') for r in tsv.splitlines()]
            header = rows[0]
            ti = header.index('top')
            for r in rows[1:]:
                if len(r) == len(header):
                    r[ti] = str(int(r[ti]) + top)
                    body.append('\t'.join(r))
    open(out, 'w').write('\t'.join(header) + '\n' + '\n'.join(body) + '\n')


def run_bands():
    jobs = []
    for v in BAND_VARIANTS:
        os.makedirs(os.path.join(CACHE, v), exist_ok=True)
        jobs += [(v, n) for n in range(17, 53)]
    with ProcessPoolExecutor() as ex:
        list(ex.map(band_job, jobs))


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'bands':
    run_bands()


# --- per-cell OCR: every table cell cropped on its own and read as a number ------------------
CELL_DPI = 400
ROW_PITCH = 17.45


def cell_job(n):
    import json
    out = os.path.join(CACHE, 'cells', f'pg{n:03d}.json')
    if os.path.exists(out):
        return
    import mohave_general_parser as mg
    data, cols = mg.read_matrix_page(n)
    ys = sorted(y for name, _, y in data if name)
    if not ys:
        json.dump([], open(out, 'w'))
        return
    # snap the labelled rows onto one regular row grid
    y0 = sorted(ys)[len(ys) // 2]
    rows = sorted({round((y - y0) / ROW_PITCH) for y in ys})
    grid = [y0 + k * ROW_PITCH for k in range(rows[0], rows[-1] + 1)]
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, 'p')
        subprocess.run(['pdftoppm', '-r', str(CELL_DPI), '-gray', '-f', str(n), '-l', str(n), '-singlefile', PDF, base], check=True)
        a = clean(np.array(Image.open(base + ".pgm").convert("L")), dpi=CELL_DPI, vertical=False)
        s = CELL_DPI / 100.0
        res = []
        for gy in grid:
            for ci, cx in enumerate(cols):
                texts = []
                for dx0, dx1, dy in ((45, 2, 6), (47, 0, 7)):
                    x0, x1 = int((cx - dx0) * s), int((cx + dx1) * s)
                    y0_, y1_ = int((gy - dy) * s), int((gy + dy) * s)
                    crop = np.pad(a[max(y0_, 0):y1_, max(x0, 0):x1], 30, constant_values=255)
                    Image.fromarray(crop).save(base + '_c.png')
                    texts.append(subprocess.run(['tesseract', base + '_c.png', '-', '--psm', '7', '-c',
                                                 'tessedit_char_whitelist=0123456789,'],
                                                capture_output=True, text=True).stdout.strip())
                res.append({'y': gy, 'col': ci, 'texts': texts})
    json.dump(res, open(out, 'w'))


def run_cells():
    os.makedirs(os.path.join(CACHE, 'cells'), exist_ok=True)
    with ProcessPoolExecutor() as ex:
        list(ex.map(cell_job, range(17, 53)))


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'cells':
    run_cells()
