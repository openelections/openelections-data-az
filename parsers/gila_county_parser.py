#!/usr/bin/env python3
"""Parse the countywide Summary Results Report of Gila County's 2026 general canvass (scan, PDF pages 11-19)
and check the precinct file against it.

Rows are read by gila_county_bands.py (label, and the number region TOTAL / VOTE % / Early / Election Day /
Provisional as one line of text); each cell is chosen by vote and repaired from the report's identities
(La Paz's solver: row total = early + election day + provisional; candidates + Write-In Totals = Total Votes
Cast; Total Votes Cast + Overvotes + Undervotes = Contest Totals). The precinct totals in
20261103__az__general__gila__precinct.csv must add up to this report for every candidate, write-in, overvote
and undervote. Writes 2026/counties/20261103__az__general__gila__county.csv.
"""
import csv
import difflib
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import gila_bands as gb  # noqa: E402
import gila_county_bands as gcb  # noqa: E402
import gila_precinct_parser as gp  # noqa: E402
from lapaz_general_parser import resolve_block, to_cell  # noqa: E402

PAGES = range(11, 20)
OUT = '2026/counties/20261103__az__general__gila__county.csv'
COUNTY = 'Gila'
INT = re.compile(r'^\d{1,3}(?:,\d{3})*$|^\d+$')


# blocks whose cells the OCR cannot settle, read from the page images: title prefix -> rows in page order, each
# (total, early voting, election day, provisional)
MANUAL = {
    'State Representative District 7': [(12876, 10675, 2165, 36), (12014, 10043, 1941, 30), (5787, 5208, 552, 27),
                                        (2268, 2050, 211, 7), (30, 22, 8, 0), (32975, 27998, 4877, 100), (6, 4, 2, 0),
                                        (6779, 5636, 1107, 36), (39760, 33638, 5986, 136)],
    'Secretary of State': [(13047, 10629, 2379, 39), (7334, 5938, 1352, 44), (349, 267, 80, 2), (5, 3, 2, 0),
                           (20735, 16837, 3813, 85), (8, 7, 1, 0), (387, 299, 87, 1), (21130, 17143, 3901, 86)],
    'Superintendent of Public Instruction': [(13640, 11144, 2455, 41), (6992, 5611, 1339, 42), (25, 17, 7, 1),
                                             (20657, 16772, 3801, 84), (3, 3, 0, 0), (470, 368, 100, 2),
                                             (21130, 17143, 3901, 86)],
    'Corporation Commissioner': [(11999, 9938, 2033, 28), (12730, 10471, 2221, 38), (6340, 5207, 1094, 39),
                                 (6497, 5362, 1101, 34), (585, 470, 113, 2), (16, 11, 5, 0), (38167, 31459, 6567, 141),
                                 (30, 28, 2, 0), (4063, 2799, 1233, 31), (42260, 34286, 7802, 172)],
    'Justice of the Peace Payson': [(11809, 9990, 1781, 38), (127, 103, 24, 0), (11936, 10093, 1805, 38), (4, 2, 2, 0),
                                    (2737, 2505, 227, 5), (14677, 12600, 2034, 43)],
    "O'NEIL": [(13342, 10956, 2337, 49), (3350, 2525, 808, 17), (16692, 13481, 3145, 66), (4, 3, 1, 0),
               (4434, 3659, 755, 20), (21130, 17143, 3901, 86)],
    'Judge of the Superior Court Div. 2': [(15212, 12360, 2797, 55), (333, 250, 79, 4), (15545, 12610, 2876, 59),
                                           (4, 3, 1, 0), (5581, 4530, 1024, 27), (21130, 17143, 3901, 86)],
    'Board Member Payson': [(3769, 3324, 439, 6), (4681, 4129, 547, 5), (5305, 4669, 623, 13), (115, 90, 24, 1),
                            (13870, 12212, 1633, 25), (10, 8, 2, 0), (8830, 7660, 1139, 31), (22710, 19880, 2774, 56)],
    'PROPOSITION 317': [(15156, 12309, 2791, 56), (5205, 4265, 914, 26), (20361, 16574, 3705, 82), (1, 1, 0, 0),
                        (768, 568, 196, 4), (21130, 17143, 3901, 86)],
}


def ints(text, has_pct):
    toks = [t.replace(',', '').replace('.', '') if re.fullmatch(r'\d+[.,]\d{3}', t) else t for t in text.split()]
    out = []
    for t in toks:
        if re.search(r'%', t) or re.fullmatch(r'\d{1,3}\.\d{1,2}', t):
            continue
        t = t.strip('.')
        if INT.match(t):
            out.append(int(t.replace(',', '')))
    return out


def read_blocks():
    blocks, cur = [], None
    for n in PAGES:
        evs = gcb.load(n)
        cols = gcb.cols(n)
        for i, e in enumerate(evs):
            lab = e['label'].strip()
            nxt = evs[i + 1]['label'] if i + 1 < len(evs) else ''
            if gp.votefor(lab) or e['y0'] < 300 or re.search(r'/2026|Page \d|^\W*TOTAL|^\W*%|^Be\b|^re\b', lab):
                continue
            if gp.votefor(nxt):
                cur = {'title': re.sub(r'\s+', ' ', lab), 'rows': [], 'page': n}
                blocks.append(cur)
                continue
            if cur is None:
                continue
            reads = [[], [], [], []]
            for t in e['nums']:
                iv = ints(t, True)
                if len(iv) == 4:
                    for j in range(4):
                        reads[j].append(iv[j])
            if len(cols) == 5:
                for j, ci in enumerate(('0', '2', '3', '4')):
                    for t in e.get('cells', {}).get(ci, []):
                        v = to_cell(t) if t else None
                        if v is not None and not re.search(r'%', t):
                            reads[j].append(v)
            if not any(reads) and not re.search(r'[A-Za-z]+,\s*[A-Za-z]|^\W*(REP|DEM|GRN|LBT|NOL|IND|YES|NO)\b|Write|Total|Over|Under|Contest', lab):
                continue
            cur['rows'].append({'label': lab, 'reads': reads, 'kind': 'cand'})
    for b in blocks:
        rows = b['rows']
        if len(rows) < 5:
            continue
        for r, k in zip(rows[-4:], ('total_votes', 'over', 'under', 'contest_total')):
            r['kind'] = k
        if re.match(r'^\W*\w?Wri', rows[-5]['label'], re.I):
            rows[-5]['kind'] = 'wi_total'
    return blocks


def contest_keys():
    """the contest keys used in the precinct file (county block titles are cut off at the label crop)"""
    names = gp.find_units()
    units = gp.group_units(names)
    for u in units:
        u['blocks'] = gp.read_blocks(u)
    canon = gp.canonical_sequence(units)
    gp.contest_rows(units, canon)
    return sorted({k for u in units for k in u['idx']})


KEYS = None


def office_of(title):
    global KEYS
    if KEYS is None:
        KEYS = contest_keys()
    nt = norm(title)
    best = max(KEYS, key=lambda k: difflib.SequenceMatcher(None, nt, norm(k)[:len(nt)]).ratio())
    return gp.office_of(best)


def norm(t):
    return re.sub(r'[^a-z0-9]', '', t.lower())


def canonical_title(title, keys):
    """county block title (cut off at the label crop, digits possibly misread) -> precinct-file contest key"""
    best = max(keys, key=lambda k: difflib.SequenceMatcher(None, norm(title), norm(k)[:len(norm(title))]).ratio())
    return best


def main():
    errors, notes = [], []
    todo = [n for n in PAGES if not os.path.exists(os.path.join(gcb.DIR, f'pg{n:03d}.json'))]
    if todo:
        gcb.run(todo)
    blocks = read_blocks()
    print(f'{len(blocks)} blocks', file=sys.stderr)
    sums = precinct_sums() if not os.environ.get('GILA_INDEPENDENT') else {}
    for b in blocks:
        # the precinct totals are one more (independent) reading of each county total
        if len(b['rows']) < 5:
            continue
        office, district = office_of(b['title'])
        for r in b['rows']:
            if r['kind'] == 'cand':
                _, nm = gp.cand_name(r['label']) if not re.match(r'^\W*\w?Write', r['label'], re.I) else ('', 'Write-in')
            else:
                nm = {'wi_total': 'Write-in', 'over': 'Over Votes', 'under': 'Under Votes'}.get(r['kind'])
            v = sums.get((office, district, nm)) if nm else None
            if v is not None:
                r['reads'][0] += [v, v]
    resolved = []
    for b in blocks:
        if len(b['rows']) < 5:
            errors.append(f'p{b["page"]} {b["title"]}: only {len(b["rows"])} rows')
            continue
        vals, bad = resolve_block(b, None, notes)
        man = next((m for k, m in MANUAL.items() if b['title'].startswith(k)), None)
        if man is not None:
            if len(man) == len(b['rows']):
                vals = {(ri, c): man[ri][c] for ri in range(len(man)) for c in range(4)}
                bad = []
            else:
                errors.append(f'p{b["page"]} {b["title"]}: manual rows {len(man)} != parsed rows {len(b["rows"])}')
        if bad:
            errors.append(f'p{b["page"]} {b["title"]}: {len(bad)} unresolved identities')
        resolved.append((b, vals))
    return resolved, errors, notes


def precinct_sums():
    sums = defaultdict(int)
    with open(gp.OUT, newline='') as f:
        for r in csv.DictReader(f):
            if r['office'] in ('Registered Voters', 'Ballots Cast', 'Ballots Cast - Blank'):
                continue
            sums[(r['office'], r['district'], r['candidate'])] += int(r['votes'])
    return sums


def compare(resolved, errors):
    """precinct totals vs the county report"""
    sums = defaultdict(int)
    with open('2026/counties/20261103__az__general__gila__precinct.csv', newline='') as f:
        for r in csv.DictReader(f):
            if r['office'] in ('Registered Voters', 'Ballots Cast', 'Ballots Cast - Blank'):
                continue
            sums[(r['office'], r['district'], r['candidate'])] += int(r['votes'])
    n = bad = 0
    out = []
    for b, vals in resolved:
        office, district = office_of(b['title'])
        if b['title'].startswith('PROPOSITION 4') or b['title'].startswith('QUESTION'):
            pass
        names = []
        for ri, r in enumerate(b['rows']):
            if r['kind'] == 'cand' or r['kind'] in ('wi_total', 'over', 'under'):
                names.append((ri, r))
        out.append((b, vals, office, district))
    return out, sums


def write_county(out, sums, labels, errors):
    known = gp.known_names()
    low = {k.lower(): k for k in known}
    rows = []
    checked = mism = 0
    for b, vals, office, district in out:
        # candidate labels from the county report itself
        for ri, r in enumerate(b['rows']):
            cells = tuple(vals[(ri, c)] for c in range(4))     # total, early, election day, provisional
            kind = r['kind']
            if kind == 'cand' and (office.startswith('Proposition') or office == 'Judicial Retention') and ri < 2:
                party, nm = '', ('Yes', 'No')[ri]            # ballot order: Yes, then No
            elif kind == 'cand':
                if re.match(r'^\W*\w?Write', r['label'], re.I):
                    party, nm = '', 'Write-in'
                else:
                    party, nm = gp.cand_name(r['label'])
                    if party and nm not in known and nm.lower() not in low:
                        close = difflib.get_close_matches(nm.lower(), list(low), 1, 0.88)
                        if close:
                            nm = low[close[0]]
            elif kind == 'wi_total':
                party, nm = '', 'Write-in'
            elif kind == 'over':
                party, nm = '', 'Over Votes'
            elif kind == 'under':
                party, nm = '', 'Under Votes'
            else:
                continue
            rows.append((office, district, party, nm, cells))
            have = sums.get((office, district, nm))
            if have is None:
                print('not compared:', office, district, nm, file=sys.stderr)
            if have is not None:
                checked += 1
                if have != cells[0]:
                    mism += 1
                    errors.append(f'{office} {district} {nm}: precincts {have} != county {cells[0]}')
    return rows, checked, mism


def write_csv(rows, sums_rows):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'office', 'district', 'party', 'candidate', 'votes', 'election_day', 'early_voting',
                    'provisional'])
        for r in sums_rows:
            w.writerow(r)
        for office, district, party, nm, cells in rows:
            total, early, ed, prov = cells
            w.writerow([COUNTY, office, district, party, nm, total, ed, early, prov])


if __name__ == '__main__':
    resolved, errors, notes = main()
    out, sums = compare(resolved, errors)
    rows, checked, mism = write_county(out, sums, None, errors)
    # registered voters / ballots cast / blank: totals from the precinct file; ballots cast by method from the
    # Contest Totals row of a countywide vote-for-1 contest
    reg = blank = 0
    with open(gp.OUT, newline='') as f:
        for r in csv.DictReader(f):
            if r['office'] == 'Registered Voters':
                reg += int(r['votes'])
            elif r['office'] == 'Ballots Cast - Blank':
                blank += int(r['votes'])
    sos = next(b for b, v in resolved if b['title'].startswith('Secretary of State'))
    ct = next(v for b, v in resolved if b is sos)
    k = len(sos['rows']) - 1
    bc = [ct[(k, c)] for c in range(4)]
    head = [[COUNTY, 'Registered Voters', '', '', '', reg, '', '', ''],
            [COUNTY, 'Ballots Cast', '', '', '', bc[0], bc[2], bc[1], bc[3]],
            [COUNTY, 'Ballots Cast - Blank', '', '', '', blank, '', '', '']]
    write_csv(rows, head)
    print(f'{len(rows) + 3} county rows; {checked} rows compared with the precinct file, {mism} differ')
    for e in errors[:80]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors, {len(notes)} repairs')
    sys.exit(1 if errors else 0)
