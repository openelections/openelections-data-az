"""Row/column reads for the "Custom Table Report" in Navajo County's scanned canvass (PDF pages 194-229): one page
per contest (rotated 90 degrees), the 19 precincts as rows and Candidates ... Write-in Totals, named write-ins,
Not Assigned, Total Votes Cast, Overvotes, Undervotes, Contest Total as columns, with a Totals row.

Each page is rotated upright, deskewed, split into row bands; the number columns are found from the right edges of
the ink groups across the rows, and every cell is OCR'd on its own (digits only, two scales) plus each row's
number region as one line. Cached as JSON in ~/.cache/openelections-az/navajo/table/pgNNN.json."""
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402
import navajo_bands as nb  # noqa: E402

DIR = os.path.join(nb.CACHE, 'table')
NUM_X0 = 640          # the number columns start right of the precinct names


def render_up(n):
    return np.ascontiguousarray(np.rot90(cb.render(n)))


def job(n):
    path = os.path.join(DIR, f'pg{n:03d}.json')
    if os.path.exists(path):
        return
    os.makedirs(DIR, exist_ok=True)
    c = cb.deskew(render_up(n))
    h, w = c.shape
    bands = cb.find_bands(c)
    labs, num_idx = [], []
    for i, (y0, y1) in enumerate(bands):
        ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
        labs.append(Image.fromarray(c[ya:yb, 80:NUM_X0]))
        if (c[ya:yb, NUM_X0:w - 200] < 160).sum() >= 25:
            num_idx.append(i)
    label = cb.ocr_many(labs)
    # right edges of the ink groups of the numeric rows -> column positions
    edges = []
    for i in num_idx:
        y0, y1 = bands[i]
        reg = c[max(y0 - 3, 0):min(y1 + 3, h), NUM_X0:w - 200] < 160
        xs = np.where(reg.sum(0) > 0)[0]
        if not len(xs):
            continue
        prev = xs[0]
        for x in xs[1:]:
            if x - prev > 24:
                edges.append(NUM_X0 + prev)
            prev = x
        edges.append(NUM_X0 + prev)
    edges.sort()
    cl = [[edges[0]]]
    for e in edges[1:]:
        if e - cl[-1][-1] > 36:
            cl.append([e])
        else:
            cl[-1].append(e)
    cl = [x for x in cl if len(x) >= max(4, len(num_idx) // 4)]
    cols = [int(np.median(x)) for x in cl]
    cells = [dict() for _ in bands]
    for ci, xc in enumerate(cols):
        pitch = (xc - cols[ci - 1]) if ci else 160
        left = int(min(max(0.85 * pitch, 110), 190))
        for k, (right, sc) in enumerate(((10, 3), (6, 4))):
            crops, who = [], []
            for i in num_idx:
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
    reads = [['', ''] for _ in bands]
    for k, sc in enumerate((3, 4)):
        crops = []
        for i in num_idx:
            y0, y1 = bands[i]
            ya, yb = max(y0 - 3, 0), min(y1 + 3, h)
            im = Image.fromarray(c[ya:yb, NUM_X0:w - 200])
            crops.append(im.resize((im.width * sc, im.height * sc), Image.LANCZOS))
        out = cb.ocr_many(crops, extra=('-c', 'tessedit_char_whitelist=0123456789,.% ', '-c', 'preserve_interword_spaces=1'))
        for i, t in zip(num_idx, out):
            reads[i][k] = t
    res = {'page': n, 'cols': cols, 'bands': [
        {'y0': int(y0), 'y1': int(y1), 'label': label[i], 'nums': reads[i], 'cells': cells[i]}
        for i, (y0, y1) in enumerate(bands)]}
    json.dump(res, open(path, 'w'))


def load(n):
    return json.load(open(os.path.join(DIR, f'pg{n:03d}.json')))


def run(pages):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, pages))


if __name__ == '__main__':
    run(range(int(sys.argv[1]), int(sys.argv[2]) + 1))
