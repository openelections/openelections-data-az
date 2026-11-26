#!/usr/bin/env python3
"""Parse Yavapai County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Yavapai SOS Canvass 26 GE
Combined.pdf. PDF pages 36-262 are the "Statement of Votes Cast" (report pages
1-227): one table per contest, a precinct block per precinct ("GRANITE
(301.00)") with Election Day / Early Voting / Provisional rows, candidates
across the columns (votes and vote share each), then Over / Under votes. A
"Turnout" table (no contest) gives registration and ballots cast per precinct
and method. Candidate names are wrapped over several header lines, so header
words are assigned to the nearest column by x position (pdfplumber).

Writes 2026/counties/20261103__az__general__yavapai__precinct.csv and
validates each contest: candidate votes (incl. write-in) must equal Total
Votes on every row, and precinct sums must equal the report's own "Total"
block.
"""

import csv
import os
import re
import sys
from collections import defaultdict

import pdfplumber

sys.path.insert(0, os.path.dirname(__file__))
from general_clarity_parser import flip_name, normalize_office  # noqa: E402

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/'
                         'Yavapai SOS Canvass 26 GE Combined.pdf')
OUT = '2026/counties/20261103__az__general__yavapai__precinct.csv'
COUNTY = 'Yavapai'
FIRST, LAST = 36, 262
METHODS = {'Election Day': 'election_day', 'Early Voting': 'early_voting',
           'Provisional': 'provisional'}
OUT_METHODS = ['election_day', 'early_voting', 'provisional']
NUMTOK = re.compile(r'^(\d[\d,]*|\d+\.\d\d%|-)$')


def lines_of(words, tol=2.5):
    lines = []
    for w in sorted(words, key=lambda w: (w['top'], w['x0'])):
        for ln in lines:
            if abs(ln[0] - w['top']) < tol:
                ln[1].append(w)
                break
        else:
            lines.append([w['top'], [w]])
    return [(t, sorted(ws, key=lambda w: w['x0'])) for t, ws in lines]


def split_merged(words):
    out = []
    for w in words:
        m = re.fullmatch(r'(\(\w+\))(\(\w+\))', w['text'])
        if m:
            n = len(w['text'])
            mid = w['x0'] + (w['x1'] - w['x0']) * len(m.group(1)) / n
            out.append({**w, 'text': m.group(1), 'x1': mid})
            out.append({**w, 'text': m.group(2), 'x0': mid})
        else:
            out.append(w)
    return out


def parse_page(page):
    words = split_merged(page.extract_words())
    lines = lines_of(words)
    # title line: the line after "Official Final Results". Form A ("Turnout
    # <title>") carries turnout columns; form B (wide contests such as
    # Governor) is just the title and omits them.
    title, tturn, form, tline_words = None, None, None, []
    for k, (top, ws) in enumerate(lines):
        if ' '.join(w['text'] for w in ws).startswith('Official Final Results') and k + 1 < len(lines):
            top2, ws2 = lines[k + 1]
            txt = [w['text'] for w in ws2]
            tturn = top2
            tline_words = ws2
            if txt[0] == 'Turnout':
                form, title = 'A', (' '.join(txt[1:]) or None)
            else:
                form, title = 'B', ' '.join(txt)
            break
    if tturn is None:
        return None
    rows = []          # (kind, label, tokens(word dicts))
    first_data = None
    precinct = None
    for top, ws in lines:
        if top <= tturn:
            continue
        txt = [w['text'] for w in ws]
        m = re.match(r'(.+) \((\d+\.\d+)\)$', ' '.join(txt))
        if m:
            precinct = f'{m.group(1)} ({m.group(2)})'
            rows.append(('precinct', precinct, []))
            first_data = first_data or top
            continue
        if txt[0] in ('Jurisdiction', 'Total') and (len(txt) == 1 or txt[1] in ('Wide',)):
            precinct = 'TOTAL'
            rows.append(('precinct', 'TOTAL', []))
            first_data = first_data or top
            continue
        label = None
        for lab in ('Election Day', 'Early Voting', 'Provisional', 'Total'):
            n = len(lab.split())
            if ' '.join(txt[:n]) == lab and all(NUMTOK.match(t) for t in txt[n:]) and len(txt) > n:
                label = lab
                toks = ws[n:]
                break
        if label:
            rows.append(('row', label, toks))
            first_data = first_data or top
    # words on the title line itself beyond the title text are the top line of
    # wrapped candidate names (headers are bottom-aligned)
    skip = (1 if form == 'A' else 0) + len((title or '').split())
    extra_ws = tline_words[skip:]
    header = ([(tturn, extra_ws)] if extra_ws else []) + \
        [(top, ws) for top, ws in lines if tturn < top < (first_data or 1e9) - 1]
    return title, header, rows, tturn, form


def column_names(header, rows, form='A'):
    """Assign header words to the candidate columns. Returns names for
    candidate/write-in columns in order."""
    full = [r for r in rows if r[0] == 'row' and r[1] != 'Total']
    ncols = max(len(r[2]) for r in full)
    extra = 7 if form == 'A' else 4     # [reg, ballots, %,] reg, total | pairs | over, under
    ti = 4 if form == 'A' else 1        # index of the Total Votes token
    c0 = ti + 1
    nchoice = (ncols - extra) // 2
    centers = []
    for k in range(nchoice):
        xs = []
        for r in full:
            if len(r[2]) == ncols:
                a, b = r[2][c0 + 2 * k], r[2][c0 + 1 + 2 * k]
                xs.append((a['x0'] + b['x1']) / 2)
        centers.append(sum(xs) / len(xs))
    right = max(sum(r[2][-3]['x1'] for r in full if len(r[2]) == ncols) / max(1, sum(
        1 for r in full if len(r[2]) == ncols)), 0)
    names = [[] for _ in centers]
    left_limit = None
    xs = []
    for r in full:
        if len(r[2]) == ncols:
            xs.append(r[2][ti]['x1'])
    tot_x1 = sum(xs) / len(xs)
    cand = [w['x1'] for _, ws in header for w in ws
            if w['text'] == 'Votes' and abs(w['x1'] - tot_x1) < 25]
    left_limit = (max(cand) if cand else tot_x1 - 6) + 1   # right edge of 'Total Votes'
    for top, ws in header:
        for w in ws:
            if w['x1'] <= left_limit or w['text'] in ('Over', 'Under', 'votes') \
                    or re.fullmatch(r'_+', w['text']):
                continue
            if w['x0'] > right + 2:
                continue
            k = min(range(len(centers)), key=lambda i: abs((w['x0'] + w['x1']) / 2 - centers[i]))
            names[k].append((top, w['x0'], w['text']))
    return nchoice, [' '.join(t for _, _, t in sorted(n)) for n in names]



# Header text the x-position assignment cannot recover (names wrapped over
# neighbouring columns); column order was checked against vote totals.
OVERRIDES = {
    ('Governor', ''): ['BIGGS, ANDY (REP)', 'HOBBS, KATIE (DEM)', 'LOMBARDO, RISA (GRN)',
                       'HOURIHAN, TERI ANN (NOL)', 'GONZALEZ, GERTRITRUDE (WI)',
                       'NOVOA, ALICE (WI)', 'WRITE-IN'],
    ('Superintendent of Public Instruction', ''): [
        'YEE, KIMBERLY (REP)', 'RUIZ, TERESA LEYBA (DEM)', 'DAVIS, GERARD (WI)',
        'NEAL, STEPHEN JR. (WI)', 'WRITE-IN'],
    ('Justice of the Peace', 'Prescott'): ['SUITS, DOUGLAS (REP)', 'MUCKERMAN, JEFF (WI)',
                                           'WRITE-IN'],
    ('Mayor', 'City of Peoria'): ['FINN, MICHAEL', 'MILLER, ART', 'WRITE-IN'],
    ('Board Member', 'Mayer U.S.D. #43'): ['MATHERN, MARK', 'HUNSAKER, DAVID',
                                           'FRANCEN, PAMELA', 'FARNSWORTH, BREANNA',
                                           'WRITE-IN'],
    ('Board Member', 'Kirkland E.S.D. #23'): [
        'MCCRACKEN, JENNIFER', 'MIDDLETON, MARK D.', 'SCHWARTZ, RITA', 'MARLEY, IRENE',
        'SMITH, SHARMANE', 'WRITE-IN'],
    ('Board Member', 'Williamson Valley Fire District'): [
        'AUSTERMILLER, KAREN E.', 'HARBICHT, JOHN', 'WAGNER, TRICIA', 'WRITE-IN'],
    ('Board Member', 'Black Canyon City D.W.I.D.'): [
        'BRUECKNER, JEREMY (WI)', 'CHANDLER, DONNA LISA', 'COLLINS, SHAWN (WI)',
        'ROWE, EDWARD (WI)', 'WRITE-IN'],
    ('Board Member', 'Ponderosa Park D.W.I.D.'): [
        'SHANNON, LISA', 'SHAUGHNESSY, LINDA', 'WEEKS, ALAN', 'WHEELER, JACQUELINE',
        'WRITE-IN'],
    ('Board Member', 'Yavapai College District 5'): ['BRACETY, STEPHEN', 'WRITE-IN'],
}

BASE = {'SECRETARY OF STATE', 'ATTORNEY GENERAL', 'STATE TREASURER',
        'SUPERINTENDENT OF PUBLIC INSTRUCTION', 'STATE MINE INSPECTOR',
        'CORPORATION COMMISSIONER', 'CLERK OF THE SUPERIOR COURT', 'GOVERNOR'}


def tc(s):
    s = s.title()
    s = re.sub(r"\bMc([a-z])", lambda m: 'Mc' + m.group(1).upper(), s)
    return s


def office_of(title):
    t = re.sub(r'\s+', ' ', title.strip())
    t = re.sub(r' \(\d+-YEAR TERM\)| \(UNEXPIRED TERM\)', '', t)
    m = re.fullmatch(r'U\.S\. REP IN CONGRESS - DIST\. (\d+)', t)
    if m:
        return 'U.S. House', m.group(1)
    m = re.fullmatch(r'STATE SENATOR - DIST\. (\d+)', t)
    if m:
        return 'State Senate', m.group(1)
    m = re.fullmatch(r'STATE REP - DIST\. (\d+)', t)
    if m:
        return 'State Representative', m.group(1)
    if t.startswith('GOVERNOR'):
        return 'Governor', ''
    if t in BASE:
        return {'CLERK OF THE SUPERIOR COURT': 'Clerk of the Superior Court',
                'SECRETARY OF STATE': 'Secretary of State',
                'SUPERINTENDENT OF PUBLIC INSTRUCTION':
                    'Superintendent of Public Instruction'}.get(t, tc(t)), ''
    m = re.fullmatch(r'BOARD OF SUPERVISORS - DIST\. (\d+)', t)
    if m:
        return 'Board of Supervisors', m.group(1)
    m = re.fullmatch(r'(JUSTICE OF THE PEACE|CONSTABLE): (.+)', t)
    if m:
        return tc(m.group(1)).replace(' Of The ', ' of the '), tc(m.group(2))
    m = re.fullmatch(r'(.+) - JUSTICE OF THE SUPREME COURT', t)
    if m:
        return 'Judicial Retention', 'Supreme Court - ' + flip_name(m.group(1))
    m = re.fullmatch(r'JUDGE OF THE SUPERIOR COURT - DIV\. (\d+)', t)
    if m:
        return 'Judge of the Superior Court', m.group(1)
    m = re.fullmatch(r'PROPOSITION (\d+)', t)
    if m:
        return f'Proposition {m.group(1)}', ''
    m = re.fullmatch(r'(.+?) (?:SCHOOL )?GOVERNING BOARD', t)
    if m:
        return 'Board Member', tc(m.group(1)).replace('School Governing', '').strip()
    m = re.fullmatch(r'(CITY|TOWN) OF (.+?) (MAYOR|VICE MAYOR)', t)
    if m:
        return tc(m.group(3)), tc(f'{m.group(1)} of {m.group(2)}').replace(' Of ', ' of ')
    m = re.fullmatch(r'(CITY|TOWN) OF (.+?) COUNCIL ?MEMBER', t)
    if m:
        return 'Councilmember', tc(f'{m.group(1)} of {m.group(2)}').replace(' Of ', ' of ')
    m = re.fullmatch(r'(.+?) SCHOOL GOVERNING', t)
    if m:
        return 'Board Member', tc(m.group(1))
    m = re.fullmatch(r'(.+? D\.W\.I\.D\.)', t)
    if m:
        return 'Board Member', tc(m.group(1))
    m = re.fullmatch(r'(.+) QUESTION', t)
    if m:
        return 'Question', tc(m.group(1))
    return tc(t), ''


def choice_party_name(label):
    label = re.sub(r'_+', '', label).strip()
    if label.upper().startswith('WRITE'):
        return '', 'Write-in'
    if label in ('YES', 'NO'):
        return '', label.title()
    m = re.search(r'\s*((?:\(\w+\)\s*)+)$', label)
    party = ''
    if m:
        tags = re.findall(r'\((\w+)\)', m.group(1))
        party = next((x for x in tags if x != 'WI'), '')
        label = label[:m.start()]
    label = label.replace(' / ', '/')
    label = re.sub(r'\(\d+-YEAR TERM\)', '', label)
    if '/' in label:
        label = label.split('/')[0]
    name = flip_name(label.strip(' ,'))
    name = re.sub(r'^(\S+(?: \S+)*?) (Jr\.|Sr\.) (\S+)$', r'\1 \3 \2', name)
    return party, name


def to_i(tok):
    return 0 if tok['text'] == '-' or tok['text'].endswith('%') else int(tok['text'].replace(',', ''))


def main():
    pages = []
    with pdfplumber.open(PDF) as pdf:
        for i in range(FIRST - 1, LAST):
            res = parse_page(pdf.pages[i])
            if res:
                pages.append((i + 1, res))
    errors = []
    rv, bc = {}, defaultdict(lambda: {m: 0 for m in OUT_METHODS})
    data = defaultdict(dict)       # (office, district) -> {(precinct, method): tokens}
    totals = defaultdict(dict)
    colnames = {}
    forms = {}
    seen_turnout = set()
    fb_turnout = {}
    prev_title = None
    for pageno, (title, header, rows, tt, form) in pages:
        if not any(r[0] == 'row' for r in rows):
            continue
        if title is None:                      # turnout-only page
            prec = None
            for kind, label, toks in rows:
                if kind == 'precinct':
                    prec = label
                elif label in METHODS and prec != 'TOTAL':
                    if (prec, label) in seen_turnout:
                        if (rv[prec], bc[prec][METHODS[label]]) != (to_i(toks[0]), to_i(toks[1])):
                            errors.append(f'page {pageno} turnout mismatch {prec} {label}')
                    else:
                        seen_turnout.add((prec, label))
                        rv[prec] = to_i(toks[0])
                        bc[prec][METHODS[label]] = to_i(toks[1])
            prev_title = None
            continue
        key = office_of(title)
        if title != prev_title:
            try:
                n, names = column_names(header, rows, form)
            except Exception as e:  # noqa
                errors.append(f'page {pageno} {title}: header error {e}')
                continue
            if n == 2 and all(re.fullmatch(r'(YES|NO| )*', x) for x in names):
                names = ['YES', 'NO']
            if not any('WRITE' in x for x in names):
                names = ['YES', 'NO']
            names = OVERRIDES.get(key, names)
            if len(names) != n:
                errors.append(f'page {pageno} {title}: {n} columns but {len(names)} names')
            colnames[key] = names
            forms[key] = form
            prev_title = title
        names = colnames[key]
        prec = None
        for kind, label, toks in rows:
            if kind == 'precinct':
                prec = label
                continue
            if label == 'Total' and prec != 'TOTAL':
                continue
            extra = 7 if form == 'A' else 4
            if len(toks) != extra + 2 * len(names):
                errors.append(f'page {pageno} {title} {prec} {label}: {len(toks)} tokens for {len(names)} cols')
                continue
            vals = [to_i(t) for t in toks]
            if form == 'A' and prec != 'TOTAL':
                fb_turnout.setdefault((prec, label), (vals[0], vals[1]))
            if form == 'B':
                vals = [0, 0, 0] + vals        # align with form A indices
            (totals if prec == 'TOTAL' else data)[key][(prec, label)] = vals
    # special-district precincts (DWID) have no row in the jurisdiction Turnout
    # table; take registration/ballots from their contests' turnout columns
    missing = {p_ for (p_, _l) in fb_turnout if p_ not in rv}
    for (prec, label), (r_, b_) in fb_turnout.items():
        if prec in missing:
            bc[prec][METHODS[label]] = b_
            rv.setdefault(prec, r_)
    # build output
    out = []
    for key, d in data.items():
        names = colnames[key]
        sums = defaultdict(lambda: [0] * (7 + 2 * len(names)))
        for (prec, label), vals in d.items():
            nv = [vals[5 + 2 * k] for k in range(len(names))]
            if sum(nv) != vals[4]:
                errors.append(f'{key} {prec} {label}: candidates {sum(nv)} != Total Votes {vals[4]}')
            sums[label] = [a + b for a, b in zip(sums[label], vals)]
        for label in METHODS:
            tv = totals[key].get(('TOTAL', label))
            if tv is None:
                errors.append(f'{key}: no Total block {label}')
                continue
            for idx in [4, -2, -1] + [5 + 2 * k for k in range(len(names))]:
                if sums[label][idx] != tv[idx]:
                    errors.append(f'{key} {label} col {idx}: precincts {sums[label][idx]} != Total {tv[idx]}')
    # rows by precinct
    byprec = defaultdict(list)
    for key, d in data.items():
        names = colnames[key]
        precs = sorted({p for p, _ in d})
        for prec in precs:
            if all(d.get((prec, m), [0] * 99)[4] == 0 and d.get((prec, m), [0] * 99)[3] == 0
                   for m in METHODS):
                continue            # precinct not in this contest
            for k, name in enumerate(names):
                party, cand = choice_party_name(name)
                v = [d[(prec, m)][5 + 2 * k] if (prec, m) in d else 0 for m in METHODS]
                byprec[prec].append((key, party, cand, [sum(v)] + v))
            for nm, ix in (('Over Votes', -2), ('Under Votes', -1)):
                v = [d[(prec, m)][ix] if (prec, m) in d else 0 for m in METHODS]
                byprec[prec].append((key, '', nm, [sum(v)] + v))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n = 0
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes'] + OUT_METHODS)
        for prec in sorted(byprec, key=lambda p: (int(re.search(r'\((\d+)', p).group(1)) if re.search(r'\((\d+)', p) else 0, p)):
            label = f'{prec}'
            if prec in rv:
                w.writerow([COUNTY, label, 'Registered Voters', '', '', '', rv[prec], '', '', ''])
                b = bc[prec]
                w.writerow([COUNTY, label, 'Ballots Cast', '', '', '', sum(b.values())] + [b[m] for m in OUT_METHODS])
                n += 2
            for (office, district), party, cand, v in byprec[prec]:
                w.writerow([COUNTY, label, office, district, party, cand] + v)
                n += 1
    print(f'wrote {n} rows for {len(byprec)} precincts to {OUT}')
    for e in errors[:50]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
