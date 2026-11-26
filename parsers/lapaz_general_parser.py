#!/usr/bin/env python3
"""Parse La Paz County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/LaPazCo-Bo26111613340.pdf,
a scan (no text layer) of the Clarity "Final Summary Report" (countywide, PDF
pages 14-21) and "Precinct Summary Report" (11 precincts, pages 22-105).

The pages are OCR'd with tesseract in several variants (resolution / page
segmentation mode); the variant texts are cached under OCR_DIR. Every cell is
then chosen by voting across variants and checked against the report's own
identities, which also localise and repair single misread digits:

* each row: TOTAL = Election Day + Early Voting + Provisional;
* each column: candidate rows + Write-In Totals = Total Votes Cast;
* each column: Total Votes Cast + Overvotes + Undervotes = Contest Totals;
* precinct sums = the countywide Final Summary Report;
* Ballots Cast - Total = Contest Totals of a vote-for-1 contest.

Cells that cannot be settled are reported as errors. Run from the repo root:
``python3 parsers/lapaz_general_parser.py`` (OCR takes a few minutes the first
time). Writes 2026/counties/20261103__az__general__la_paz__precinct.csv.
"""

import csv
import difflib
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(__file__))
from general_clarity_parser import flip_name, normalize_office, titlecase  # noqa: E402

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/LaPazCo-Bo26111613340.pdf')
OCR_DIR = os.environ.get('LAPAZ_OCR_DIR', os.path.expanduser('~/.cache/openelections-az/lapaz'))
OUT = '2026/counties/20261103__az__general__la_paz__precinct.csv'
COUNTY = 'La Paz'
VARIANTS = {'v1': ('300', '6'), 'v2': ('400', '6'), 'v3': ('300', '4'), 'v4': ('250', '6')}
SUMMARY_PAGES = range(14, 22)
PRECINCT_PAGES = range(22, 106)
COLS = ['total', 'election_day', 'early_voting', 'provisional']


# --- OCR ---------------------------------------------------------------------

def ocr_page(args):
    var, n = args
    dpi, psm = VARIANTS[var]
    base = os.path.join(OCR_DIR, var, f'pg{n:03d}')
    if os.path.exists(base + '.txt'):
        return
    subprocess.run(['pdftoppm', '-r', dpi, '-gray', '-f', str(n), '-l', str(n),
                    '-singlefile', PDF, base], check=True)
    txt = subprocess.run(['tesseract', base + '.pgm', '-', '--psm', psm,
                          '-c', 'preserve_interword_spaces=1'],
                         capture_output=True, text=True).stdout
    open(base + '.txt', 'w').write(txt)
    os.remove(base + '.pgm')


def run_ocr():
    jobs = []
    for var in VARIANTS:
        os.makedirs(os.path.join(OCR_DIR, var), exist_ok=True)
        jobs += [(var, n) for n in list(SUMMARY_PAGES) + list(PRECINCT_PAGES)]
    with ProcessPoolExecutor() as ex:
        list(ex.map(ocr_page, jobs))


# --- reading one OCR variant -------------------------------------------------

CONFUSE = str.maketrans({'S': '5', '§': '5', '$': '5', 'O': '0', 'o': '0', 'D': '0',
                         'l': '1', 'I': '1', '|': '1', '!': '1', 'B': '8', 'Z': '2',
                         'G': '6', 'g': '9', 'q': '9', 'T': '7'})


def to_cell(tok):
    """OCR token -> int or None."""
    t = tok.strip().rstrip('.,;:')
    if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+', t):
        return int(t.replace(',', ''))
    t2 = t.translate(CONFUSE)
    if re.fullmatch(r'\d{1,3}(,\d{3})*|\d+', t2) and sum(c.isdigit() for c in t) >= len(t) / 2:
        return int(t2.replace(',', ''))
    return None


KINDS = [('Write-In Totals', 'wi_total'), ('Write-In:', 'wi_named'), ('Not Assigned', 'not_assigned'),
         ('Total Votes Cast', 'total_votes'), ('Overvotes', 'over'), ('Undervotes', 'under'),
         ('Contest Totals', 'contest_total')]


def row_kind(label):
    low = label.lower()
    if re.match(r'^write[-\s]?\w{1,2}\s?:', low):
        return 'wi_named'
    for key, kind in KINDS:
        if kind == 'wi_named':
            continue
        k = key.lower()
        head = low[:len(k)]
        if difflib.SequenceMatcher(None, head, k).ratio() >= 0.8:
            return kind
    return 'cand'


VOTEFOR = re.compile(r'^V\w{2,4}e? F\w{2} (\d)')
SKIP = re.compile(r'^(Precinct Summary|Final Summary|General Election|November 3|Election Summary|'
                  r'TOTAL\b|Day\b|Election\b|Etection\b|OFFICIAL|Statement of Votes)')


def read_page(text):
    """-> (unit, [block]) where block = {'title', 'vote_for', 'rows': [(kind, label, cells)]};
    the Statistics block has title 'Statistics'."""
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    unit = None
    blocks, cur = [], None
    for i, l in enumerate(lines):
        s = l.strip()
        if re.match(r'^(Precinct Summary|Election Summary) - ', s):
            continue
        m = re.match(r'^(\d{3}) (\S.*)$', s)
        if m and unit is None and i < 6:
            unit = (m.group(1), m.group(2).strip())
            continue
        if i + 1 < len(lines) and VOTEFOR.match(lines[i + 1].strip()):
            cur = {'title': re.sub(r'\s+', ' ', s).strip(' ,.;|_').replace('Schoo!', 'School'), 'vote_for': int(VOTEFOR.match(lines[i + 1].strip()).group(1)),
                   'rows': []}
            blocks.append(cur)
            continue
        if VOTEFOR.match(s):
            continue
        if re.match(r'^Stat(?!e\b)', s):
            cur = {'title': 'Statistics', 'vote_for': 0, 'rows': []}
            blocks.append(cur)
            continue
        if cur is None or SKIP.match(s):
            continue
        toks = s.split()
        if cur['title'] == 'Statistics':
            if re.match(r'^(Registered|Ballots|Voter)', s):
                nums = [to_cell(t) for t in toks[-4:]] if s.startswith('Ballots') else \
                    [to_cell(toks[-1])]
                label = re.sub(r'\s+', ' ', s)
                cur['rows'].append(('stat', label, nums))
            continue
        # the last four tokens are the numeric cells
        k = 4
        label = ' '.join(toks[:-k]) if len(toks) > k else ' '.join(toks)
        cells = [to_cell(t) for t in toks[-k:]] if len(toks) > k else [None] * 4
        cur['rows'].append((row_kind(label), label, cells))
    return unit, blocks



# --- merging variants and repairing cells --------------------------------------

def merge_blocks(variant_blocks):
    """variant_blocks: [blocks per variant] with equal row-kind sequences -> block with
    per-cell read lists."""
    base = variant_blocks[0]
    out = []
    for bi, b in enumerate(base):
        rows = []
        for ri, (kind, label, cells) in enumerate(b['rows']):
            reads = [[] for _ in cells]
            labels = []
            for vb in variant_blocks:
                r = vb[bi]['rows'][ri]
                labels.append(r[1])
                for ci, c in enumerate(r[2]):
                    if c is not None:
                        reads[ci].append(c)
            rows.append({'kind': kind, 'label': Counter(labels).most_common(1)[0][0],
                         'reads': reads})
        out.append({'title': b['title'], 'vote_for': b['vote_for'], 'rows': rows})
    return out


def page_blocks(n):
    pages = []
    for v in VARIANTS:
        with open(os.path.join(OCR_DIR, v, f'pg{n:03d}.txt')) as f:
            pages.append(read_page(f.read()))
    sig = lambda p: tuple((b['title'][:12], tuple(r[0] for r in b['rows'])) for b in p[1])
    common, _ = Counter(sig(p) for p in pages).most_common(1)[0]
    use = [p for p in pages if sig(p) == common]
    unit = Counter(p[0] for p in use).most_common(1)[0][0]
    return unit, merge_blocks([p[1] for p in use]), len(use)


def constraints(block, expected_ct):
    """-> list of constraints; each is (cells, target) meaning sum(coef*cell)=0 form:
    ([(row, col, coef)...]). Identity: sum(coef * value) == 0."""
    rows = block['rows']
    kinds = [r['kind'] for r in rows]
    cons = []
    for ri, r in enumerate(rows):
        if len(r['reads']) == 4 and r['kind'] != 'stat' or r['kind'] == 'stat' and len(r['reads']) == 4:
            cons.append([(ri, 0, 1), (ri, 1, -1), (ri, 2, -1), (ri, 3, -1)])
    if block['title'] == 'Statistics':
        return cons
    tv = kinds.index('total_votes') if 'total_votes' in kinds else None
    ov = kinds.index('over') if 'over' in kinds else None
    uv = kinds.index('under') if 'under' in kinds else None
    ct = kinds.index('contest_total') if 'contest_total' in kinds else None
    cand = [i for i, k in enumerate(kinds) if k in ('cand', 'wi_total')]
    named = [i for i, k in enumerate(kinds) if k == 'wi_named']
    wt = kinds.index('wi_total') if 'wi_total' in kinds else None
    for c in range(4):
        if tv is not None:
            cons.append([(i, c, 1) for i in cand] + [(tv, c, -1)])
        if None not in (tv, ov, uv, ct):
            cons.append([(tv, c, 1), (ov, c, 1), (uv, c, 1), (ct, c, -1)])
        if named and wt is not None:
            cons.append([(i, c, 1) for i in named] + [(wt, c, -1)])
    return cons


def resolve_block(block, ct_expected, notes):
    """Choose each cell's value; ct_expected: contest-total row cells (or None)."""
    rows = block['rows']
    vals = {}
    for ri, r in enumerate(rows):
        for ci, rd in enumerate(r['reads']):
            vals[(ri, ci)] = Counter(rd).most_common(1)[0][0] if rd else None
    cons = constraints(block, ct_expected)
    ct = next((i for i, r in enumerate(rows) if r['kind'] == 'contest_total'), None)
    fixed = {}
    if ct is not None and ct_expected is not None:
        # Contest Totals normally equal vote-for x Ballots Cast; used only as one more
        # reading of the cell (it can legitimately differ by a ballot or two)
        for c in range(4):
            rows[ct]['reads'][c] = rows[ct]['reads'][c] + [ct_expected[c]]

    def broken(v):
        out = []
        for con in cons:
            cells = [(ri, ci) for ri, ci, _ in con]
            if any(v.get(k) is None for k in cells):
                out.append(con)
                continue
            if sum(co * v[(ri, ci)] for ri, ci, co in con) != 0:
                out.append(con)
        return out

    def options(cell, v):
        opts = set(rows[cell[0]]['reads'][cell[1]])
        for con in cons:
            for ri, ci, co in con:
                if (ri, ci) == cell:
                    others = [(a, b, c2) for a, b, c2 in con if (a, b) != cell]
                    if all(v.get((a, b)) is not None for a, b, _ in others):
                        tot = -sum(c2 * v[(a, b)] for a, b, c2 in others)
                        if tot % co == 0 and tot // co >= 0:
                            opts.add(tot // co)
        return opts

    cur = broken(vals)
    for _ in range(40):
        if not cur:
            break
        best = None
        cells = {(ri, ci) for con in cur for ri, ci, _ in con if (ri, ci) not in fixed}
        for cell in sorted(cells):
            old = vals.get(cell)
            for o in options(cell, vals):
                if o == old:
                    continue
                vals[cell] = o
                nb = len(broken(vals))
                support = rows[cell[0]]['reads'][cell[1]].count(o)
                key = (nb, -support)
                if best is None or key < best[0]:
                    best = (key, cell, o)
            vals[cell] = old
        if best is None or best[0][0] >= len(cur):
            break
        _, cell, o = best
        notes.append((block['title'], rows[cell[0]]['label'], COLS[cell[1]], vals[cell], o))
        vals[cell] = o
        cur = broken(vals)
    return vals, cur


# --- assembling ------------------------------------------------------------------

def clusters(strings, need_same_digits=False, cutoff=0.85):
    """string -> canonical spelling (most common member of its cluster)."""
    counts = Counter(strings)
    reps = []
    mapping = {}
    for s, _ in counts.most_common():
        for r in reps:
            if need_same_digits and re.sub(r'\D', '', r) != re.sub(r'\D', '', s):
                continue
            if difflib.SequenceMatcher(None, r.lower(), s.lower()).ratio() >= cutoff:
                mapping[s] = r
                break
        else:
            reps.append(s)
            mapping[s] = s
    return mapping


def sched_stats(block):
    """-> dict with rv, bc[4], blank[4] from a resolved Statistics block."""
    return block


def gather(errors, notes):
    """-> data[unit] = {'stats': {...}, 'blocks': [(title, vote_for, rows)]} for 'COUNTY' and
    each precinct; every cell repaired and checked."""
    data = {}
    for n in list(SUMMARY_PAGES) + list(PRECINCT_PAGES):
        unit, blocks, nuse = page_blocks(n)
        key = unit[0] if unit else 'COUNTY'
        d = data.setdefault(key, {'stats': None, 'blocks': []})
        # statistics first so that Contest Totals can be tied to Ballots Cast
        blocks = sorted(blocks, key=lambda b: b['title'] != 'Statistics')
        for b in blocks:
            nts = []
            if b['title'] == 'Statistics':
                rows = {r['kind'] + r['label'][:14]: r for r in b['rows']}
                vals, bad = resolve_block(b, None, nts)
                bc = next(i for i, r in enumerate(b['rows']) if r['label'].startswith('Ballots Cast - T')
                          or r['label'].startswith('Ballots Cast -T'))
                blank = next(i for i, r in enumerate(b['rows']) if 'Blank' in r['label'])
                rv = next(i for i, r in enumerate(b['rows']) if r['label'].startswith('Registered'))
                d['stats'] = {'bc': [vals[(bc, c)] for c in range(4)],
                              'blank': [vals[(blank, c)] for c in range(4)],
                              'rv': vals[(rv, 0)]}
                if bad:
                    errors.append(f'{key} page {n}: statistics unresolved')
            else:
                ct_exp = [b['vote_for'] * x for x in d['stats']['bc']] if d['stats'] and key != 'COUNTY' else None
                vals, bad = resolve_block(b, ct_exp, nts)
                if bad:
                    errors.append(f'{key} page {n} {b["title"]}: {len(bad)} unresolved identities')
                d['blocks'].append((b['title'], b['vote_for'],
                                    [(r['kind'], r['label'], [vals[(ri, c)] for c in range(4)])
                                     for ri, r in enumerate(b['rows'])]))
            for t in nts:
                notes.append((key, n) + t)
    return data


def precinct_names():
    names = defaultdict(Counter)
    for n in PRECINCT_PAGES:
        unit, _, _ = page_blocks(n)
        if unit:
            names[unit[0]][unit[1]] += 1
    return {k: v.most_common(1)[0][0] for k, v in names.items()}


def office_of(title):
    t = {'Superior Court Clerk': 'Clerk of the Superior Court',
         'Superior Court Judge': 'Judge of the Superior Court',
         'School Superintendent': 'County School Superintendent'}.get(title)
    if t:
        return t, ''
    m = re.fullmatch(r'RETAIN JUSTICE (.+)', title)
    if m:
        from general_clarity_parser import judge_name
        return 'Judicial Retention', judge_name(m.group(1))
    if re.search(r'School|Unified|Elementary', title, re.I):
        return 'Board Member', re.sub(r'(?i)\bschoo[l!1]\b', 'School', title)
    return normalize_office(title)


def clean_label(label):
    from general_clarity_parser import clean_party_name
    return clean_party_name(label, {'party_prefix': True})


def main():
    errors, notes = [], []
    data = gather(errors, notes)
    names = precinct_names()
    # canonical contest titles and candidate labels
    allblocks = [(u, b) for u, d in data.items() for b in d['blocks']]
    tmap = clusters([b[0] for _, b in allblocks], need_same_digits=True, cutoff=0.88)
    lmap = {}
    cand_labels = defaultdict(list)
    for u, (title, vf, rows) in allblocks:
        for kind, label, _ in rows:
            if kind == 'cand':
                cand_labels[tmap[title]].append(label)
    for t, labs in cand_labels.items():
        lmap[t] = clusters(labs, cutoff=0.8)

    results = defaultdict(dict)       # unit -> (title, label) -> cells ; title canonical
    order = []
    for u, d in data.items():
        for title, vf, rows in d['blocks']:
            t = tmap[title]
            if t not in order:
                order.append(t)
            for kind, label, cells in rows:
                if kind == 'cand':
                    results[u][(t, lmap[t][label])] = cells
                elif kind == 'wi_total':
                    results[u][(t, 'Write-In Totals')] = cells
                elif kind in ('over', 'under'):
                    results[u][(t, 'Over Votes' if kind == 'over' else 'Under Votes')] = cells
    # precinct sums vs the countywide Final Summary Report
    pre = [u for u in data if u != 'COUNTY']
    for key, cells in results['COUNTY'].items():
        tot = [sum(results[u][key][c] for u in pre if key in results[u]) for c in range(4)]
        if tot != cells:
            errors.append(f'countywide mismatch {key}: precincts {tot} != summary {cells}')
    for what in ('rv',):
        s = sum(data[u]['stats'][what] for u in pre)
        if s != data['COUNTY']['stats'][what]:
            errors.append(f'{what}: precincts {s} != summary {data["COUNTY"]["stats"][what]}')
    for what in ('bc', 'blank'):
        for c in range(4):
            s = sum(data[u]['stats'][what][c] for u in pre)
            if s != data['COUNTY']['stats'][what][c]:
                errors.append(f'{what}[{c}]: precincts {s} != summary {data["COUNTY"]["stats"][what][c]}')

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    n = 0
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes',
                    'election_day', 'early_voting', 'provisional'])
        for u in sorted(pre):
            st = data[u]['stats']
            label = f'{u} {names[u]}'
            w.writerow([COUNTY, label, 'Registered Voters', '', '', '', st['rv'], '', '', ''])
            w.writerow([COUNTY, label, 'Ballots Cast', '', '', '', *st['bc']])
            w.writerow([COUNTY, label, 'Ballots Cast - Blank', '', '', '', *st['blank']])
            n += 3
            for t in order:
                office, district = office_of(t)
                for (tt, lab), cells in results[u].items():
                    if tt != t:
                        continue
                    if lab in ('Over Votes', 'Under Votes'):
                        party, cand = '', lab
                    else:
                        party, cand = ('', 'Write-in') if lab == 'Write-In Totals' else clean_label(lab)
                    w.writerow([COUNTY, label, office, district, party, cand, *cells])
                    n += 1
    print(f'wrote {n} rows for {len(pre)} precincts to {OUT}')
    print(f'{len(notes)} OCR cells repaired from identities', file=sys.stderr)
    for e in errors[:60]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    if not os.path.isdir(os.path.join(OCR_DIR, 'v1')) or len(os.listdir(os.path.join(OCR_DIR, 'v1'))) < 92:
        run_ocr()
    main()
