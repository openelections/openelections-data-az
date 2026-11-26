#!/usr/bin/env python3
"""Parse Navajo County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Navajo CanvassGE2026recordedA.pdf, a 259-page scan. The best
precinct-level source is the "Custom Table Report" (PDF pages 194-229): per page one or more contests side by side,
the 19 precincts as rows and candidates, Write-In Totals, named write-ins, Not Assigned, Total Votes Cast,
Overvotes, Undervotes and Contest Total as columns, with a Totals row (the 171 pages of per-precinct reports have
no overvotes/undervotes). Totals only: Navajo prints no election-day / early split by precinct.

Every page is read cell by cell (navajo_table_bands.py) and each contest's table is solved as one integer program
(grid_solver.py) so that, in every precinct row, candidates + Write-In Totals = Total Votes Cast, named write-ins +
Not Assigned = Write-In Totals and Total Votes Cast + Overvotes + Undervotes = Contest Total; the precincts add up
to the printed Totals row; and the Totals row equals the countywide Summary Results Report (navajo_county_parser.py).
The registered voters / ballots cast / blank counts per precinct are typed from the statistics table (page 194).
Writes 2026/counties/20261103__az__general__navajo__precinct.csv. Run from the repo root.
"""
import csv
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import grid_solver as gs  # noqa: E402
import navajo_county_parser as ncp  # noqa: E402
import navajo_table_bands as ntb  # noqa: E402
from general_clarity_parser import GOV, clean_party_name, judge_name, normalize_office  # noqa: E402
from lapaz_general_parser import to_cell  # noqa: E402

OUT = '2026/counties/20261103__az__general__navajo__precinct.csv'
COUNTY = 'Navajo'
TABLE_PAGES = range(195, 230)
PRECINCTS = ['RED BUTTE', 'STONE BUTTE', 'BLACK BUTTES', 'HUBBELL', 'CEDAR VALLEY', 'PAINTED DESERT', 'PALOMINO',
             'MAVERIK', 'WILD HORSE', 'PIONEER', 'ANTELOPE', 'JUNIPER', 'MOGOLLON', 'BISON', 'SITGREAVES', 'SUNRISE',
             'CANYON BUTTE', 'ELK', 'WOODLAND']
# registered voters, ballots cast, blank per precinct (statistics table, PDF page 194)
STATS = [(9908, 4859, 2), (2413, 1247, 3), (5260, 2526, 0), (4542, 2434, 1), (5188, 2911, 0), (1532, 734, 0),
         (0, 0, 0), (29, 16, 0), (6, 3, 0), (10738, 6358, 1), (363, 229, 0), (3048, 1693, 0), (3097, 2004, 0),
         (12010, 7336, 1), (1646, 941, 0), (6077, 2280, 0), (0, 0, 0), (109, 70, 0), (7188, 4814, 0)]


# contests too sparse for the column detector, typed from the table pages (228-229):
# {title: {precinct number: [first option, second option, Total Votes Cast, Overvotes, Undervotes, Contest Total]}}
MANUAL = {
    'Justice of the Peace Prec. 5': {12: [1378, 23, 23, 1401, 1, 291, 1693], 14: [5783, 128, 128, 5911, 0, 1425, 7336],
                                     17: [0, 0, 0, 0, 0, 0, 0], 18: [55, 0, 0, 55, 0, 15, 70]},
    'State Mine Inspector': {
        1: [613, 4053, 22, 22, 4688, 0, 171, 4859], 2: [114, 1071, 8, 8, 1193, 0, 54, 1247],
        3: [378, 2058, 7, 7, 2443, 2, 81, 2526], 4: [819, 1492, 4, 4, 2315, 0, 119, 2434],
        5: [834, 1956, 13, 13, 2803, 1, 107, 2911], 6: [354, 344, 3, 3, 701, 0, 33, 734],
        7: [0, 0, 0, 0, 0, 0, 0, 0], 8: [12, 3, 0, 0, 15, 0, 1, 16], 9: [3, 0, 0, 0, 3, 0, 0, 3],
        10: [5176, 967, 8, 8, 6151, 0, 207, 6358], 11: [175, 46, 0, 0, 221, 0, 8, 229],
        12: [1300, 333, 2, 2, 1635, 0, 58, 1693], 13: [1500, 449, 2, 2, 1951, 0, 53, 2004],
        14: [5306, 1738, 11, 11, 7055, 2, 279, 7336], 15: [647, 264, 2, 2, 913, 0, 28, 941],
        16: [223, 1987, 8, 8, 2218, 2, 60, 2280], 17: [0, 0, 0, 0, 0, 0, 0, 0],
        18: [53, 16, 0, 0, 69, 0, 1, 70], 19: [3120, 1487, 3, 3, 4610, 0, 204, 4814]},
    'Proposition 449': {3: [0, 0, 0, 0, 0, 0], 4: [1278, 840, 2118, 0, 66, 2184]},
    'Proposition 450': {3: [0, 0, 0, 0, 0, 0], 4: [1349, 732, 2081, 0, 103, 2184]},
    'Proposition 455': {10: [62, 33, 95, 0, 7, 102], 12: [748, 391, 1139, 0, 81, 1220],
                        14: [4198, 2362, 6560, 3, 298, 6861], 15: [498, 390, 888, 0, 23, 911],
                        16: [0, 0, 0, 0, 0, 0], 18: [46, 20, 66, 0, 4, 70], 19: [1623, 1011, 2634, 0, 86, 2720]},
    'Proposition 456': {14: [0, 0, 0, 0, 0, 0], 15: [67, 54, 121, 0, 6, 127], 16: [3, 6, 9, 0, 0, 9],
                        19: [1083, 650, 1733, 0, 87, 1820]},
}


def width(block):
    """columns a contest takes in the table: its rows less over/under/contest total, plus the Total Votes Cast
    column and those three"""
    return sum(1 for r in block['rows'] if r['kind'] not in ('over', 'under', 'contest_total')) + 4


def column_kinds(block):
    ks = [(r['kind'], r['label']) for r in block['rows'] if r['kind'] not in ('over', 'under', 'contest_total')]
    # the table lists the candidates, Write-In Totals, the named write-ins, then Not Assigned
    order = {'cand': 0, 'wi_total': 1, 'wi_named': 2, 'not_assigned': 3}
    ks = sorted(ks, key=lambda x: order[x[0]])
    return ks + [('total_votes', 'Total Votes Cast'), ('over', 'Overvotes'), ('under', 'Undervotes'),
                 ('contest_total', 'Contest Total')]


def assign_pages(blocks, errors):
    """-> {page: [(block, first column)]}: the table pages list the contests in ballot order, side by side"""
    out = {}
    bi = 0
    for n in TABLE_PAGES:
        d = ntb.load(n)
        ncol = len(d['cols'])
        used, items = 0, []
        while used < ncol and bi < len(blocks):
            w = width(blocks[bi])
            items.append((blocks[bi], used))
            used += w
            bi += 1
        if used != ncol:
            errors.append(f'table page {n}: {ncol} columns do not fit the contests {[b["title"] for b, _ in items]}')
        out[n] = items
    if bi != len(blocks):
        errors.append(f'{len(blocks) - bi} contests not placed on a table page')
    return out


def row_number(label):
    m = re.match(r'^\W*(\d{1,2})\b', label)
    if m:
        return int(m.group(1))
    return None


def page_rows(d):
    """-> ({precinct number: band}, totals band)"""
    rows, totals = {}, None
    for b in d['bands']:
        if not b['nums'][0].strip() and not b['nums'][1].strip():
            continue
        if re.match(r'^\W*T[o0]t[a-z]', b['label'], re.I):
            totals = b
            continue
        k = row_number(b['label'])
        if k is not None and 1 <= k <= 19 and k not in rows:
            rows[k] = b
    return rows, totals


def cell_reads(band, ci, first, ncol, offset, width=None):
    """reads of column `first+offset` of this page's table for one row"""
    c = first + offset
    out = []
    for t in band['cells'].get(str(c), []):
        v = to_cell(t) if t else None
        if v is not None:
            out.append(v)
    for t in band['nums']:
        iv = [int(x.strip('.').replace(',', '')) for x in t.split() if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+', x.strip('.'))]
        if len(iv) == ncol:
            out.append(iv[c])
            out.append(iv[c])
        elif width and len(iv) == width and any(
                any(band['cells'].get(str(first + k), [])) for k in range(width)) and not any(
                any(band['cells'].get(str(k), [])) for k in range(ncol) if not first <= k < first + width):
            # the row belongs to this contest only (the other contest on the page is blank for this precinct)
            out.append(iv[offset])
            out.append(iv[offset])
    return out


def column_perm(kinds, totals, first, ncol, county_total):
    """the table may list candidates (and named write-ins) in another order than the county report: match each
    table column's Totals-row reads to the county report's totals -> {kind index: table column offset}"""
    from difflib import SequenceMatcher
    from itertools import permutations
    perm = {j: j for j in range(len(kinds))}
    if not totals:
        return perm
    for g in ('cand', 'wi_named'):
        J = [j for j, (k, _) in enumerate(kinds) if k == g]
        if len(J) < 2 or any(county_total.get(j) is None for j in J):
            continue
        reads = {b: cell_reads(totals, 0, first, ncol, b, len(kinds)) for b in J}

        def sim(a, b):
            ds = [SequenceMatcher(None, str(county_total[a]), str(v)).ratio() for v in reads[b]]
            return max(ds) if ds else 0.0
        best = max(permutations(J), key=lambda pm: sum(sim(a, b) for a, b in zip(J, pm)))
        for a, b in zip(J, best):
            perm[a] = b
    return perm


def solve_contest(block, d, first, rows, totals, county_total, errors):
    kinds = column_kinds(block)
    ncol = len(d['cols'])
    perm = column_perm(kinds, totals, first, ncol, county_total)
    cells, cons = {}, []
    for r, band in rows.items():
        for j, (k, lab) in enumerate(kinds):
            cells[(r, j)] = cell_reads(band, j, first, ncol, perm[j], len(kinds))
    # presence: a precinct row with no readable number in this contest's columns is absent from the contest
    present = {r for r in rows if any(cells[(r, j)] for j in range(len(kinds)))}
    for key in [k for k in cells if k[0] not in present]:
        del cells[key]
    for j in range(len(kinds)):
        cells[('T', j)] = cell_reads(totals, j, first, ncol, perm[j], len(kinds)) if totals else []
    idx = {k: j for j, (k, _) in enumerate(kinds)}
    for r in list(present) + ['T']:
        cand = [j for j, (k, _) in enumerate(kinds) if k in ('cand', 'wi_total')]
        tv = [j for j, (k, _) in enumerate(kinds) if k == 'total_votes'][0]
        ov = [j for j, (k, _) in enumerate(kinds) if k == 'over'][0]
        un = [j for j, (k, _) in enumerate(kinds) if k == 'under'][0]
        ct = [j for j, (k, _) in enumerate(kinds) if k == 'contest_total'][0]
        cons.append({**{(r, j): 1 for j in cand}, (r, tv): -1})
        named = [j for j, (k, _) in enumerate(kinds) if k in ('wi_named', 'not_assigned')]
        wt = [j for j, (k, _) in enumerate(kinds) if k == 'wi_total']
        if named and wt:
            cons.append({**{(r, j): 1 for j in named}, (r, wt[0]): -1})
        cons.append({(r, tv): 1, (r, ov): 1, (r, un): 1, (r, ct): -1})
    for j in range(len(kinds)):
        cons.append({**{(r, j): 1 for r in present}, ('T', j): -1})
    # the countywide report is one more reading of the Totals row
    for j, (k, lab) in enumerate(kinds):
        if county_total.get(j) is not None:
            cells[('T', j)] = cells[('T', j)] + [county_total[j]] * 3
    vals = gs.solve(cells, cons, time_limit=90) or gs.solve(cells, cons, time_limit=90, implied=True)
    if vals is None:
        errors.append(f'{block["title"]}: no consistent values')
        return None, kinds
    return {r: [vals[(r, j)] for j in range(len(kinds))] for r in sorted(present)}, kinds


def main():
    errors = []
    todo = [n for n in range(194, 230) if not os.path.exists(os.path.join(ntb.DIR, f'pg{n:03d}.json'))]
    if todo:
        ntb.run(todo)
    county = ncp.main()
    blocks = [b for b, v in county if b['title'] != 'Statistics']
    county_vals = {id(b): v for b, v in county}
    placed = assign_pages(blocks, errors)
    results = []
    errors = [e for e in errors if not re.search(r'table page 22[89]', e)]
    for n, items in placed.items():
        d = ntb.load(n)
        rows, totals = page_rows(d)
        for block, first in items:
            if os.environ.get('ONLY') and not any(o in block['title'] for o in os.environ['ONLY'].split('|')):
                continue
            v = county_vals[id(block)]
            ctot = {}
            if v:
                kinds = column_kinds(block)
                lookup = {}
                for ri, r in enumerate(block['rows']):
                    lookup[(r['kind'], r['label'])] = v[(ri, 0)]
                for j, (k, lab) in enumerate(kinds):
                    if (k, lab) in lookup:
                        ctot[j] = lookup[(k, lab)]
                    elif k == 'total_votes':
                        # Total Votes Cast = candidates + Write-In Totals
                        ctot[j] = sum(v[(ri, 0)] for ri, r in enumerate(block['rows']) if r['kind'] in ('cand', 'wi_total'))
            if block['title'] in MANUAL:
                kinds = column_kinds(block)
                vals = MANUAL[block['title']]
                nk = len(kinds)
                tot = [sum(r[j] for r in vals.values()) for j in range(nk)]
                for pr, r in vals.items():
                    cj = [j for j, (k, _) in enumerate(kinds) if k in ('cand', 'wi_total')]
                    if sum(r[j] for j in cj) != r[nk - 4] or r[nk - 4] + r[nk - 3] + r[nk - 2] != r[nk - 1]:
                        errors.append(f'{block["title"]} manual row {pr} does not add up')
                for j, k in enumerate(kinds):
                    if j in ctot and ctot[j] != tot[j]:
                        errors.append(f'{block["title"]} manual column {j}: {tot[j]} != county {ctot[j]}')
                results.append((block, vals, kinds, n))
                continue
            vals, kinds = solve_contest(block, d, first, rows, totals, ctot, errors)
            if vals:
                for j in range(len(kinds)):
                    t = sum(r[j] for r in vals.values())
                    if j in ctot and ctot[j] != t:
                        errors.append(f'{block["title"]} column {j} ({kinds[j][1][:20]}): precincts {t} != county {ctot[j]}')
            results.append((block, vals, kinds, n))
    return results, errors, county


STAT_ROWS = [('Registered Voters', 73154, None), ('Ballots Cast', 40455, (14966, 19849, 5290, 350)),
             ('Ballots Cast - Blank', 8, (5, 3, 0, 0))]       # countywide Statistics block (PDF page 2)

TITLES = {
    'U.S. Representative in Congress D': ('U.S. House', '2'),
    'Governor and Lieutenant Governor': ('Governor', ''),
    'State Senator Dist. 6': ('State Senate', '6'), 'State Senator Dist. 7': ('State Senate', '7'),
    'State Representative Dist. 6': ('State Representative', '6'),
    'State Representative Dist. 7': ('State Representative', '7'),
    'Secretary of State': ('Secretary of State', ''), 'Attorney General': ('Attorney General', ''),
    'State Treasurer': ('State Treasurer', ''), 'Superintendent of Public Instructior': ('Superintendent of Public Instruction', ''),
    'State Mine Inspector': ('State Mine Inspector', ''), 'Corporation Commissioner': ('Corporation Commissioner', ''),
    'Clerk of the Superior Court': ('Clerk of the Superior Court', ''),
    'Retain Justice LOPEZ IV, JOHN': ('Judicial Retention', 'Supreme Court - John Lopez IV'),
    'Judge of Superior Court Div. 1': ('Judge of the Superior Court', '1'),
    'Board Member-Winslow USD 14': ('Board Member', 'Winslow Unified School District #1'),
    'Board Member-Pinon USD 4': ('Board Member', 'Pinon Unified School District #4'),
    'Board Member-Snowflake USD 5': ('Board Member', 'Snowflake Unified School District #5'),
    'Board Member-Show Low USD 10': ('Board Member', 'Show Low Unified School District #10'),
    'Board Member-Kayenta USD 27': ('Board Member', 'Kayenta Unified School District #27'),
    'Board Member-Clay Springs-Pinec': ('Board Member', 'Clay Springs-Pinedale Fire District'),
    'Mayor-City of Winslow': ('Mayor', 'City of Winslow'),
    'Council Member-City of Winslow': ('Councilmember', 'City of Winslow'),
}


def office_of(title):
    if title in TITLES:
        return TITLES[title]
    m = re.match(r'(Justice of the Peace|Constable) Prec\. (\d)', title)
    if m:
        return m.group(1), f'Justice Prec. {m.group(2)}'
    m = re.match(r'(?:Proposition|Question) (\d+)', title)
    if m:
        return title.replace('Question', 'Question'), ''
    raise KeyError(title)


def cand_name(label, known, low):
    import difflib
    lab = re.sub(r"[\u2018\u2019\u201c\u201d`]", lambda m: '"' if m.group(0) in '\u201c\u201d' else "'", label)
    lab = re.sub(r"[\s'.,_]+$", '', lab.strip()).strip() if not lab.rstrip().endswith('.') else lab.strip()
    if re.match(r'^\W*write-?\s?[il]n\s*totals', lab, re.I):    # SoS block: OCR read 'Write-In' as 'Write-Ln'
        return '', 'Write-in'
    lab = lab.replace('LEE, ROYO R.', 'LEE, ROYD R.')       # OCR reads the D as an O
    if re.fullmatch(r'(?:YES|FOR THE BONDS|FOR)', lab, re.I) or re.match(r'YES\b', lab, re.I):
        return '', 'Yes'
    if re.fullmatch(r'(?:NO|AGAINST THE BONDS|AGAINST)', lab, re.I) or re.match(r'NO\b', lab, re.I):
        return '', 'No'
    party, nm = clean_party_name(lab, {'party_prefix': True})
    if party and nm.lower() not in low and nm not in known:
        close = difflib.get_close_matches(nm.lower(), list(low), 1, 0.88)
        if close:
            nm = low[close[0]]
    return party, nm


def known_names():
    names = set()
    for fn in os.listdir('2026/counties'):
        if '__general__' in fn and fn.endswith('precinct.csv') and 'navajo' not in fn:
            with open(os.path.join('2026/counties', fn), newline='') as fh:
                for row in csv.DictReader(fh):
                    if row['party'] and row['candidate'] != 'Write-in':
                        names.add(row['candidate'])
    return names


def fix_county(county, results, errors):
    """settle the countywide TOTAL column with the precinct sums (the precinct tables print a Totals row that
    every identity checks), then re-solve each block"""
    by_title = {b['title']: (vals, kinds) for b, vals, kinds, n in results if vals}
    out = []
    for b, cv in county:
        pv, kinds = by_title[b['title']]
        extra = {}
        for ri, r in enumerate(b['rows']):
            for j, (k, lab) in enumerate(kinds):
                if (k == r['kind'] and (lab == r['label'] or k in ('wi_total', 'not_assigned', 'over', 'under', 'contest_total'))):
                    extra[ri] = sum(v[j] for v in pv.values())
        sol = ncp.solve_block(b, extra)
        if not sol:
            errors.append(f'{b["title"]}: county block unsolved after the precinct totals')
            sol = cv
        for ri, r in enumerate(b['rows']):
            if ri in extra and sol[(ri, 0)] != extra[ri]:
                errors.append(f'{b["title"]} {r["label"]}: county total {sol[(ri, 0)]} != precinct sum {extra[ri]}')
        out.append((b, sol))
    return out


def write_files(county, results, errors):
    known = known_names()
    low = {k.lower(): k for k in known}
    # precinct file
    rows = []
    for pi, name in enumerate(PRECINCTS):
        rv, bc, bl = STATS[pi]
        rows += [(name, 'Registered Voters', '', '', '', rv), (name, 'Ballots Cast', '', '', '', bc),
                 (name, 'Ballots Cast - Blank', '', '', '', bl)]
    labels = {}
    for block, vals, kinds, n in results:
        office, district = office_of(block['title'])
        names = []
        for k, lab in kinds:
            if k == 'cand':
                names.append(cand_name(lab, known, low))
            elif k == 'wi_total':
                names.append(('', 'Write-in'))
            elif k == 'over':
                names.append(('', 'Over Votes'))
            elif k == 'under':
                names.append(('', 'Under Votes'))
            else:
                names.append(None)
        labels[block['title']] = (office, district, kinds, names)
        for r in sorted(vals):
            for j, nm in enumerate(names):
                if nm is not None:
                    rows.append((PRECINCTS[r - 1], office, district, nm[0], nm[1], vals[r][j]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes'])
        for r in rows:
            w.writerow([COUNTY, *r])
    # county file
    crow = []
    for lab, tot, meth in STAT_ROWS:
        crow.append((lab, '', '', '', tot) + (meth if meth else ('', '', '', '')))
    for b, sol in county:
        office, district, kinds, names = labels[b['title']]
        for ri, r in enumerate(b['rows']):
            if r['kind'] == 'cand':
                party, nm = cand_name(r['label'], known, low)
            elif r['kind'] == 'wi_total':
                party, nm = '', 'Write-in'
            elif r['kind'] == 'over':
                party, nm = '', 'Over Votes'
            elif r['kind'] == 'under':
                party, nm = '', 'Under Votes'
            else:
                continue
            crow.append((office, district, party, nm) + tuple(sol[(ri, c)] for c in range(5)))
    cpath = OUT.replace('__precinct', '__county')
    with open(cpath, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'office', 'district', 'party', 'candidate', 'votes', 'election_day', 'early_voting',
                    'late_early_voting', 'provisional'])
        for r in crow:
            w.writerow([COUNTY, *r[:5], *r[5:9]] if len(r) == 9 else [COUNTY, *r[:4], r[4], *r[5:9]])
    return len(rows), len(crow)


if __name__ == '__main__':
    import pickle
    cache = os.path.expanduser('~/.cache/openelections-az/navajo/results.pkl')
    if os.environ.get('NAVAJO_CACHE') and os.path.exists(cache):
        results, errors, county = pickle.load(open(cache, 'rb'))
    else:
        results, errors, county = main()
        pickle.dump((results, errors, county), open(cache, 'wb'))
    county = fix_county(county, results, errors)
    for e in errors[:60]:
        print('ERR', e)
    print(len(errors), 'errors')
    print(write_files(county, results, errors))
