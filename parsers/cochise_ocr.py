"""OCR helper for Cochise County's scanned 2026 general canvass (948 pages, 300-dpi
1-bit CCITT images, no text layer). Renders pages, optionally strips the dotted
row underlines, and caches tesseract TSV output per page and variant under
~/.cache/openelections-az/cochise/<variant>/pgNNN.tsv."""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from mohave_ocr import clean  # noqa: E402

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/Cochise GE Canvass.pdf')
CACHE = os.environ.get('COCHISE_OCR_DIR', os.path.expanduser('~/.cache/openelections-az/cochise'))
# name: (dpi, psm, clean the dotted underlines?)
VARIANTS = {'a': (300, 6, False), 'b': (300, 6, True), 'c': (400, 6, False),
            'd': (400, 4, True), 'e': (300, 4, False), 'f': (500, 6, True), 'g': (350, 6, True)}


def job(args):
    var, n = args
    dpi, psm, cl = VARIANTS[var]
    out = os.path.join(CACHE, var, f'pg{n:03d}.tsv')
    if os.path.exists(out):
        return
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, 'p')
        subprocess.run(['pdftoppm', '-r', str(dpi), '-gray', '-f', str(n), '-l', str(n),
                        '-singlefile', PDF, base], check=True)
        a = np.array(Image.open(base + '.pgm').convert('L'))
        img = Image.fromarray(clean(a, dpi=dpi, vertical=False) if cl else a)
        img.save(base + 'c.png')
        tsv = subprocess.run(['tesseract', base + 'c.png', '-', '--psm', str(psm), 'tsv'],
                             capture_output=True, text=True).stdout
    open(out, 'w').write(tsv)


def run(pages, variants=None):
    jobs = [(v, n) for v in (variants or VARIANTS) for n in pages]
    with ProcessPoolExecutor() as ex:
        list(ex.map(job, jobs))


if __name__ == '__main__':
    a, b = int(sys.argv[1]), int(sys.argv[2])
    run(range(a, b + 1), sys.argv[3].split(',') if len(sys.argv) > 3 else None)
