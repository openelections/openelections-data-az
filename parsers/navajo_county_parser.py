#!/usr/bin/env python3
"""Parse the countywide Summary Results Report of Navajo County's 2026 general canvass (scan, PDF pages 2-22).

Columns TOTAL, Election Day, Early Voting, Late Early Voting, Provisional; rows are the candidates, Write-In Totals,
the named write-ins, Not Assigned, Overvotes, Undervotes and Contest Totals. Each cell is chosen from the OCR reads
(gila-style per-column crops plus the whole number region) so that every row adds up across the four methods,
candidates + Write-In Totals + Overvotes + Undervotes = Contest Totals, and named write-ins + Not Assigned =
Write-In Totals (grid_solver.py). The contest structure found here drives navajo_precinct_parser.py.
"""
import json
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import grid_solver as gs  # noqa: E402
import navajo_bands as nb  # noqa: E402
import navajo_county_bands as ncb  # noqa: E402
from lapaz_general_parser import to_cell  # noqa: E402

PAGES = range(2, 23)
INT = re.compile(r'^\d{1,3}(?:,\d{3})*$|^\d+$')
VF = re.compile(r'^\W{0,3}\w{0,2}\W?o[tiI1l]e\s*F\w{1,3}\s*\w{0,2}\W{0,3}$')


def nums(text):
    out = []
    for t in text.split():
        t = t.strip('.')
        if INT.match(t):
            out.append(int(t.replace(',', '')))
    return out


def kind_of(label):
    l = label.lower().lstrip('_ ')
    if re.match(r'^\W*write-?\s?[il]n\s*totals', l):
        return 'wi_total'
    if re.match(r'^\W*write-?\s?[il]n\s*:', l):
        return 'wi_named'
    if re.match(r'^\W*not\s*ass', l):
        return 'not_assigned'
    if re.match(r'^\W*over', l):
        return 'over'
    if re.match(r'^\W*under', l):
        return 'under'
    if re.match(r'^\W*contest', l):
        return 'contest_total'
    return 'cand'


def read_blocks():
    blocks, cur = [], None
    for n in PAGES:
        evs = ncb.load(n)
        ncol = len(ncb.cols(n))
        for i, e in enumerate(evs):
            lab = e['label'].strip()
            nxt = evs[i + 1]['label'] if i + 1 < len(evs) else ''
            if VF.match(lab) or e['y0'] < 380 or re.search(r'/2026|Page \d|^\W*TOTAL|Election\s*Day|Early', lab):
                continue
            if VF.match(nxt):
                cur = {'title': re.sub(r'\s+', ' ', lab), 'rows': [], 'page': n}
                blocks.append(cur)
                continue
            if cur is None:
                continue
            reads = [[], [], [], [], []]
            for t in e['nums']:
                iv = nums(t)
                if len(iv) == 5:
                    for j in range(5):
                        reads[j].append(iv[j])
            if ncol == 5:
                for j in range(5):
                    for t in e.get('cells', {}).get(str(j), []):
                        v = to_cell(t) if t else None
                        if v is not None:
                            reads[j].append(v)
            if not any(reads) and not re.search(r'[A-Za-z]+,\s*[A-Za-z]|^\W*(REP|DEM|GRN|LBT|NOL|IND|YES|NO|FOR|AGAINST)\b|Write|Not|Over|Under|Contest', lab):
                continue
            if kind_of(lab) == 'cand' and sum(1 for x in reads if x) < 3:
                continue            # stray mark, not a candidate row
            cur['rows'].append({'label': lab, 'kind': kind_of(lab), 'reads': reads})
    return [b for b in blocks if len(b['rows']) >= 3]


def solve_block(b, extra=None):
    """extra: {row index: TOTAL-column value known from elsewhere (the precinct table)}"""
    cells, cons = {}, []
    rows = b['rows']
    for ri, r in enumerate(rows):
        for c in range(5):
            cells[(ri, c)] = r['reads'][c]
        if extra and ri in extra:
            cells[(ri, 0)] = [extra[ri]]
        cons.append({(ri, 0): 1, (ri, 1): -1, (ri, 2): -1, (ri, 3): -1, (ri, 4): -1})      # total = sum of methods
    for c in range(5):
        top = [ri for ri, r in enumerate(rows) if r['kind'] in ('cand', 'wi_total', 'over', 'under')]
        ct = [ri for ri, r in enumerate(rows) if r['kind'] == 'contest_total']
        if ct:
            con = {(ri, c): 1 for ri in top}
            con[(ct[0], c)] = -1
            cons.append(con)
        named = [ri for ri, r in enumerate(rows) if r['kind'] in ('wi_named', 'not_assigned')]
        wt = [ri for ri, r in enumerate(rows) if r['kind'] == 'wi_total']
        if named and wt:
            con = {(ri, c): 1 for ri in named}
            con[(wt[0], c)] = -1
            cons.append(con)
    fixed = {(ri, 0): v for ri, v in (extra or {}).items()}
    return gs.solve(cells, cons, fixed=fixed) or gs.solve(cells, cons, implied=True, fixed=fixed)


def main():
    todo = [n for n in PAGES if not os.path.exists(os.path.join(ncb.DIR, f'pg{n:03d}.json'))]
    if todo:
        ncb.run(todo)
    blocks = read_blocks()
    print(f'{len(blocks)} blocks', file=sys.stderr)
    out = []
    for b in blocks:
        vals = solve_block(b)
        out.append((b, vals))
    return out


if __name__ == '__main__':
    res = main()
    for b, vals in res:
        print(b['page'], b['title'][:45], len(b['rows']), 'solved' if vals else 'FAILED')
