#!/usr/bin/env python3
"""Parse Mohave County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Mohave County Canvass to SOS.pdf,
a scan (no text layer): the countywide Clarity "Summary Results Report" (PDF
pages 2-16, with Election Day / Provisional / Early Vote columns) followed by
the "General Election Canvass" (pages 17-52), wide precinct x column tables
with totals only (no vote-method columns).

mohave_ocr.py renders each page in four variants, strips the dotted grid lines
and caches tesseract TSV output. Here every cell is read by voting across the
variants (words are aligned by position) and repaired with the report's own
identities (row total = ED+Prov+Early; candidates + Write-in = Total Votes
Cast; precinct cells sum to the Totals row, which ties to the countywide
summary). Cells that cannot be settled are reported as errors.

Run from the repo root: python3 parsers/mohave_general_parser.py
Writes 2026/counties/20261103__az__general__mohave__precinct.csv (totals only).
"""
import csv
import difflib
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from mohave_ocr import VARIANTS, BAND_VARIANTS, run as run_ocr, run_bands, CACHE  # noqa: E402
from mohave_tsv import words, lines  # noqa: E402
from lapaz_general_parser import row_kind, CONFUSE, clusters, office_of, clean_label  # noqa: E402

OUT = '2026/counties/20261103__az__general__mohave__precinct.csv'
COUNTY = 'Mohave'
SUMMARY_PAGES = range(2, 17)
CANVASS_PAGES = range(17, 53)
SCOLS = ['total', 'election_day', 'provisional', 'early_voting']   # summary column order
PRECINCTS = ['Wikieup', 'White Hills', 'Yucca', 'Chloride', 'North Canyon', 'Oatman', 'Desert Hills',
             'Meadview', 'Dolan Springs', 'Golden Valley', 'Bullhead City', 'Mohave Valley', 'Hackberry',
             'Truxton', 'Kingman Central', 'Kingman North', 'Kingman South', 'Kingman East',
             'Lake Havasu North', 'Lake Havasu South', 'Littlefield', 'Golden Shores', 'Moccasin',
             'Peach Springs', 'Non-Resident Property']
PREC_ID = {name: str(201 + i) for i, name in enumerate(PRECINCTS)}
ZERO = re.compile(r'^[OoQD0]{1,3}$')


def cell_val(tok):
    t = tok.strip().strip('.,;:|)(!\'"‘’_-=')
    if not t:
        return None
    if ZERO.match(t):
        return 0
    if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+', t):
        return int(t.replace(',', ''))
    t2 = t.translate(CONFUSE)
    if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+', t2) and sum(c.isdigit() for c in t) >= len(t) / 2:
        return int(t2.replace(',', ''))
    if t in ('i', 'l', 'I', '1|', '|1'):
        return 1
    return None


def y_rows(n, vars_=None, tol=6.5):
    """-> list of rows (sorted by y); row = {'y', 'v': {variant: [words]}}"""
    allw = []
    for v in (vars_ or list(VARIANTS) + list(BAND_VARIANTS)):
        try:
            ws_ = words(v, n)
        except FileNotFoundError:
            continue
        for l in lines(ws_):
            allw.append((l['y'], v, l['w']))
    allw.sort(key=lambda x: x[0])
    rows = []
    for y, v, w in allw:
        for r in rows[-3:]:
            if abs(r['y'] - y) <= tol:
                r['v'].setdefault(v, []).extend(w)
                break
        else:
            rows.append({'y': y, 'v': {v: list(w)}})
    for r in rows:
        r['y'] = sum(w['y'] for ws in r['v'].values() for w in ws) / sum(len(ws) for ws in r['v'].values())
    rows.sort(key=lambda r: r['y'])
    return rows


# --- generic repair ------------------------------------------------------------

CONFUSABLE = {'1': '4', '4': '1', '6': '8', '8': '6', '3': '8', '5': '6', '0': '8', '7': '1', '9': '8'}
LAMBDA = 12       # cost of one broken identity, in units of "one dissenting OCR read"


def alts_of(v):
    """digit-confusion neighbours of a number (one digit changed)"""
    s = str(v)
    out = set()
    for i, ch in enumerate(s):
        if ch in CONFUSABLE:
            out.add(int(s[:i] + CONFUSABLE[ch] + s[i + 1:]))
    return out


def solve_local(rows, cons, ncols, notes, tag, label_of=lambda ri: ''):
    """rows: [{'reads': [list per col]}]; cons: [[(ri, ci, coef)...]] identities (sum == 0).
    Start from the majority read of every cell, then repair: local search minimising
    LAMBDA * (#broken identities) + (#OCR reads outvoted by the chosen values)."""
    cnt, vals, top = {}, {}, {}
    for ri, r in enumerate(rows):
        for ci in range(ncols):
            c = Counter(r['reads'][ci])
            cnt[(ri, ci)] = c
            top[(ri, ci)] = max(c.values()) if c else 0
            vals[(ri, ci)] = c.most_common(1)[0][0] if c else 0     # nothing read: a faint zero
    by_cell = defaultdict(list)
    for k, con in enumerate(cons):
        for a, b, _ in con:
            by_cell[(a, b)].append(k)

    def cost_of(cell, v):
        if v is None:
            return 0
        return top[cell] - cnt[cell].get(v, 0) if cnt[cell].get(v) else top[cell] + 1

    def broken_con(v, con):
        t = 0
        for a, b, co in con:
            x = v.get((a, b))
            if x is None:
                return True
            t += co * x
        return t != 0

    def total(v):
        nb = sum(broken_con(v, con) for con in cons)
        return LAMBDA * nb + sum(cost_of(c, x) for c, x in v.items()), nb

    cur, nb = total(vals)
    for _ in range(300):
        if nb == 0:
            break
        badk = [k for k, con in enumerate(cons) if broken_con(vals, con)]
        best = None
        tried = set()
        for k in badk:
            con = cons[k]
            cells = [(a, b) for a, b, _ in con]
            cand = {}
            for cell in cells:
                opts = set(cnt[cell]) | ({vals[cell]} if vals[cell] is not None else set())
                if vals[cell] is not None:
                    opts |= alts_of(vals[cell])
                others = [x for x in con if (x[0], x[1]) != cell]
                if all(vals.get((x[0], x[1])) is not None for x in others):
                    co = next(x[2] for x in con if (x[0], x[1]) == cell)
                    tot = -sum(x[2] * vals[(x[0], x[1])] for x in others)
                    if tot % co == 0 and tot // co >= 0:
                        opts.add(tot // co)
                cand[cell] = opts
            moves = []
            for cell in cells:
                for o in cand[cell]:
                    if o != vals[cell]:
                        moves.append(((cell, o),))
            if len(cells) <= 16:
                for i, c1 in enumerate(cells):
                    for c2 in cells[i + 1:]:
                        for o1 in cand[c1] | alts_of(vals[c1] or 0):
                            if o1 == vals[c1]:
                                continue
                            w1 = dict(vals)
                            w1[c1] = o1
                            # solve c2 from this constraint
                            others = [x for x in con if (x[0], x[1]) != c2]
                            if any(w1.get((x[0], x[1])) is None for x in others):
                                continue
                            co = next(x[2] for x in con if (x[0], x[1]) == c2)
                            tot = -sum(x[2] * w1[(x[0], x[1])] for x in others)
                            if tot % co == 0 and tot // co >= 0 and tot // co != vals[c2]:
                                moves.append(((c1, o1), (c2, tot // co)))
            for mv in moves:
                key = tuple(sorted(mv))
                if key in tried:
                    continue
                tried.add(key)
                old = [(c, vals[c]) for c, _ in mv]
                for c, o in mv:
                    vals[c] = o
                j, nb2 = total(vals)
                for c, o in old:
                    vals[c] = o
                if j < cur and (best is None or j < best[0]):
                    best = (j, mv, nb2)
        if best is None:
            break
        cur, mv, nb = best
        for c, o in mv:
            notes.append((tag, label_of(c[0]), c[1], vals[c], o))
            vals[c] = o
    return vals, [con for con in cons if broken_con(vals, con)]


def variants_of(v, unanimous):
    out = {v} | alts_of(v)
    out.add(int('1' + str(v)))
    if not unanimous and v >= 10:
        out.add(int(str(v)[1:]))
    return out


def solve(rows, cons, ncols, notes, tag, label_of=lambda ri: ''):
    for lock in (4, 6, 99):
        out = solve_ilp(rows, cons, ncols, notes, tag, label_of, lock)
        if out is not None:
            return out
    return solve_local(rows, cons, ncols, notes, tag, label_of)


def solve_ilp(rows, cons, ncols, notes, tag, label_of, lock):
    """Minimum-cost choice of every cell (cost = reads outvoted) satisfying every identity,
    as an integer program over candidate values (reads, digit-confusion/dropped-digit variants)."""
    import numpy as np
    from scipy.optimize import milp, LinearConstraint, Bounds
    from scipy.sparse import lil_matrix
    cells, cand, cost = [], {}, {}
    for ri, r in enumerate(rows):
        for ci in range(ncols):
            c = Counter(r['reads'][ci])
            top = max(c.values()) if c else 0
            vs = {}
            for v in c:
                vs[v] = top - c[v]
            if len(c) == 1 and top >= lock:        # unanimous and well read: take as is
                cells.append((ri, ci))
                cand[(ri, ci)] = vs
                continue
            for v in list(c):
                for u in variants_of(v, len(c) == 1 and c[v] >= 3):
                    vs.setdefault(u, top + 1 + (0 if u in alts_of(v) else 1))
            vs.setdefault(0, top + 1)
            cells.append((ri, ci))
            cand[(ri, ci)] = vs
    index, nvar = {}, 0
    for cell in cells:
        for v in cand[cell]:
            index[(cell, v)] = nvar
            nvar += 1
    c_vec = np.zeros(nvar)
    for (cell, v), j in index.items():
        c_vec[j] = cost[(cell, v)] if (cell, v) in cost else cand[cell][v]
    ncon = len(cells) + len(cons)
    A = lil_matrix((ncon, nvar))
    lo, hi = np.zeros(ncon), np.zeros(ncon)
    for k, cell in enumerate(cells):
        for v in cand[cell]:
            A[k, index[(cell, v)]] = 1
        lo[k] = hi[k] = 1
    for k, con in enumerate(cons):
        for a, b, co in con:
            for v in cand[(a, b)]:
                A[len(cells) + k, index[((a, b), v)]] += co * v
    res = milp(c_vec, constraints=LinearConstraint(A.tocsr(), lo, hi), integrality=np.ones(nvar),
               bounds=Bounds(0, 1), options={'time_limit': 20})
    if res.status != 0 or res.x is None:
        return None
    vals = {}
    for cell in cells:
        v = max(cand[cell], key=lambda u: res.x[index[(cell, u)]])
        vals[cell] = v
        c = Counter(rows[cell[0]]['reads'][cell[1]])
        maj = c.most_common(1)[0][0] if c else 0
        if v != maj:
            notes.append((tag, label_of(cell[0]), cell[1], maj, v))
    return vals, []


# --- countywide summary (pages 2-16) ---------------------------------------------

VOTEFOR = re.compile(r'^\W?V\w{2,4}\s?F\w{2}\s?[\dilt+°]', re.I)
CANDRE = re.compile(r'^(REP|DEM|LBT|GRN|IND|NOL|PND|WTP|NPA|[A-Z]{3})\b|^(Yes|No)\b', re.I)

# Contests in report order: (office, district, party-prefixed candidate names).  The scan's own
# titles are abbreviated and noisy, so names/order were read from the page images.
C = lambda *a: [tuple(x.split(' ', 1)) if x.split(' ', 1)[0] in ('REP', 'DEM', 'LBT', 'GRN', 'NOL') else ('', x) for x in a]
YN = ['Yes', 'No']
CONTESTS = [
    ('U.S. House', '2', C('REP Eli Crane', 'DEM Jonathan Nez', 'LBT Curtis Goodwin')),
    ('U.S. House', '9', C('REP Paul Gosar', 'DEM Danielle Sterbinsky')),
    ('Governor', '', C('REP Andy Biggs', 'DEM Katie Hobbs', 'GRN Risa Lombardo', 'NOL Teri Ann Hourihan')),
    ('State Senate', '6', C('REP Lloyd Johnson', 'DEM Jamescita Peshlakai')),
    ('State Senate', '30', C('REP Leo Biasiucci')),
    ('State Representative', '6', C('DEM Mae Peshlakai', 'DEM Ian Teller', 'GRN Brendan Trachsel')),
    ('State Representative', '30', C('REP Mike Gannuscio', 'REP David Rose', 'DEM Brian McMahan')),
    ('Secretary of State', '', C('REP Alexander Kolodin', 'DEM Adrian Fontes', 'GRN Duwayne Collier')),
    ('Attorney General', '', C('REP Warren Petersen', 'DEM Kris Mayes')),
    ('State Treasurer', '', C('REP Elijah Norton', 'DEM Nick Mansour')),
    ('Superintendent of Public Instruction', '', C('REP Kimberly Yee', 'DEM Teresa Leyba Ruiz')),
    ('State Mine Inspector', '', C('REP Walter Presmyk', 'DEM Brian Matlock')),
    ('Corporation Commissioner', '', C('REP Ralph Heap', 'REP Kevin Thompson', 'DEM Jonathon Hill',
                                       'DEM Clara Pratte', 'GRN Mike Cease')),
    ('Clerk of the Superior Court', '', C('REP Christina Spurlock')),
    ('Justice of the Peace', 'Bullhead City', C('REP Jon Moss')),
    ('Justice of the Peace', 'Cerbat', C('REP David Jay Wayt')),
    ('Justice of the Peace', 'Kingman', C('REP Dave Huerta')),
    ('Justice of the Peace', 'Lake Havasu City', C('REP Jennifer Brodie')),
    ('Justice of the Peace', 'North Canyon', C('REP Barbara Brown')),
    ('Constable', 'Bullhead City', C('REP John Deese')),
    ('Constable', 'Cerbat', C('REP Robert McEuen')),
    ('Constable', 'Kingman', C('REP Timothy Griepp')),
    ('Constable', 'Lake Havasu City', C('REP Martin Standsberry')),
    ('Constable', 'North Canyon', C('REP Michael Hoggard')),
    ('Judicial Retention', 'Supreme Court - John Lopez IV', C(*YN)),
    ('Judge of the Superior Court', '1', C('Megan A. McCoy')),
    ('Judge of the Superior Court', '2', C('Derek Carlisle')),
    ('Judge of the Superior Court', '3', C('Steven Moss')),
    ('Judge of the Superior Court', '4', C('Aaron Demke')),
    ('Judge of the Superior Court', '6', C('Eric Gordon')),
    ('Judge of the Superior Court', '7', C('Kenneth L. Gregory')),
    ('Judge of the Superior Court', '8', C('Douglas Camacho')),
    ('Board Member', 'Lake Havasu Unified School District #1', C('Rebecca Main', 'Lisa Roman', 'Brandan Rooney')),
    ('Board Member', 'Colorado River Union High School District #2',
     C('Kory Burgess', 'Brian Furman', 'David Lipinski', 'Aimee Lovelace-Miller', 'Kimberley Qualey', 'Dorn Wilcox')),
    ('Board Member', 'Littlefield Unified School District #9',
     C('Mark Cobb', 'Michael Fagnan', 'Mike Johnston', 'Cathy Wright')),
    ('Board Member', 'Topock Elementary School District #12 (4-year term)',
     C('Betty Boyle', 'Dianna Francis', 'Jean Kuhn')),
    ('Board Member', 'Topock Elementary School District #12 (2-year term)', C('Ma Kala Cormier', 'Chuck Deshazer')),
    ('Board Member', 'Kingman Unified School District #20',
     C('Roger Cox', 'Toni Henry', 'John Venenga', 'Jeri Wolsey')),
    ('Board Member', 'Havasu Heights Domestic Water Improvement District',
     C('Todd Burlingham', 'Lucetta Richard', 'Mark Schroeder', 'William Stellhorn')),
    ('Board Member', 'Mohave Valley Fire District', C('Kenneth Peterson', 'Karen Summitt')),
    ('Councilmember', 'Bullhead City', C('Britnee Kidwell', 'Tami Ring')),
    ('Councilmember', 'Lake Havasu City', C('Jeni Coke', 'Neil Tinsley')),
] + [('Proposition %s' % p, '', C(*YN)) for p in (141, 142, 144, 316, 317, 318, 319, 320, 419, 420)]
# named write-in columns (between Write-in Totals and Not Assigned), by contest index
NAMED = {1: ['G. Seville Hatch', 'William Perry', 'Unofficial Write-in'],
         2: ['Gertritrude Gonzalez', 'Alice Novoa', 'Unofficial Write-in'],
         5: ['Royce "RJ" Mark Jenkins', 'Unofficial Write-in'],
         10: ['Gerard Davis', 'Stephen Neal Jr.', 'Unofficial Write-in'],
         39: ['Emma Watson', 'Unofficial Write-in']}


def yesno(ci):
    return [c[1] for c in CONTESTS[ci][2]] == ['Yes', 'No']


def width(ci):
    if yesno(ci):
        return 5          # Yes, No, Total Votes Cast, Overvotes, Undervotes
    return len(CONTESTS[ci][2]) + len(NAMED.get(ci, [])) + 5


def scol(r):
    return 0 if r < 300 else 1 if r < 352 else 2 if r < 405 else 3


def consensus(texts):
    texts = [re.sub(r'\s+', ' ', t).strip() for t in texts if t.strip()]
    if not texts:
        return ''
    c = Counter(texts)
    top = max(c.values())
    for t in texts:
        if c[t] == top:
            return t


def split_row(r, split_x):
    """-> (label per variant, {variant: [(r, value)]}) for words left / right of split_x"""
    labs, nums = {}, {}
    for v, ws in r['v'].items():
        lw, nw = [], []
        for w in ws:
            x = cell_val(w['t'])
            if w['l'] >= split_x or (x is not None and w['l'] > 150 and re.fullmatch(r'[\d,]+', w['t'].strip('.;:|')) ):
                nw.append((w['r'], x))
            else:
                lw.append(w['t'])
        labs[v] = ' '.join(lw)
        nums[v] = [(rr, x) for rr, x in nw if x is not None]
    return labs, nums


def read_summary():
    stats, blocks, cur = {}, [], None
    for n in SUMMARY_PAGES:
        for r in y_rows(n):
            labs, nums = split_row(r, 225)
            lab = consensus(list(labs.values()))
            if re.match(r'^(Results|Summary|General Election|November|Election Summary|Elec\w+ ?-)', lab) or \
               re.search(r'Page \d+ of|OFFICIAL', lab + ' ' + ' '.join(w['t'] for ws in r['v'].values() for w in ws)[:80]):
                continue
            reads = [[] for _ in range(4)]
            for v, items in nums.items():
                seen = set()
                for rr, x in items:
                    c = scol(rr)
                    if c not in seen:
                        seen.add(c)
                        reads[c].append(x)
            if any(VOTEFOR.match(t) for t in labs.values()) and not any(reads):
                cur = {'rows': []}
                blocks.append(cur)
                continue
            if re.match(r'^(Registered|Ballots|Re\w+ Vot)', lab):
                key = 'Registered Voters' if re.match(r'^Re', lab) else \
                    ('Ballots Cast - Blank' if re.search(r'Bl|ank', lab) else 'Ballots Cast')
                stats[key] = reads
                continue
            if re.match(r'^(Stat|Voter|Election|Precincts? (Complete|Part)|Pracincts|Absentee)', lab) and cur is None:
                continue
            if cur is None:
                continue
            if re.match(r'^(TOTAL|Day\b|Provisional|Early)', lab) or (not lab and not any(reads)):
                continue
            if re.match(r'^Pre\w+ Rep', lab) or re.match(r'^Precincts', lab):
                cur = None
                continue
            alpha = sum(c.isalpha() for c in lab)
            kind = row_kind(lab) if alpha >= 3 else None
            if kind == 'cand' and not CANDRE.match(lab):
                kind = None
            if kind is None and not any(reads):
                continue
            cur['rows'].append({'kind': kind, 'label': lab, 'reads': reads})
    for b in blocks:       # name the rows whose label OCR failed, by position
        rows = b['rows']
        tv = next((i for i, r in enumerate(rows) if r['kind'] == 'total_votes'), None)
        if tv is None:
            tv = next((i for i, r in enumerate(rows) if r['kind'] is None and i > 0), None)
            if tv is not None:
                rows[tv]['kind'] = 'total_votes'
        if tv is not None:
            rest = [r for r in rows[tv + 1:]]
            for r in rest:
                if r['kind'] in (None, 'cand'):
                    have = {x['kind'] for x in rest}
                    r['kind'] = 'over' if 'over' not in have else 'under'
        for r in rows:
            if r['kind'] is None:
                r['kind'] = 'cand'
    return stats, blocks


def summary_constraints(block):
    rows = block['rows']
    kinds = [r['kind'] for r in rows]
    cons = [[(i, 0, 1), (i, 1, -1), (i, 2, -1), (i, 3, -1)] for i in range(len(rows))]
    tv = kinds.index('total_votes') if 'total_votes' in kinds else None
    cand = [i for i, k in enumerate(kinds) if k in ('cand', 'wi_total')]
    wt = kinds.index('wi_total') if 'wi_total' in kinds else None
    named = [i for i, k in enumerate(kinds) if k in ('wi_named', 'not_assigned')]
    for c in range(4):
        if tv is not None:
            cons.append([(i, c, 1) for i in cand if kinds[i] == 'cand' or i == wt] + [(tv, c, -1)])
        if named and wt is not None:
            cons.append([(i, c, 1) for i in named] + [(wt, c, -1)])
    return cons




# --- canvass matrix pages (17-52) -------------------------------------------------

NAME_KEYS = {n.lower().replace(' ', ''): n for n in PRECINCTS}
NAME_KEYS['totals'] = 'Totals'


def match_label(lab):
    t = re.sub(r'^[^A-Za-z]*\d{0,3}[^A-Za-z]*', '', lab)    # drop leading junk and precinct number
    key = re.sub(r'[^a-z]', '', t.lower())
    if len(key) < 4:
        return None
    best = max(NAME_KEYS, key=lambda k: difflib.SequenceMatcher(None, key, k).ratio())
    return NAME_KEYS[best] if difflib.SequenceMatcher(None, key, best).ratio() >= 0.72 else None


def cluster_x(vals, gap=20.0):
    vals = sorted(vals)
    groups = []
    for x in vals:
        if groups and x - groups[-1][-1] <= gap:
            groups[-1].append(x)
        else:
            groups.append([x])
    return groups


def read_matrix_page(n, label_x=225):
    """-> (precinct list [(name, nums, y)], column centers)"""
    rows = y_rows(n)
    data, pending = [], []
    for r in rows:
        labs, nums = split_matrix_row(r, label_x)
        name = None
        cands = [match_label(l) for l in labs.values() if l.strip()]
        for l in labs.values():
            m_ = re.search(r'(?<!\d)(2[0-2]\d)(?!\d)', l)
            if m_ and 0 <= int(m_.group(1)) - 201 < len(PRECINCTS):
                cands.append(PRECINCTS[int(m_.group(1)) - 201])
        cands = [c for c in cands if c]
        if cands:
            name = Counter(cands).most_common(1)[0][0]
        if name:
            data.append((name, nums, r['y']))
        elif max((len(v) for v in nums.values()), default=0) >= 5 and len(nums) >= 2 and r['y'] > 100:
            data.append((None, nums, r['y']))      # a data row whose label was unreadable
    # label-less rows take the one precinct missing between their labelled neighbours
    order = PRECINCTS + ['Totals']
    for i, (name, nums, y) in enumerate(data):
        if name is not None:
            continue
        pi = next((j for j in range(i - 1, -1, -1) if data[j][0]), None)
        ni = next((j for j in range(i + 1, len(data)) if data[j][0]), None)
        prev = order.index(data[pi][0]) if pi is not None else -1
        nxt = order.index(data[ni][0]) if ni is not None else len(order)
        gap = order[prev + 1:nxt]
        ok = len(gap) == 1
        if ok and pi is not None:
            ok = abs((y - data[pi][2]) - 17.45) < 6
        if ok and ni is not None:
            ok = abs((data[ni][2] - y) - 17.45) < 6
        data[i] = (gap[0] if ok else None, nums, y)
    data = [d for d in data if d[0]]
    cols = grid_cols(data)
    return data, cols


GRID0, PITCH = 285.5, 56.2


def grid_cols(data):
    xs = [rr for _, nums, _ in data for items in nums.values() for rr, _ in items]
    tot = [rr for name, nums, _ in data if name == 'Totals' for items in nums.values() for rr, _ in items]
    use = tot or xs
    if not use:
        return []
    top = max(round((x - GRID0) / PITCH) for x in use)
    return [GRID0 + PITCH * j for j in range(top + 1)]


def split_matrix_row(r, label_x):
    labs, nums = {}, {}
    for v, ws in r['v'].items():
        lw, nw = [], []
        for w in ws:
            if w['l'] >= label_x or (w['l'] > 190 and re.fullmatch(r'[\d,]+[.;:|)]?', w['t'])):
                x = cell_val(w['t'])
                if x is not None:
                    nw.append((w['r'], x))
            else:
                lw.append(w['t'])
        labs[v] = ' '.join(lw)
        nums[v] = nw
    return labs, nums


def add_cell_reads(n, data, grid, cols):
    """per-cell OCR (mohave_ocr.cell_job): each read counts three times"""
    import json
    path = os.path.join(CACHE, 'cells', f'pg{n:03d}.json')
    counts = defaultdict(lambda: defaultdict(int))
    if not os.path.exists(path):
        return counts
    named = [(name, y) for name, _, y in data]
    for rec in json.load(open(path)):
        near = min(named, key=lambda t: abs(t[1] - rec['y']), default=None)
        if near is None or abs(near[1] - rec['y']) > 7 or rec['col'] >= len(cols):
            continue
        for t in rec['texts']:
            v = cell_val(t) if t else None
            if v is not None and near[0] in grid:
                grid[near[0]][rec['col']] = grid[near[0]][rec['col']] + [v] * 3
                counts[near[0]][rec['col']] += 1
    return counts


def assign(data, cols):
    """-> {name: [reads per col]}"""
    out = {}
    for name, nums, y in data:
        reads = [[] for _ in cols]
        for v, items in nums.items():
            seen = set()
            for rr, x in items:
                ci = min(range(len(cols)), key=lambda i: abs(cols[i] - rr))
                if abs(cols[ci] - rr) <= 14 and ci not in seen:
                    seen.add(ci)
                    reads[ci].append(x)
        if name in out:
            for ci in range(len(cols)):
                out[name][ci] += reads[ci]
        else:
            out[name] = reads
    return out


def settle(reads):
    """cell reads (a single stray read still counts: the identities will vet it)"""
    return reads


# Cells where the identity solver's value disagrees with the printed digits (checked against the page images):
# (contest label, precinct, column within contest) -> printed value. All are Overvotes/Undervotes cells,
# which the sum identities do not pin down on their own.
OVERRIDES = {
    ('Clerk of the Superior Court', 'Wikieup', 4): 0,
    ('Clerk of the Superior Court', 'Truxton', 4): 0,
    ('Clerk of the Superior Court', 'Kingman Central', 4): 0,
    ('Judicial Retention Supreme Court - John Lopez IV', 'Kingman East', 4): 1434,
    ('Proposition 141', 'Truxton', 4): 6,
    ('Proposition 316', 'White Hills', 4): 10,
    ('Clerk of the Superior Court', 'Kingman North', 4): 1,
    ('Clerk of the Superior Court', 'Kingman East', 4): 1,
    ('Judicial Retention Supreme Court - John Lopez IV', 'Yucca', 4): 113,
    ('Judge of the Superior Court 3', 'Oatman', 5): 17,
    ('Proposition 141', 'North Canyon', 4): 41,
    ('Proposition 141', 'Peach Springs', 4): 11,
    ('Proposition 316', 'Chloride', 4): 8,
    ('U.S. House 2', 'Moccasin', 7): 1,
    ('U.S. House 9', 'Littlefield', 9): 11,
    ('Proposition 419', 'Bullhead City', 3): 1,
}

STATS_TOTALS = {'rv': 146949, 'bc': 79840, 'blank': 21}   # countywide Summary Results Report


def main():
    errors, notes = [], []
    # statistics page (17)
    data, cols = read_matrix_page(17)
    grid = assign(data, cols)
    add_cell_reads(17, data, grid, cols)
    if len(cols) != 3:
        errors.append(f'page 17: expected 3 numeric columns, found {len(cols)}')
    names = [n for n in PRECINCTS if n in grid]
    rows = [{'reads': [settle(grid[n][c]) for c in range(3)]} for n in names + ['Totals']]
    for c, key in enumerate(('rv', 'bc', 'blank')):
        rows[-1]['reads'][c] = rows[-1]['reads'][c] + [STATS_TOTALS[key]] * 2
    cons = [[(i, c, 1) for i in range(len(names))] + [(len(names), c, -1)] for c in range(3)]
    vals, bad = solve(rows, cons, 3, notes, 'stats', lambda ri: (names + ['Totals'])[ri])
    if bad:
        errors.append(f'page 17 statistics: {len(bad)} identities do not hold')
    if len(names) != 25:
        errors.append(f'page 17: found {len(names)} precinct rows, expected 25')
    stats = {n: [vals[(i, c)] for c in range(3)] for i, n in enumerate(names)}

    results = {}                # (contest index) -> {precinct: [cells]}
    k = 0
    only = {int(x) for x in os.environ.get('MOHAVE_PAGES', '').split(',') if x}
    for n in range(18, 53):
        data, cols = read_matrix_page(n)
        grid = assign(data, cols)
        page_reads = {p: [len(r) for r in reads] for p, reads in grid.items()}      # whole-page OCR variants only
        cell_counts = add_cell_reads(n, data, grid, cols)
        # which contests are on this page
        wsum, take = 0, []
        while k < len(CONTESTS) and wsum < len(cols):
            wsum += width(k)
            take.append(k)
            k += 1
        if wsum != len(cols):
            errors.append(f'page {n}: {len(cols)} columns do not fit contests {take} (width {wsum})')
            continue
        if only and n not in only:
            continue
        off = 0
        for ci in take:
            office, district, cands = CONTESTS[ci]
            nc, nn = len(cands), len(NAMED.get(ci, []))
            w = width(ci)
            if yesno(ci):
                iwit, ina, itv = None, None, nc
            else:
                iwit, ina, itv = nc, nc + 1 + nn, nc + 2 + nn
            pnames = [p for p in PRECINCTS if p in grid and sum(
                1 for c in range(off, off + w) if page_reads[p][c] >= 2 or cell_counts[p][c] >= 2) >= max(3, w // 2)]
            rows = [{'reads': [settle(grid[p][c]) for c in range(off, off + w)]} for p in pnames]
            tot = grid.get('Totals')
            rows.append({'reads': [settle(tot[c]) for c in range(off, off + w)] if tot else [[] for _ in range(w)]})
            t = len(pnames)
            cons = []
            for i in range(t + 1):
                if iwit is None:
                    cons.append([(i, c, 1) for c in range(nc)] + [(i, itv, -1)])
                    continue
                cons.append([(i, c, 1) for c in range(nc + 1)] + [(i, itv, -1)])          # cands + write-in = TVC
                cons.append([(i, c, 1) for c in range(nc + 1, ina + 1)] + [(i, iwit, -1)])  # named + NA = write-in
            for c in range(w):
                cons.append([(i, c, 1) for i in range(t)] + [(t, c, -1)])
            label = f'{office} {district}'.strip()
            n0 = len(notes)
            vals, bad = solve(rows, cons, w, notes, label, lambda ri, pn=pnames: (pn + ['Totals'])[ri])
            ys = {nm: y for nm, _, y in data}
            for i in range(n0, len(notes)):      # locate each repair on its page: (page, absolute column, row y)
                notes[i] = tuple(notes[i]) + (n, off + notes[i][2], ys.get(notes[i][1]))
            if bad:
                errors.append(f'p{n} {label}: {len(bad)} identities do not hold')
                if os.environ.get('MOHAVE_DEBUG'):
                    pn = pnames + ['Totals']
                    for con in bad[:6]:
                        print('  BAD', label, [(pn[a], b, vals.get((a, b)), rows[a]['reads'][b]) for a, b, _ in con], file=sys.stderr)
            for (olab, opn, oc), ov in OVERRIDES.items():
                if olab == label and opn in pnames:
                    vals[(pnames.index(opn), oc)] = ov
            if os.environ.get('MOHAVE_FLAGS'):
                print('PAGE', n, label, 'cols', off, off + w - 1, 'precincts', len(pnames), file=sys.stderr)
            if os.environ.get('MOHAVE_FLAGS'):      # over/under columns whose precinct sum is not the printed (majority-read) total
                for c in ((3, 4) if iwit is None else (itv + 1, itv + 2)):
                    got = sum(vals[(i, c)] or 0 for i in range(t))
                    rd = Counter(rows[t]['reads'][c]).most_common(2)
                    if not rd or rd[0][0] != got:
                        print('FLAG', n, label, 'col', off + c, 'sum', got, 'total reads', rd, file=sys.stderr)
            results[ci] = {p: [vals[(i, c)] for c in range(w)] for i, p in enumerate(pnames)}
            results[ci]['Totals'] = [vals[(t, c)] for c in range(w)]
            off += w
    if k != len(CONTESTS):
        errors.append(f'only {k} of {len(CONTESTS)} contests placed')

    # soft sanity: statewide contests' votes + over + under vs ballots cast
    for ci in (2, 7):
        office, district, cands = CONTESTS[ci]
        for p, cells in results.get(ci, {}).items():
            if p == 'Totals':
                continue
            if yesno(ci):
                continue
            q = len(cands) + len(NAMED.get(ci, []))
            tv, ov, uv = cells[q + 2:q + 5]
            bc = stats[p][1]
            if None in (tv, ov, uv, bc):
                continue
            if tv + ov + uv != bc:
                notes.append(('ballot-check', f'{office} {p}', tv + ov + uv, bc, '(info)'))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    nrows = 0
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes'])
        for p in PRECINCTS:
            if p not in stats:
                continue
            label = f'{PREC_ID[p]} {p}'
            rv, bc, bl = stats[p]
            w.writerow([COUNTY, label, 'Registered Voters', '', '', '', rv])
            w.writerow([COUNTY, label, 'Ballots Cast', '', '', '', bc])
            w.writerow([COUNTY, label, 'Ballots Cast - Blank', '', '', '', bl])
            nrows += 3
            for ci, (office, district, cands) in enumerate(CONTESTS):
                cells = results.get(ci, {}).get(p)
                if cells is None:
                    continue
                for (party, name), v in zip(cands, cells):
                    w.writerow([COUNTY, label, office, district, party, name, v])
                    nrows += 1
                nc = len(cands)
                if yesno(ci):
                    for nm, k in (('Over Votes', 3), ('Under Votes', 4)):
                        w.writerow([COUNTY, label, office, district, '', nm, cells[k]])
                        nrows += 1
                    continue
                w.writerow([COUNTY, label, office, district, '', 'Write-in', cells[nc]])
                nrows += 1
                for j, nm in enumerate(NAMED.get(ci, [])):
                    if nm != 'Unofficial Write-in':
                        w.writerow([COUNTY, label, office, district, '', nm, cells[nc + 1 + j]])
                        nrows += 1
                for nm, k in (('Over Votes', nc + 3 + len(NAMED.get(ci, []))), ('Under Votes', nc + 4 + len(NAMED.get(ci, [])))):
                    w.writerow([COUNTY, label, office, district, '', nm, cells[k]])
                    nrows += 1
    print(f'wrote {nrows} rows to {OUT}')
    fixes = [x for x in notes if x[0] != 'ballot-check']
    print(f'{len(fixes)} OCR cells repaired from identities', file=sys.stderr)
    if os.environ.get('MOHAVE_NOTES'):
        for x in notes:
            print('NOTE', x, file=sys.stderr)
    for e in errors[:80]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    if len(os.listdir(os.path.join(CACHE, 'a'))) < len(list(range(2, 65))) or \
            not os.path.isdir(os.path.join(CACHE, 'e')) or len(os.listdir(os.path.join(CACHE, 'e'))) < 36:
        run_ocr()
    if not os.path.isdir(os.path.join(CACHE, 'cells')) or len(os.listdir(os.path.join(CACHE, 'cells'))) < 36:
        from mohave_ocr import run_cells
        os.makedirs(os.path.join(CACHE, 'cells'), exist_ok=True)
        run_cells()
    if not os.path.isdir(os.path.join(CACHE, 'h')) or len(os.listdir(os.path.join(CACHE, 'h'))) < 36:
        run_bands()
    main()
