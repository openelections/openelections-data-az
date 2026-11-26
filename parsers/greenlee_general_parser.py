#!/usr/bin/env python3
"""Parse Greenlee County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Greenlee 2026 General
Election Canvass.pdf. It contains the Clarity "Summary Results Report"
(countywide; used only to validate) and the "Precinct Results Report" for the
county's 6 precincts, found here by their page titles. The PDF is an OCR'd
print of the Clarity report, so:

* contest titles carry OCR typos ("PROPOSmON 317", "akSupCrt") and are matched
  to the known contest list by fuzzy comparison;
* a row's numbers sit on slightly different baselines than its label, so each
  number is attached to the nearest label line vertically and to a column by
  its right edge (TOTAL, VOTE %, Election Day, Early, Provisional, Late Early),
  using the column-header words on the same page as anchors;
* cells the OCR dropped are recovered from the report's own identities: a row's
  total = sum of its vote methods; each column's candidate rows (incl.
  Write-In Totals) sum to Total Votes Cast; vote % x Total Votes Cast gives a
  missing total. Anything not recoverable is reported as an error.

Writes 2026/counties/20261103__az__general__greenlee__precinct.csv, validated
against Total Votes Cast per contest and the countywide Summary Results Report.
"""

import csv
import difflib
import os
import re
import sys
from collections import defaultdict

import pdfplumber

sys.path.insert(0, os.path.dirname(__file__))
from general_clarity_parser import clean_party_name  # noqa: E402

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/'
                         'Greenlee 2026 General Election Canvass.pdf')
OUT = '2026/counties/20261103__az__general__greenlee__precinct.csv'
COUNTY = 'Greenlee'
PRECINCTS = {'001': 'Eagle', '002': 'Blue', '003': 'Clifton', '004': 'Morenci',
             '005': 'York/Sheldon', '006': 'Duncan'}
METHODS = ['election_day', 'early_voting', 'provisional', 'late_early_voting']
COLS = ['total'] + METHODS            # solver column order
DEFAULT_ANCHORS = {'total': 201, 'election_day': 278, 'early_voting': 316,
                   'provisional': 355, 'late_early_voting': 392}

CANON = {
    'usrepdist6': ('U.S. House', '6'),
    'governandltgovern': ('Governor', ''),
    'statesenatordist19': ('State Senate', '19'),
    'staterepdist19': ('State Representative', '19'),
    'secretaryofstate': ('Secretary of State', ''),
    'attorneygeneral': ('Attorney General', ''),
    'statetreasurer': ('State Treasurer', ''),
    'suptpubinst': ('Superintendent of Public Instruction', ''),
    'stmineins': ('State Mine Inspector', ''),
    'corpcommiss': ('Corporation Commissioner', ''),
    'clksupcrt': ('Clerk of the Superior Court', ''),
    'justofpeace1': ('Justice of the Peace', 'Precinct 1'),
    'justofpeace2': ('Justice of the Peace', 'Precinct 2'),
    'constableprecinct1': ('Constable', 'Precinct 1'),
    'constableprecinct2': ('Constable', 'Precinct 2'),
    'retainjusticelopeziviohn': ('Judicial Retention', 'Supreme Court - John Lopez IV'),
    'retainjudgeeppichkarl': ('Judicial Retention', 'Karl Eppich'),
    'retainjudgegardlaceystover': ('Judicial Retention', 'Lacey Stover Gard'),
    'retainjudgeoneilchristopher': ('Judicial Retention', "Christopher O'Neil"),
    'judgesupcrt': ('Judge of the Superior Court', ''),
    'boardforgiftmoren': ('Board Member', 'GIFT-Morenci'),
}
for n in (141, 142, 144, 316, 317, 318, 319, 320, 403, 404):
    CANON[f'proposition{n}'] = (f'Proposition {n}', '')
KEYS = list(CANON)


def title_key(t):
    return re.sub(r'[^a-z0-9]', '', t.lower())


def canon_title(t):
    k = title_key(t)
    if k in CANON:
        return CANON[k]
    # digits must agree exactly (141 vs 142), letters may carry OCR typos
    cands = [c for c in KEYS if re.sub(r'\D', '', c) == re.sub(r'\D', '', k)]
    best = difflib.get_close_matches(k, cands, n=2, cutoff=0.78)
    if not best:
        raise ValueError(f'unknown title {t!r}')
    return CANON[best[0]]


def is_num(t):
    return re.fullmatch(r'\d[\d,]*|\d+\.\d\d%', t) is not None


def page_lines(page, total_only=False):
    """-> [(text, {col: int}, pct or None, top)] with numbers attached."""
    words = page.extract_words()
    nums = [w for w in words if is_num(w['text']) and w['x0'] > 170]
    labels = [w for w in words if not (is_num(w['text']) and w['x0'] > 170)]
    lines = []
    for w in sorted(labels, key=lambda w: (w['top'], w['x0'])):
        for ln in lines:
            if abs(ln['top'] - w['top']) < 2.5:
                ln['words'].append(w)
                break
        else:
            lines.append({'top': w['top'], 'words': [w], 'nums': []})
    for ln in lines:
        ln['words'].sort(key=lambda x: x['x0'])
        ln['text'] = ' '.join(x['text'] for x in ln['words'])
    row_re = re.compile(r'([A-Z][A-Z\'.\- ]+, [A-Z]|REP|DEM|GRN|LBT|LIB|NOL|IND|YES|NO\b|Write-In|Not Assigned|'
                        r'Total Votes|Overvotes|Undervotes|Contest Totals|'
                        r'Registered Voters|Ballots Cast)')
    rowlines = [ln for ln in lines if row_re.match(ln['text'])]
    for w in nums:
        best = min(rowlines, key=lambda ln: abs(ln['top'] - w['top']), default=None)
        if best is not None and abs(best['top'] - w['top']) < 7:
            best['nums'].append(w)
    headers = []
    for ln in lines:
        txt = [x['text'] for x in ln['words']]
        earlys = [x for x in ln['words'] if x['text'] == 'Early']
        if 'TOTAL' in txt and len(earlys) == 2 and 'Election' in txt and 'Provisional' in txt:
            headers.append((ln['top'], {
                'total': ln['words'][txt.index('TOTAL')]['x1'],
                'election_day': ln['words'][txt.index('Election')]['x1'],
                'early_voting': earlys[0]['x1'],
                'provisional': ln['words'][txt.index('Provisional')]['x1'],
                'late_early_voting': earlys[-1]['x1']}))
    if not headers:
        headers = [(0, dict(DEFAULT_ANCHORS))]
    out = []
    for ln in sorted(lines, key=lambda ln: ln['top']):
        cols, pct = {}, None
        for w in ln['nums']:
            if w['text'].endswith('%'):
                pct = float(w['text'][:-1])
                continue
            prior = [h for h in headers if h[0] <= w['top'] + 2]
            anchors = (prior[-1] if prior else headers[0])[1]
            name = min(anchors, key=lambda k: abs(w['x1'] - (anchors[k] - 3.5)))
            if total_only:
                first = min((x for x in ln['nums'] if not x['text'].endswith('%')),
                            key=lambda x: x['x0'])
                pcts = [x for x in ln['nums'] if x['text'].endswith('%')]
                if w is first and (not pcts or w['x1'] < min(x['x0'] for x in pcts)):
                    cols['total'] = int(w['text'].replace(',', ''))
                continue
            if name in cols:
                cols[name + '_dup'] = int(w['text'].replace(',', ''))
            cols[name] = int(w['text'].replace(',', ''))
        out.append((ln['text'], cols, pct, ln['top']))
    return out


def solve(rows, total_row):
    """rows: candidate rows (dict col->int|None, pct); total_row: Total Votes
    Cast dict. Fills dropped cells; returns list of unresolved descriptions."""
    allrows = rows + [total_row]
    for r in allrows:
        # a stray number in the TOTAL column (e.g. "100" from a split "100.00%")
        if all(r.get(m) is not None for m in METHODS) and r.get('total') is not None \
                and r['total'] != sum(r[m] for m in METHODS):
            r['total'] = None
    for _ in range(6):
        changed = False
        for r in allrows:                       # total = sum of methods
            unk = [c for c in COLS if r.get(c) is None]
            if len(unk) == 1:
                u = unk[0]
                if u == 'total':
                    r['total'] = sum(r[m] for m in METHODS)
                else:
                    r[u] = r['total'] - sum(r[m] for m in METHODS if m != u)
                changed = True
        for c in COLS:                          # candidates sum to Total Votes Cast
            unk = [r for r in rows if r.get(c) is None]
            tv = total_row.get(c)
            if len(unk) == 1 and tv is not None:
                unk[0][c] = tv - sum(r[c] for r in rows if r is not unk[0])
                changed = True
            elif not unk and tv is None:
                total_row[c] = sum(r[c] for r in rows)
                changed = True
        if total_row.get('total') is not None:  # vote % gives a missing total
            for r in rows:
                if r.get('total') is None and r.get('_pct') is not None:
                    est = round(r['_pct'] * total_row['total'] / 100)
                    if abs(est * 100 / total_row['total'] - r['_pct']) < 0.01 + 1e-9:
                        r['total'] = est
                        changed = True
        if not changed:
            break
    bad = []
    for r in allrows:
        miss = [c for c in COLS if r.get(c) is None]
        if miss:
            bad.append((r.get('_label'), miss))
    return bad


def solve_one(r):
    """Fill a dropped cell of a lone row (Overvotes/Undervotes) from total = sum of methods."""
    if all(r.get(m) is not None for m in METHODS) and r.get('total') is not None \
            and r['total'] != sum(r[m] for m in METHODS):
        r['total'] = None       # stray "100" from a split "100.00%"
    unk = [c for c in COLS if r.get(c) is None]
    if len(unk) == 1:
        u = unk[0]
        r[u] = sum(r[m] for m in METHODS) if u == 'total' else r['total'] - sum(r[m] for m in METHODS if m != u)
        return []
    return [(r.get('_label'), unk)] if unk else []


def parse(pages, errors, unitless=False):
    total_only = unitless
    """-> blocks[(unit, office, district)] = list of rows, plus stats[unit]."""
    blocks = {}
    extras = {}         # (unit, office, district) -> {'over': row, 'under': row}
    cur_ou = {}
    vote_for = 1
    stats = defaultdict(dict)
    unit = 'COUNTY' if unitless else None
    state, title_buf, contest = 'title', [], None
    cur_rows, cur_total = None, None

    def close():
        nonlocal cur_rows, cur_total, cur_ou, vote_for
        if contest is not None and cur_rows is not None:
            bad = ([] if total_only else solve(cur_rows, cur_total)) if cur_total or total_only \
                else [('no total row', [])]
            for b in bad:
                errors.append(f'{unit} {contest}: unresolved {b}')
            key = (unit, *contest)
            extras[key] = dict(cur_ou, n=vote_for)
            if key in blocks:       # block resumed after a page break
                blocks[key] = (blocks[key][0] + cur_rows, cur_total)
            else:
                blocks[key] = (cur_rows, cur_total)
        cur_rows, cur_total, cur_ou = None, None, {}

    for page in pages:
        for text, cols, pct, top in page_lines(page, total_only):
            text = re.sub(r'^(Genera.? Election|Novemb\w+ 3[.,] 2026 County of Greenlee, '
                          r'State of Arizona)\s*', '', text)
            if not text:
                continue
            if text.startswith(('Precinct Summary', 'Election Summary', 'Precinct Results',
                                'Summary Results', 'General Election', 'November',
                                'CANVASS', 'OFFICIAL', 'County of')):
                continue
            m = re.match(r'(\d{3})\b', text)
            if m and not unitless and m.group(1) in PRECINCTS and len(text) < 30 \
                    and not cols:
                close()
                unit = m.group(1)
                state, title_buf, contest = 'title', [], None
                continue
            if re.match(r'(TOTAL|Election|Day|Early)\b', text) or 'VOTE%' in text:
                continue
            if text.startswith('Vote For'):
                close()
                mvf = re.search(r'\d+', text)
                vote_for = int(mvf.group()) if mvf else 1
                try:
                    contest = canon_title(' '.join(title_buf))
                except ValueError as e:
                    errors.append(f'{unit}: {e}')
                    contest = ('UNKNOWN', ' '.join(title_buf))
                state, title_buf = 'block', []
                cur_rows, cur_total = [], None
                continue
            if unit is None:
                continue
            if state == 'title':
                st = stats[unit]
                flat = text.replace(' ', '')
                if flat.startswith('RegisteredVoters-Total'):
                    st['rv'] = cols.get('total')
                elif flat.startswith('BallotsCast-Total'):
                    st['bc'] = dict(cols, _label='bc')
                elif flat.startswith('BallotsCast-Blank'):
                    st['blank'] = dict(cols, _label='blank')
                elif text.startswith(('Registered Voters', 'Ballots Cast', 'Voter Turnout',
                                      'Election Day Precincts', 'Precincts', 'Absentee',
                                      'Statistics')):
                    pass
                elif not cols:
                    title_buf.append(text)
                continue
            if text.startswith(('Not Assigned', 'Contest Totals')) \
                    or re.match(r'Write-In\s*:', text):
                continue
            row = {c: cols.get(c) for c in COLS}
            row['_pct'] = pct
            row['_label'] = text
            if text.startswith('Overvotes'):
                cur_ou['over'] = row
                continue
            if text.startswith('Undervotes'):
                cur_ou['under'] = row
                close()
                state, title_buf = 'title', []
                continue
            if text.startswith('Total Votes Cast'):
                cur_total = row
                continue
            if cur_rows is None:
                continue
            t_ = re.sub(r'\s+[\d.,%]+$', '', text)
            # OCR turns the comma of "LAST, FIRST" into a period
            if ',' not in t_:
                t_ = re.sub(r"^((?:REP|DEM|GRN|LBT|LIB|NOL|IND) [A-Z'\- ]+)\.\s*(?=[A-Z])", r'\1, ', t_)
            row['_text'] = t_
            cur_rows.append(row)
    close()
    return blocks, stats, extras


def find_pages(pdf):
    summ, prec = [], []
    for pg in pdf.pages:
        words = pg.extract_words()
        head = ' '.join(w['text'] for w in sorted(words, key=lambda w: (round(w['top']), w['x0']))[:6])
        if head.startswith('Precinct Results Report'):
            prec.append(pg)
        elif head.startswith('Summary Results Report'):
            summ.append(pg)
    return summ, prec


def election_summary_rv(pdf):
    """Per-precinct registered voters and ballots counted from the canvass's
    'Election Summary / Precinct Number' table."""
    for pg in pdf.pages[:30]:
        words = pg.extract_words()
        text = ' '.join(w['text'] for w in words)
        if 'ELECTION SUMMARY' in text and 'PRECINCT NUMBER' in text:
            out = {}
            labs = [w for w in words if w['text'] == 'Total' and w['x0'] < 130]
            for lw in labs:
                lab = ' '.join(w['text'] for w in sorted(
                    (w for w in words if abs(w['top'] - lw['top']) < 2.5 and w['x0'] < 250),
                    key=lambda w: w['x0']))
                nums = [int(w['text'].replace(',', '')) for w in sorted(
                    (w for w in words if is_num(w['text']) and w['x0'] > 250
                     and abs(w['top'] - lw['top']) < 8 and not w['text'].endswith('%')),
                    key=lambda w: w['x0'])]
                if lab.startswith('Total Registered'):
                    out['rv'] = nums
                elif lab.startswith('Total Ballots Counted'):
                    out['bc'] = nums
            return out
    return {}


# Undervotes cells the OCR dropped that the sums cannot recover (read from the page images)
OU_MANUAL = {
    ('001', 'Corporation Commissioner', '', 'under'): {'election_day': 1, 'early_voting': 1},
    ('001', 'Justice of the Peace', 'Precinct 1', 'under'): {'early_voting': 1, 'late_early_voting': 1},
    ('005', 'Constable', 'Precinct 1', 'under'): {'election_day': 1, 'late_early_voting': 1},
}


def resolve_ou(extras, blocks, stats, errors):
    """Fill dropped Overvotes/Undervotes cells. A row's total is the sum of its
    methods. In whole-precinct vote-for-1 contests Total Votes Cast + Overvotes +
    Undervotes equals the precinct's Ballots Cast less a small constant per
    precinct and column (ballots with no votes in the down-ballot races); that
    constant is taken from the contests whose rows are complete and must be
    shared by at least three of them."""
    local = ('Justice of the Peace', 'Constable', 'Board Member')
    for (unit_, off_, dist_, kind_), cells in OU_MANUAL.items():
        r_ = extras[(unit_, off_, dist_)][kind_]
        for c_, v_ in cells.items():
            if r_.get(c_) is None:
                r_[c_] = v_
    deficits = defaultdict(lambda: defaultdict(list))        # (unit, col) -> [bc - tv - o - u]
    pending = []
    for key, ex in extras.items():
        unit, office, district = key
        if unit == 'COUNTY' or key not in blocks:
            continue
        for kind in ('over', 'under'):
            if kind in ex:
                solve_one(ex[kind])
        tv, bc = blocks[key][1], stats[unit].get('bc', {})
        if ex.get('n') != 1 or 'over' not in ex or 'under' not in ex \
                or office in local or office.startswith('Proposition 4'):
            continue
        o, u = ex['over'], ex['under']
        if all(r.get(c) is not None for r in (tv, o, u) for c in COLS) and all(bc.get(c) is not None for c in COLS):
            for c in COLS:
                deficits[(unit, c)][bc[c] - tv[c] - o[c] - u[c]].append(key)
        else:
            pending.append(key)
    base = {}
    for uc, d in deficits.items():
        val, keys = max(d.items(), key=lambda kv: len(kv[1]))
        if len(keys) >= 3 and len(keys) >= 0.6 * sum(len(v) for v in d.values()):
            base[uc] = val
    for key in pending:
        unit = key[0]
        ex, tv, bc = extras[key], blocks[key][1], stats[unit].get('bc', {})
        o, u = ex['over'], ex['under']
        for _ in range(3):
            for c in COLS:
                if (unit, c) in base and tv.get(c) is not None and bc.get(c) is not None:
                    if o.get(c) is not None and u.get(c) is None:
                        u[c] = bc[c] - base[(unit, c)] - tv[c] - o[c]
                        print(f'note: {key} undervotes {c} = {u[c]} from ballots cast', file=sys.stderr)
                    elif u.get(c) is not None and o.get(c) is None:
                        o[c] = bc[c] - base[(unit, c)] - tv[c] - u[c]
                        print(f'note: {key} overvotes {c} = {o[c]} from ballots cast', file=sys.stderr)
            solve_one(o)
            solve_one(u)
    for key, ex in extras.items():
        if key[0] == 'COUNTY':
            continue
        for kind in ('over', 'under'):
            r = ex.get(kind)
            if r is not None and any(r.get(c) is None for c in COLS):
                errors.append(f'{key[0]} {key[1:]}: unresolved {kind} {[c for c in COLS if r.get(c) is None]}')


def main():
    errors = []
    with pdfplumber.open(PDF) as pdf:
        summ, prec = find_pages(pdf)
        print(f'{len(summ)} summary pages, {len(prec)} precinct pages', file=sys.stderr)
        blocks, stats, extras = parse(prec, errors)
        tbl = election_summary_rv(pdf)
        sblocks, sstats, sextras = parse(summ, errors, unitless=True)

    # candidate rows per unit
    rows = defaultdict(dict)
    last_of = {}
    for (unit, office, district), (crow, tot) in blocks.items():
        for r in crow:
            party, cand = clean_party_name(re.sub(r'^LIB ', 'LBT ', r['_text']),
                                           {'party_prefix': True})
            rows[unit][(office, district, party, cand)] = [r[c] for c in COLS]
            last_of[(unit, office, district)] = (party, cand)
        s = sum(r['total'] for r in crow if r['total'] is not None)
        if tot.get('total') is not None and s != tot['total']:
            errors.append(f'{unit} {office} {district}: candidates {s} != Total Votes Cast {tot["total"]}')
        for m in METHODS:
            sm = sum(r[m] for r in crow if r[m] is not None)
            if tot.get(m) is not None and sm != tot[m]:
                errors.append(f'{unit} {office} {district}: {m} {sm} != Total Votes Cast {tot[m]}')
    # countywide comparison
    got = defaultdict(int)
    for unit, crow in rows.items():
        for k, v in crow.items():
            got[k] += v[0] or 0
    sgot = defaultdict(int)
    for (unit, office, district), (crow, tot) in sblocks.items():
        for r in crow:
            party, cand = clean_party_name(re.sub(r'^LIB ', 'LBT ', r['_text']),
                                           {'party_prefix': True})
            if r['total'] is not None:
                sgot[(office, district, party, cand)] += r['total']
    for k, v in sgot.items():
        if got.get(k, 0) != v and got.get(k, 0) != 0:
            errors.append(f'summary mismatch {k}: precincts {got.get(k, 0)} != summary {v}')
    for k in got:
        if k not in sgot:     # summary row's total was dropped by the OCR
            print(f'note: {k} has no readable total in the summary report', file=sys.stderr)
    for u, s in stats.items():
        for key in ('bc', 'blank'):
            d = s.get(key)
            if d is None:
                errors.append(f'{u}: no {key}')
                continue
            miss = [c for c in COLS if d.get(c) is None]
            if len(miss) == 1:
                c = miss[0]
                d[c] = (sum(d[m] for m in METHODS) if c == 'total'
                        else d['total'] - sum(d[m] for m in METHODS if m != c))
            elif miss:
                errors.append(f'{u}: {key} missing {miss}')
            elif sum(d[m] for m in METHODS) != d['total']:
                errors.append(f'{u}: {key} methods != total')

    resolve_ou(extras, blocks, stats, errors)

    for i, u in enumerate(sorted(PRECINCTS)):
        if tbl.get('rv') and len(tbl['rv']) == 7:
            if stats[u].get('rv') != tbl['rv'][i]:
                print(f'note: {u} RV {stats[u].get("rv")} on precinct page; using '
                      f'{tbl["rv"][i]} from the Election Summary table', file=sys.stderr)
                stats[u]['rv'] = tbl['rv'][i]
        if tbl.get('bc') and len(tbl['bc']) == 7 and stats[u]['bc'].get('total') != tbl['bc'][i]:
            errors.append(f'{u}: ballots {stats[u]["bc"].get("total")} != Election Summary {tbl["bc"][i]}')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n = 0
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate',
                    'votes'] + METHODS)
        for unit in sorted(rows):
            s = stats[unit]
            label = f'{unit} {PRECINCTS[unit]}'
            w.writerow([COUNTY, label, 'Registered Voters', '', '', '', s.get('rv'), '', '', '', ''])
            w.writerow([COUNTY, label, 'Ballots Cast', '', '', ''] + [s['bc'].get(c) for c in COLS])
            w.writerow([COUNTY, label, 'Ballots Cast - Blank', '', '', ''] + [s['blank'].get(c) for c in COLS])
            n += 3
            for (o, d, p, c), v in rows[unit].items():
                w.writerow([COUNTY, label, o, d, p, c, *v])
                n += 1
                if (unit, o, d) in last_of and last_of[(unit, o, d)] == (p, c):
                    for kind, nm in (('over', 'Over Votes'), ('under', 'Under Votes')):
                        orow = extras[(unit, o, d)].get(kind)
                        if orow is not None:
                            w.writerow([COUNTY, label, o, d, '', nm, *[orow[c_] for c_ in COLS]])
                            n += 1
    print(f'wrote {n} rows for {len(rows)} precincts to {OUT}')
    for e in errors[:60]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
