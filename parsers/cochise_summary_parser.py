#!/usr/bin/env python3
"""Parse the countywide Summary Results Report in Cochise County's 2026 general canvass.

Source: ~/code/openelections-sources-az/2026/general/Cochise GE Canvass.pdf, a 948-page scan
(no text layer). PDF pages 51-70 are the "Cumulative Final Official Report / Summary
Results Report" (Clarity): a Statistics block, then one block per contest with TOTAL,
VOTE %, Election Day, Early Voting and Provisional columns.

Pages are OCR'd with tesseract in several variants (cochise_ocr.py: resolution, page
segmentation, dotted underlines removed or not). Words are placed on a fixed column grid,
rows are matched across variants by position, each cell is chosen by vote, and cells are
repaired from the report's own identities (La Paz's solver, lapaz_general_parser.py):

* each row: TOTAL = Election Day + Early Voting + Provisional;
* each column: candidates + Write-In Totals = Total Votes Cast;
* each column: Total Votes Cast + Overvotes + Undervotes = Contest Totals;
* each column: named write-ins + Not Assigned = Write-In Totals.

Candidate names are checked against the other 2026 general files. Writes
2026/counties/20261103__az__general__cochise__county.csv. Run from the repo root:
``python3 parsers/cochise_summary_parser.py``.
"""
import csv
import difflib
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402
import cochise_ocr as co  # noqa: E402
from general_clarity_parser import GOV, clean_party_name, normalize_office  # noqa: E402
from lapaz_general_parser import VOTEFOR, constraints, resolve_block, row_kind, to_cell  # noqa: E402

PAGES = range(51, 71)
OUT = '2026/counties/20261103__az__general__cochise__county.csv'
COUNTY = 'Cochise'
# right edges (300-dpi pixels) of the number columns
CONTEST_COLS = {'total': 830, 'pct': 996, 'election_day': 1160, 'early_voting': 1330, 'provisional': 1500}
STAT_COLS = {'total': 829, 'election_day': 994, 'early_voting': 1162, 'provisional': 1328}
COLS = ['total', 'election_day', 'early_voting', 'provisional']
LABEL_MAX_X = 640
HEADER_RE = re.compile(r'^(TOTAL|Election Day|Early Voting|Provisional|VOTE)\b')
SKIP_RE = re.compile(r'^(Cochise County|General Election|November|Election Summary|Cumulative|Summary Results|OFFICIAL|2026-)', re.I)


def words(var, n):
    dpi = co.VARIANTS[var][0]
    k = 300 / dpi
    out = []
    path = os.path.join(co.CACHE, var, f'pg{n:03d}.tsv')
    for ln in open(path).read().splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 12 or f[0] != '5' or not f[11].strip():
            continue
        x, y, w, h = (int(f[i]) * k for i in (6, 7, 8, 9))
        out.append((x, x + w, y + h / 2, f[11].strip()))
    return out


def lines_of(var, n):
    ws = sorted(words(var, n), key=lambda w: w[2])
    lines = []
    for w in ws:
        if lines and abs(w[2] - lines[-1]['y']) < 16:
            L = lines[-1]
            L['ws'].append(w)
            L['y'] = sum(x[2] for x in L['ws']) / len(L['ws'])
        else:
            lines.append({'y': w[2], 'ws': [w]})
    for L in lines:
        L['ws'].sort()
        L['label'] = ' '.join(w[3] for w in L['ws'] if w[0] < LABEL_MAX_X)
        L['nums'] = [w for w in L['ws'] if w[0] >= LABEL_MAX_X]
    return lines


def assign_cells(nums, cols):
    """-> {col: value or None}"""
    cells = {c: None for c in cols}
    for x0, x1, _, t in nums:
        c = min(cols, key=lambda k: abs(cols[k] - x1))
        if abs(cols[c] - x1) > 45 or t.endswith('%'):
            continue
        v = to_cell(t)
        if v is not None and cells[c] is None:
            cells[c] = v
    return cells


def page_events(n):
    """-> list of events in page order, merged across OCR variants."""
    allv = {v: lines_of(v, n) for v in co.VARIANTS}
    ref = [L['y'] for L in allv['a'] if L['y'] > 250]
    for v, ls in allv.items():          # remove each variant's vertical offset against variant a
        diffs = sorted(L['y'] - min(ref, key=lambda r: abs(r - L['y'])) for L in ls
                       if L['y'] > 250 and ref and abs(L['y'] - min(ref, key=lambda r: abs(r - L['y']))) < 30)
        off = diffs[len(diffs) // 2] if diffs else 0
        for L in ls:
            L['y'] -= off
    items = sorted(((L['y'], v, L) for v, ls in allv.items() for L in ls if L['y'] > 250), key=lambda t: t[0])
    groups = []
    for y, v, L in items:
        if groups and y - groups[-1]['y'] < 24 and v not in groups[-1]['v']:
            g = groups[-1]
            g['v'][v] = L
            g['y'] = sum(x['y'] for x in g['v'].values()) / len(g['v'])
        else:
            groups.append({'y': y, 'v': {v: L}})
    merged = []
    for g in groups:                    # one row split in two groups (disjoint variants, close together)
        if merged and g['y'] - merged[-1]['y'] < 32 and not set(g['v']) & set(merged[-1]['v']):
            m = merged[-1]
            m['v'].update(g['v'])
            m['y'] = sum(x['y'] for x in m['v'].values()) / len(m['v'])
        else:
            merged.append(g)
    need = 3
    groups = [g for g in merged if len(g['v']) >= need]
    events = []
    for g in groups:
        labels = [L['label'] for L in g['v'].values()]
        lab = max(labels, key=lambda a: sum(difflib.SequenceMatcher(None, a, b).ratio() for b in labels))
        events.append({'y': g['y'], 'label': lab, 'labels': labels, 'v': g['v']})
    return events


def kind_of(ev):
    ks = Counter(row_kind(l) for l in ev['labels'])
    for k, c in ks.most_common():
        if k != 'cand' and c >= 2:
            return k
    return 'cand'


INT_RE = re.compile(r'^\d{1,3}(?:,\d{3})*$|^\d+$')


def row_ints(text):
    """integer tokens of a whole-row OCR read (percentages have a '.' or '%')"""
    return [int(t.rstrip('.').replace(',', '')) for t in text.split() if INT_RE.match(t.rstrip('.'))]


def clean_title(t):
    t = re.sub(r'\s+', ' ', t).strip(' ,.;|_')
    t = re.sub(r'^Justice o\w* t\w* Peace', 'Justice of the Peace', t)
    t = re.sub(r'(Prec\. )[Zz]$', r'\g<1>2', t)
    t = re.sub(r'(Prec\. )[Il|]$', r'\g<1>1', t)
    return t.replace('Mescal!', 'Mescal').replace('Dist!', 'Dist')


def row_label(text):
    toks = text.split()
    out = []
    for t in toks:
        if re.search(r'\d', t) and re.fullmatch(r'[\d,.%\-]+', t):
            break
        out.append(t)
    return ' '.join(out)


def band_events(n):
    ev = []
    for b in cb.load(n):
        text = b['row'][0].replace('\n', ' ')
        labs = [l for l in b['label'] if l.strip()] + [row_label(text)]
        lab = max(labs, key=lambda a: sum(difflib.SequenceMatcher(None, a, o).ratio() for o in labs)) if labs else ''
        rl = row_label(text)
        if len(rl) > len(lab) + 3 and rl.lower().startswith(lab.lower()[:max(len(lab) - 3, 1)]):
            lab = rl                    # long titles are cut off by the label-only crop
        ev.append({'y': (b['y0'] + b['y1']) / 2, 'label': lab.strip(), 'labels': labs, 'text': text,
                   'texts': [t.replace('\n', ' ') for t in b['row']], 'cells': b['cells']})
    return ev


def contest_reads(e, stat=False):
    names = ['s_total', 's_ed', 's_ev', 's_prov'] if stat else ['total', 'ed', 'ev', 'prov']
    ints = row_ints(e['text'])
    if stat and e['label'].startswith('Registered'):
        ints = ints[-1:]
        names = names[:1]
    reads = [[] for _ in names]
    for txt in e.get('texts', [e['text']]):
        ti = row_ints(txt)
        if stat and e['label'].startswith('Registered'):
            ti = ti[-1:]
        if len(ti) == len(names):
            for j, v in enumerate(ti):
                reads[j] += [v, v]
    for j, nm in enumerate(names):
        for t in e['cells'][nm]:
            v = to_cell(t) if t else None
            if v is not None:
                reads[j].append(v)
    return reads


def read_all(errors):
    blocks, cur = [], None
    for n in PAGES:
        evs = band_events(n)
        for i, e in enumerate(evs):
            lab = e['label']
            if VOTEFOR.match(lab.strip()):
                continue
            nxt = evs[i + 1] if i + 1 < len(evs) else None
            if nxt is not None and VOTEFOR.match(nxt['label'].strip()):
                m = VOTEFOR.match(nxt['label'].strip())
                full = re.sub(r'\s+', ' ', e['text']).strip(' ,.;|_')
                title = full if difflib.SequenceMatcher(None, full[:len(lab)].lower(), lab.lower()).ratio() > 0.8 else lab
                cur = {'title': clean_title(title), 'vote_for': int(m.group(1)),
                       'rows': [], 'page': n}
                blocks.append(cur)
                continue
            if re.match(r'^Stat(?!e\b)', lab):
                cur = {'title': 'Statistics', 'vote_for': 0, 'rows': [], 'page': n}
                blocks.append(cur)
                continue
            if cur is None or SKIP_RE.match(lab) or HEADER_RE.match(lab) or re.match(r'^TOTAL\b', e['text']):
                continue
            if re.match(r'^(Precincts?|Election Day Precincts|Absentee|Voter)', lab, re.I):
                continue
            if cur['title'] == 'Statistics':
                if re.match(r'^(Registered|Ballots)', lab):
                    cur['rows'].append({'kind': 'stat', 'label': lab, 'reads': contest_reads(e, True)})
                continue
            if not any(e['cells'][k][0] or e['cells'][k][1] for k in ('total', 'ed', 'ev', 'prov')) \
                    and not row_ints(e['text']):
                continue
            cur['rows'].append({'kind': 'cand', 'label': lab, 'reads': contest_reads(e), 'page': n})
    for b in blocks:
        if b['title'] != 'Statistics':
            assign_kinds(b, errors)
    return blocks


STRUCT = re.compile(r'^\W*(Not\s*Ass|Overv|Underv|Contest|Total\s*Votes|Write)', re.I)


def assign_kinds(b, errors):
    rows = b['rows']
    ends = [i for i, r in enumerate(rows) if re.match(r'^\W*Contest\s*Tot', r['label'], re.I) or row_kind(r['label']) == 'contest_total']
    if ends and ends[-1] < len(rows) - 1:
        del rows[ends[-1] + 1:]          # footer / next-block debris after the last Contest Totals row
    if len(rows) < 5:
        errors.append(f'p{b["page"]} {b["title"]}: only {len(rows)} rows')
        return
    for r, k in zip(rows[-4:], ('total_votes', 'over', 'under', 'contest_total')):
        r['kind'] = k
    for r in rows[:-4]:
        r['kind'] = 'cand'
    i = len(rows) - 5
    if re.match(r'^Not\s*A', rows[i]['label'], re.I) or row_kind(rows[i]['label']) == 'not_assigned':
        rows[i]['kind'] = 'not_assigned'
        i -= 1
        if row_kind(rows[i]['label']) == 'wi_total' or re.match(r'^Wri\w*[- ]?\w*\s+Tot', rows[i]['label'], re.I):
            rows[i]['kind'] = 'wi_total'
            i -= 1
        else:
            errors.append(f'p{b["page"]} {b["title"]}: no Write-In Totals row before Not Assigned')
    # named write-ins are listed among the candidates in order of votes, so they can sit anywhere above Write-In Totals
    for r in rows[:-4]:
        if r['kind'] == 'cand' and re.match(r'^\W*\w?Wri\w*[- ]*\w*\s*:', r['label'], re.I):
            r['kind'] = 'wi_named'


# --- output ------------------------------------------------------------------

LOCAL_TITLES = {
    'City of Tombstone Council Member W4': ('Councilmember', 'City of Tombstone Ward 4'),
    'Town of Huachuca City Council Member': ('Councilmember', 'Town of Huachuca City'),
    'City of Sierra Vista Council Member': ('Councilmember', 'City of Sierra Vista'),
    'City of Sierra Vista Mayor': ('Mayor', 'City of Sierra Vista'),
    'Town of Huachuca City Mayor': ('Mayor', 'Town of Huachuca City'),
    'Sierra Vista General Plan Question 408': ('Proposition 408', 'City of Sierra Vista'),
    'N. Cochise County Hosp. Dist. Question 409': ('Proposition 409', 'Northern Cochise Community Hospital District'),
    'Bisbee USD No.2 10% M&O Budget Override': ('M&O Budget Override', 'Bisbee Unified School District No. 2'),
    'Palominas ESD49 10% M&O Budget Override': ('M&O Budget Override', 'Palominas Elementary School District No. 49'),
    'St. David USD21 10% M&O Budget Override': ('M&O Budget Override', 'St. David Unified School District No. 21'),
    'Board Member San Simon USD 18': ('Board Member', 'San Simon Unified School District No. 18'),
    'Board Member Mescal J6 Fire District': ('Board Member', 'Mescal J6 Fire District'),
}


def map_title(title):
    t = re.sub(r'^Justice o\w* t\w* Peace', 'Justice of the Peace', title)
    if t in LOCAL_TITLES:
        return LOCAL_TITLES[t]
    m = re.fullmatch(r'U\.S\. Representative in Congress Dist (\d+)', t)
    if m:
        return 'U.S. House', m.group(1)
    m = re.fullmatch(r'City of Bisbee Proposition (\d+)', t)
    if m:
        return f'Proposition {m.group(1)}', 'City of Bisbee'
    office, district = normalize_office(t)
    return office, re.sub(r'^Prec\. (\d+)$', r'Precinct \1', district)


def known_names():
    """candidate names in the other counties' 2026 general files, for repairing OCR'd spellings"""
    names = set()
    for f in os.listdir('2026/counties'):
        if '__general__' in f and f.endswith('precinct.csv') and 'cochise' not in f:
            with open(os.path.join('2026/counties', f), newline='') as fh:
                for row in csv.DictReader(fh):
                    if row['party'] and row['candidate'] not in ('Write-in',):
                        names.add(row['candidate'])
    return names


def write_county_csv(resolved, notes):
    known = known_names()
    stats = next((b, v) for b, v in resolved if b['title'] == 'Statistics')
    sb, sv = stats
    srow = {r['label'][:9]: ri for ri, r in enumerate(sb['rows'])}
    ri_rv = next(i for i, r in enumerate(sb['rows']) if r['label'].startswith('Registered'))
    ri_bc = next(i for i, r in enumerate(sb['rows']) if 'Total' in r['label'] and r['label'].startswith('Ballots'))
    ri_bl = next(i for i, r in enumerate(sb['rows']) if 'Blank' in r['label'] or 'lank' in r['label'])
    rows = [(COUNTY, 'Registered Voters', '', '', '', sv[(ri_rv, 0)], '', '', ''),
            (COUNTY, 'Ballots Cast', '', '', '') + tuple(sv[(ri_bc, c)] for c in range(4)),
            (COUNTY, 'Ballots Cast - Blank', '', '', '') + tuple(sv[(ri_bl, c)] for c in range(4))]
    for b, v in resolved:
        if b['title'] == 'Statistics':
            continue
        office, district = map_title(b['title'])
        for ri, r in enumerate(b['rows']):
            cells = tuple(v[(ri, c)] for c in range(4))
            if r['kind'] == 'cand':
                if r['label'].strip().upper() in ('YES', 'NO'):
                    party, name = '', r['label'].strip().capitalize()
                else:
                    label = r['label'].replace('\u201c', '"').replace('\u201d', '"')
                    party, name = clean_party_name(label, {'party_prefix': True})
                    if '/' in label:        # governor ticket: only the governor candidate is named
                        name = GOV[label.split('/')[0].split()[-1].upper()]
                    if party and name not in known:
                        low = {k.lower(): k for k in known}
                        close = difflib.get_close_matches(name.lower(), list(low), 1, 0.88)
                        if close:
                            notes.append(('name', name, low[close[0]]))
                            name = low[close[0]]
            elif r['kind'] == 'wi_total':
                party, name = '', 'Write-in'
            elif r['kind'] == 'over':
                party, name = '', 'Over Votes'
            elif r['kind'] == 'under':
                party, name = '', 'Under Votes'
            else:
                continue
            rows.append((COUNTY, office, district, party, re.sub(r'\bLl\b', 'II', name)) + cells)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'office', 'district', 'party', 'candidate', 'votes',
                    'election_day', 'early_voting', 'provisional'])
        for r in rows:
            w.writerow(r)
    return len(rows)


def main():
    errors, notes = [], []
    if not os.path.isdir(os.path.join(co.CACHE, 'bands')) or len(os.listdir(os.path.join(co.CACHE, 'bands'))) < len(PAGES):
        cb.run(PAGES)
    blocks = read_all(errors)
    print(f'{len(blocks)} blocks', file=sys.stderr)
    resolved = []
    for b in blocks:
        vals, bad = resolve_block(b, None, notes)
        if bad:
            errors.append(f'p{b.get("page")} {b["title"]}: {len(bad)} unresolved identities')
        resolved.append((b, vals))
    return resolved, errors, notes


if __name__ == '__main__':
    resolved, errors, notes = main()
    n = write_county_csv(resolved, notes)
    print(f'wrote {n} rows to {OUT}')
    for x in notes:
        if x[0] == 'name':
            print(f'note: candidate name {x[1]!r} read as {x[2]!r}', file=sys.stderr)
    print(f'{len(notes)} notes (cell repairs and name fixes)', file=sys.stderr)
    for e in errors[:40]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)
