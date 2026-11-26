"""Row-band OCR for the countywide Summary Results Report in Navajo County's scanned canvass (PDF pages 2-22):
columns TOTAL, Election Day, Early Voting, Late Early Voting, Provisional. Each row's number region is read as one line of text
(spaces kept) and the row label separately. Cached as JSON under ~/.cache/openelections-az/navajo/county."""
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402
import navajo_bands as gb  # noqa: E402

DIR = os.path.join(gb.CACHE, 'county')


def region_bounds(c, bands):
    """x range of the number columns on this page: from the right ink groups of the numeric rows"""
    lefts, rights = [], []
    for y0, y1 in bands:
        reg = c[max(y0 - 3, 0):y1 + 3, :] < 160
        if reg[:, 900:2300].sum() < 40 or reg[:, 80:890].sum() < 40:
            continue
        xs = np.where(reg[:, 900:2300].sum(0) > 0)[0]
        lefts.append(900 + xs[0])
        rights.append(900 + xs[-1])
    if not lefts:
        return 880, 1700
    return int(np.percentile(lefts, 10)) - 25, int(np.percentile(rights, 95)) + 25


def job(n):
    path = os.path.join(DIR, f'pg{n:03d}.json')
    if os.path.exists(path):
        return
    os.makedirs(DIR, exist_ok=True)
    c = cb.deskew(cb.render(n))
    bands = cb.find_bands(c)
    xl, xr = region_bounds(c, bands)
    h = c.shape[0]
    labs, nums, idx = [], [], []
    for i, (y0, y1) in enumerate(bands):
        ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
        labs.append(Image.fromarray(c[ya:yb, cb.X0:cb.LABEL_X1]))
        arr = c[ya:yb, xl:xr]
        if (arr < 160).sum() >= 25:
            idx.append(i)
    label = cb.ocr_many(labs)
    reads = [['', ''] for _ in bands]
    for k, sc in enumerate((3, 4)):
        crops = []
        for i in idx:
            y0, y1 = bands[i]
            ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
            im = Image.fromarray(c[ya:yb, xl:xr])
            crops.append(im.resize((im.width * sc, im.height * sc), Image.LANCZOS))
        out = cb.ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.% ', '-c', 'preserve_interword_spaces=1'))
        for i, t in zip(idx, out):
            reads[i][k] = t
    # each number column on its own: right edges of the ink groups of the numeric rows, clustered
    edges = []
    for i in idx:
        y0, y1 = bands[i]
        reg = c[max(y0 - 3, 0):min(y1 + 3, h), xl:xr] < 160
        xs = np.where(reg.sum(0) > 0)[0]
        start = prev = xs[0]
        for x in xs[1:]:
            if x - prev > 22:
                edges.append(xl + prev)
                start = x
            prev = x
        edges.append(xl + prev)
    edges.sort()
    clusters = [[edges[0]]]
    for e in edges[1:]:
        if e - clusters[-1][-1] > 45:
            clusters.append([e])
        else:
            clusters[-1].append(e)
    big = max(len(cl) for cl in clusters)
    clusters = [cl for cl in clusters if len(cl) >= max(3, len(idx) // 6, big // 2)]
    cols = [int(np.median(cl)) for cl in clusters]
    cells = [dict() for _ in bands]
    for ci, xc in enumerate(cols):
        for k, (left, right, sc) in enumerate(((125, 12, 3), (110, 6, 4))):
            crops, who = [], []
            for i in idx:
                y0, y1 = bands[i]
                ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
                arr = c[ya:yb, max(xc - left, 0):xc + right]
                if (arr < 160).sum() < 8:
                    continue
                im = Image.fromarray(arr)
                crops.append(im.resize((im.width * sc, im.height * sc), Image.LANCZOS))
                who.append(i)
            out = cb.ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.%'))
            for i, t in zip(who, out):
                cells[i].setdefault(str(ci), ['', ''])[k] = t
    res = {'page': n, 'cols': cols, 'bands': [{'y0': int(y0), 'y1': int(y1), 'label': label[i], 'nums': reads[i], 'cells': cells[i]}
                                for i, (y0, y1) in enumerate(bands)]}
    json.dump(res, open(path, 'w'))


def load(n):
    return json.load(open(os.path.join(DIR, f'pg{n:03d}.json')))['bands']


def cols(n):
    return json.load(open(os.path.join(DIR, f'pg{n:03d}.json')))['cols']


def run(pages):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, pages))


if __name__ == '__main__':
    run(range(int(sys.argv[1]), int(sys.argv[2]) + 1))
