"""Parse the Secretary of State's 2026 General statewide canvass (scan, 19 pp.)
into a county-level results file.

Source: ~/code/openelections-sources-az/2026/general/Statewide 2026-GE-Canvass-Signed.pdf
  pp. 1-17: one row per candidate, 15 county columns + TOTAL (totals only).
  pp. 18-19: certification signatures.
Output: 2026/20261103__az__general__county.csv
        (county,office,district,party,candidate,votes)

The pages are 200 dpi JPEGs stored upside down.  Each is rotated, OCR'd with
tesseract (--psm 6, TSV), numbers are assigned to columns by right edge, and
every row is repaired/validated by the identity  sum(counties) == TOTAL.
Cells that cannot be repaired are listed in MANUAL (read from the page images).

Run from anywhere:  python3 parsers/statewide_canvass_parser.py
Cache: ~/.cache/openelections-az/statewide
"""
import csv
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

SRC = Path.home() / 'code/openelections-sources-az/2026/general/Statewide 2026-GE-Canvass-Signed.pdf'
CACHE = Path.home() / '.cache/openelections-az/statewide'
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / '2026/20261103__az__general__county.csv'

COUNTIES = ['Apache', 'Cochise', 'Coconino', 'Gila', 'Graham', 'Greenlee', 'La Paz',
            'Maricopa', 'Mohave', 'Navajo', 'Pima', 'Pinal', 'Santa Cruz', 'Yavapai', 'Yuma']
NC = 15
SPACING = 109.2
LABEL_MAX_RIGHT = 460

# (page, contest key, row index, column index 0-14 or 15=TOTAL) -> value, typed from page images
MANUAL = {
    (3, 'Superintendent of Public Instruction', '(GRN) Gerard Davis'): {0: 2, 1: 10, 2: 3, 3: 0, 4: 0, 5: 0, 6: 1, 7: 68, 8: 3, 9: 0, 10: 22, 11: 10, 12: 2, 13: 7, 14: 3},
    (16, 'Judicial Retention Jeffrey Sklar', 'Be retained NO'): {10: 114371},
    (7, 'State Senate 21', '(REP) Esteban Flores'): {1: 1557, 10: 15968, 12: 3174},
}


def ocr_pages():
    CACHE.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    if not list(CACHE.glob('im-*.jpg')):
        subprocess.run(['pdfimages', '-j', str(SRC), str(CACHE / 'im')], check=True)
    env = dict(os.environ, OMP_THREAD_LIMIT='1')
    procs = []
    for p in range(1, 18):
        tsv = CACHE / f't{p:02d}.tsv'
        if tsv.exists():
            continue
        png = CACHE / f'r{p:02d}.png'
        if not png.exists():
            Image.open(CACHE / f'im-{p - 1:03d}.jpg').convert('L').rotate(180).save(png)
        procs.append(subprocess.Popen(['tesseract', str(png), str(CACHE / f't{p:02d}'), '--psm', '6', 'tsv'],
                                      env=env, stderr=subprocess.DEVNULL))
    for pr in procs:
        pr.wait()


def read_lines(p):
    """Return list of lines; each is list of (text, left, right, top)."""
    L = defaultdict(list)
    with open(CACHE / f't{p:02d}.tsv', encoding='utf8') as f:
        rd = csv.DictReader(f, delimiter='\t', quoting=csv.QUOTE_NONE)
        for r in rd:
            if r['level'] != '5' or not r['text'].strip():
                continue
            l, t, w = int(r['left']), int(r['top']), int(r['width'])
            L[(r['block_num'], r['par_num'], r['line_num'])].append((r['text'], l, l + w, t))
    lines = []
    for v in L.values():
        v.sort(key=lambda x: x[1])
        lines.append(v)
    lines.sort(key=lambda v: v[0][3])
    return lines


ZERO_LIKE = re.compile(r'^[\(\[]?(ie|io|ia|0)[\)\}\]]?$|^\(e\)$')


def parse_num(t):
    """Return int, 'ZERO' for a garbled zero, or None for a dash/blank."""
    s = t.strip()
    if not re.search(r'\d', s):
        return 'ZERO' if ZERO_LIKE.match(s) else None
    s = s.replace('$', '5').replace('/', ',').replace('S', '5').replace('O', '0')
    s = s.replace("'", '').replace('‘', '').rstrip('.,')
    m = re.fullmatch(r'\(?(\d[\d,]*)\)?', s)
    if m:
        return int(m.group(1).replace(',', ''))
    if ZERO_LIKE.match(t.strip()):
        return 'ZERO'
    return None


HEADER_RES = [
    (re.compile(r'^U\.?S\.? Representative in Congress\s*-\s*District No\.?\s*(\d+)', re.I), lambda m: ('U.S. House', m.group(1))),
    (re.compile(r'^Governor and Lieutenant', re.I), lambda m: ('Governor', '')),
    (re.compile(r'^State Senator\s*-\s*District No\.?\s*(\d+)', re.I), lambda m: ('State Senate', m.group(1))),
    (re.compile(r'^State Representative\s*-\s*District No\.?\s*(\d+)', re.I), lambda m: ('State Representative', m.group(1))),
    (re.compile(r'^Secretary of State$', re.I), lambda m: ('Secretary of State', '')),
    (re.compile(r'^Attorney General$', re.I), lambda m: ('Attorney General', '')),
    (re.compile(r'^State Treasurer$', re.I), lambda m: ('State Treasurer', '')),
    (re.compile(r'^Superintendent of Public Instruction$', re.I), lambda m: ('Superintendent of Public Instruction', '')),
    (re.compile(r'^State Mine Inspector$', re.I), lambda m: ('State Mine Inspector', '')),
    (re.compile(r'^Corporation Commissioner$', re.I), lambda m: ('Corporation Commissioner', '')),
    (re.compile(r'^PROPOSITION\s*(\d+)', re.I), lambda m: ('Proposition ' + m.group(1), '')),
]
SHALL = re.compile(r'^Shall\s+(?:Justice\s+)?(?:Judge\s+)?(.+?)\s*,\s*(Justice|Judge)\s+of\s+the\s+(Supreme Court|Court of Appeals.*?)[,]?\s*be retained', re.I)


def header_of(text):
    text = text.strip()
    for rx, fn in HEADER_RES:
        m = rx.match(text)
        if m:
            return fn(m)
    m = SHALL.match(text)
    if m:
        name = re.sub(r'\s+', ' ', m.group(1)).strip()
        return ('Judicial Retention', 'Supreme Court - ' + name if m.group(2).lower() == 'justice' else name)
    if text.startswith('Shall '):
        return ('Judicial Retention', '??? ' + text)
    return None


def parse_page(p):
    lines = read_lines(p)
    # page 1 has an election statistics block
    totals_edges = []
    parsed = []
    for ln in lines:
        nums = [(t, l, r) for t, l, r, _ in ln if l > 440]
        whole = ' '.join(t for t, *_ in ln)
        if header_of(whole) and not (nums and parse_num(ln[-1][0]) not in (None, 'ZERO') and ln[-1][2] > 2000):
            parsed.append(('text', whole, None))
            continue
        if not nums:
            parsed.append(('text', ' '.join(t for t, *_ in ln), None))
            continue
        label = ' '.join(t for t, l, r, _ in ln if r < LABEL_MAX_RIGHT)
        parsed.append(('row', label, nums))
    # right edge of TOTAL column: median of rightmost token on rows
    rights = sorted(max(r for _, _, r in nums) for k, _, nums in parsed if k == 'row' and nums)
    r15 = rights[len(rights) // 2] if rights else 2145
    return parsed, r15


def cells_of(nums, r15):
    cells = [None] * (NC + 1)
    flag = cells_of.raw = [None] * (NC + 1)
    for t, l, r in nums:
        k = round(15 - (r15 - r) / SPACING)
        if not 0 <= k <= NC:
            continue
        v = parse_num(t)
        if v is None:
            continue
        if cells[k] is not None and cells[k] != 'ZERO':
            continue
        cells[k] = v
        flag[k] = t
    return cells


def split_candidate(label):
    """-> (party, name, is_writein) from a label like '(REP) Andy Biggs (REP) / Sine Kerr (REP)*'."""
    s = label.strip().rstrip('*').strip()
    party = ''
    m = re.match(r'^\((\w{3})\)\s*', s)
    if m:
        party = m.group(1)
        s = s[m.end():]
    wi = bool(re.search(r'\(Write-?\s*In\)', s, re.I))
    s = re.sub(r'\(Write-?\s*In\)', '', s, flags=re.I)
    s = re.split(r'\s+\(\w{3}\)', s)[0]          # drop running-mate ticket
    s = s.replace('*', '').strip()
    s = s.replace('Pefia', 'Peña')
    return party, s, wi


def main():
    ocr_pages()
    contests = []      # dicts: office, district, rows=[dict(party,name,wi,cells,page)]
    stats = {}
    cur = None
    prev_row = None
    problems = []
    for p in range(1, 18):
        parsed, r15 = parse_page(p)
        for kind, label, nums in parsed:
            if kind == 'text':
                txt = label.strip()
                if not txt or re.search(r'Report Date|STATE OF ARIZONA|General Election -|Compiled and|Winner|Apache Cochise', txt):
                    continue
                h = header_of(txt)
                if h:
                    cur = dict(office=h[0], district=h[1], rows=[], page=p)
                    contests.append(cur)
                    prev_row = None
                elif prev_row is not None and cur and not cur['office'].startswith('Proposition'):
                    prev_row['label'] += ' ' + txt           # wrapped candidate name
                continue
            cells = cells_of(nums, r15)
            lab = label.strip()
            if p == 1 and re.match(r'(Total Eligible|Total Ballots|Voter Turnout|Precincts)', lab):
                stats[lab.split()[1] if lab.startswith('Total') else lab.split()[0]] = cells
                continue
            if cur is None:
                continue
            if cells[NC] is None or cells[NC] == 'ZERO':
                continue                                    # footer / header lines
            row = dict(label=lab, cells=cells, raw=list(cells_of.raw), page=p)
            for (mp, mct, mlab), over in MANUAL.items():
                if mp == p and mct == f"{cur['office']} {cur['district']}".strip() and lab.startswith(mlab):
                    for k in range(NC):
                        row['cells'][k] = over.get(k)
                        row['raw'][k] = '1,000' if k in over else None
            cur['rows'].append(row)
            prev_row = row
    return contests, stats


def fix_row(row, key):
    """Resolve ZERO tokens and one missing/garbled cell via sum(counties)==TOTAL."""
    c = row['cells']
    tot = c[NC]
    if tot is None or tot == 'ZERO':
        return None
    vals = [0 if v == 'ZERO' else v for v in c[:NC]]
    present = [v for v in vals if v is not None]
    return vals, tot, sum(present)


def build():
    contests, stats = main()
    out = []
    bad = []
    fixes = []
    clean = re.compile(r'^\d{1,3}(,\d{3})*$')
    for ct in contests:
        office, district = ct['office'], ct['district']
        is_yn = office.startswith('Proposition') or office == 'Judicial Retention'
        # garbled zeros ('ie}', 'io}') count only where the county shows a real number or '0' in the contest
        real = {k for r in ct['rows'] for k in range(NC)
                if r['raw'][k] is not None and r['cells'][k] != 'ZERO' or r['raw'][k] == '0'}
        for r in ct['rows']:
            for k in range(NC):
                if r['cells'][k] == 'ZERO' and r['raw'][k] != '0' and k not in real:
                    r['cells'][k] = None
        # pass A: repair each row using sum(counties) == TOTAL
        for i, r in enumerate(ct['rows']):
            if is_yn:
                party, name, wi = '', ('Yes' if i == 0 else 'No' if i == 1 else '??'), False
            else:
                party, name, wi = split_candidate(r['label'])
            c = r['cells']
            tot = c[NC]
            vals = [(0 if v == 'ZERO' else v) for v in c[:NC]]
            r.update(party=party, name=name, wi=wi, total=tot, vals=vals)
            diff = tot - sum(v for v in vals if v is not None)
            if diff == 0:
                continue
            sus = [k for k in range(NC) if vals[k] is not None and r['raw'][k] is not None and not clean.match(r['raw'][k])]
            drops = [k for k in range(NC) if vals[k] is not None and vals[k] == -diff and r['raw'][k] and len(r['raw'][k]) <= 2]
            if len(sus) == 1 and vals[sus[0]] + diff >= 0:
                vals[sus[0]] += diff
                fixes.append((ct['page'], office, district, r['label'], f'repaired col {sus[0]} {r["raw"][sus[0]]!r}'))
            elif len(drops) == 1:
                vals[drops[0]] = None
                fixes.append((ct['page'], office, district, r['label'], f'dropped junk col {drops[0]}'))
        # pass B: participating counties = any value left after repairs
        part = {k for r in ct['rows'] for k in range(NC) if r['vals'][k] is not None}
        for r in ct['rows']:
            vals, tot = r['vals'], r['total']
            r['part'] = part
            unknown = [k for k in part if vals[k] is None]
            diff = tot - sum(v for v in vals if v is not None)
            if len(unknown) == 1:
                vals[unknown[0]] = diff
                if diff < 0:
                    bad.append((ct, r, 'negative fill'))
                elif diff:
                    fixes.append((ct['page'], office, district, r['label'], f'filled col {unknown[0]} = {diff}'))
            else:
                for k in unknown:
                    vals[k] = 0
                if diff:
                    bad.append((ct, r, f'sum off by {diff}'))
    return contests, stats, bad, fixes


def write(contests, stats):
    rows = []
    for key, office in (('Eligible', 'Registered Voters'), ('Ballots', 'Ballots Cast')):
        cells = stats[key]
        assert sum(cells[:NC]) == cells[NC], (key, sum(cells[:NC]), cells[NC])
        for k, cty in enumerate(COUNTIES):
            rows.append([cty, office, '', '', '', cells[k]])
    for ct in contests:
        for r in ct['rows']:
            for k, cty in enumerate(COUNTIES):
                v = r['vals'][k]
                if v is None:
                    continue
                rows.append([cty, ct['office'], ct['district'], r['party'], r['name'], v])
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['county', 'office', 'district', 'party', 'candidate', 'votes'])
        w.writerows(rows)
    return len(rows)


if __name__ == '__main__':
    contests, stats, bad, fixes = build()
    for f in fixes:
        print('FIX', f)
    for ct, r, why in bad:
        print('BAD', ct['page'], ct['office'], ct['district'], '|', r['label'], '|', why)
    if bad:
        sys.exit(1)
    # every row: counties sum to TOTAL
    for ct in contests:
        for r in ct['rows']:
            assert sum(v for v in r['vals'] if v is not None) == r['total'], (ct['office'], r['label'])
    print(write(contests, stats), 'rows ->', OUT)
