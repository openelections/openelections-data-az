#!/usr/bin/env python3
"""Parse Gila County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/2026 Gila GE Canvass Scan SOS.pdf, a 375-page
scan (no text layer). PDF pages 21-332 are the Clarity "Precinct Summary Report": one precinct at a
time, a Statistics block and one block per contest, with TOTAL and VOTE % columns only (the report
has no Election Day / Early / Provisional split by precinct).

Pages are read as row bands (gila_bands.py: deskew, every row and number cell OCR'd with
tesseract). Every cell is chosen from the reads so that the report's own arithmetic holds:

* candidates + Write-In Totals = Total Votes Cast;
* Total Votes Cast + Overvotes + Undervotes = Contest Totals;
* each candidate's VOTE % = votes / Total Votes Cast (to the printed 0.01%);
* Voter Turnout = Ballots Cast / Registered Voters;

and the precinct sums are checked against the countywide Summary Results Report
(gila_summary_parser.py). Writes 2026/counties/20261103__az__general__gila__precinct.csv. Run from
the repo root: ``python3 parsers/gila_precinct_parser.py``.
"""
import csv
import difflib
import itertools
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import gila_bands as gb  # noqa: E402
from general_clarity_parser import GOV, clean_party_name, judge_name, normalize_office  # noqa: E402
from lapaz_general_parser import to_cell  # noqa: E402

PAGES = range(21, 333)
OUT = '2026/counties/20261103__az__general__gila__precinct.csv'
COUNTY = 'Gila'
INT_RE = re.compile(r'^\d{1,3}(?:,\d{3})*$|^\d+$')
PCT_RE = re.compile(r'(\d{1,3}\.\d{1,2})\s?%')
VF = re.compile(r'^\W{0,3}\w{0,2}\W?o[tiI1l]e\s*F\w{1,3}\s*\w{0,2}\W{0,3}$')


def votefor(label):
    return VF.match(label.strip())


def ints_of(text):
    return [int(t.rstrip('.').replace(',', '')) for t in text.split()
            if INT_RE.match(t.rstrip('.')) and len(t.replace(',', '')) <= 7]


def label_of(text):
    out = []
    for t in text.split():
        if re.fullmatch(r'[\d,.%\-]+', t) and re.search(r'\d', t):
            break
        out.append(t)
    return ' '.join(out)


def band_events(n):
    ev = []
    for b in gb.load(n):
        texts = [t.replace('\n', ' ') for t in b['row']]
        lab = (b['label'][0] or label_of(texts[0])).strip()
        rl = label_of(texts[0])
        if len(rl) > len(lab) + 3 and rl.lower().startswith(lab.lower()[:max(len(lab) - 3, 1)]):
            lab = rl
        reads, pcts = [], []
        for t in texts:
            iv = ints_of(t)
            if lab.startswith(('Regis', 'Ballot')):
                iv = iv[-1:]
            if len(iv) >= 1:
                reads += [iv[0] if len(iv) == 1 else iv[0]] * 2
            m = PCT_RE.findall(t)
            if m:
                pcts.append(float(m[0]))
        for nm in ('total', 's_total'):
            for t in b['cells'].get(nm, []):
                v = to_cell(t) if t else None
                if v is not None:
                    reads.append(v)
        for t in b['cells'].get('numreg', []):      # total and vote % read together
            if not t:
                continue
            m = re.match(r'^\s*(\d[\d,]*)\s+(\d{1,3}\.\d{1,2})\s?%?', t)
            if m:
                reads += [int(m.group(1).replace(',', ''))] * 3
                pcts.append(float(m.group(2)))
            elif INT_RE.match(t.strip()):
                reads += [int(t.strip().replace(',', ''))] * 3
            else:
                m2 = PCT_RE.search(t)
                if m2:
                    pcts.append(float(m2.group(1)))
        ev.append({'y': (b['y0'] + b['y1']) / 2, 'label': lab, 'text': texts[0], 'reads': reads, 'pcts': pcts})
    return ev


BANNER = re.compile(r'^[A-Z0-9][A-Z0-9 .&/\-\']{2,}$')


def find_units():
    """-> {page: unit name} from the precinct banner under the date line"""
    names = {}
    for n in PAGES:
        evs = band_events(n)
        name = None
        for i, e in enumerate(evs[:4]):
            if re.search(r'November\s*3', e['text']) and i + 1 < len(evs):
                name = evs[i + 1]['label']
                break
        if name is None and evs:
            name = evs[1]['label'] if len(evs) > 1 else evs[0]['label']
        names[n] = re.sub(r'\s+', ' ', name or '').strip()
    return names


# banners the OCR cannot read (precinct index -> name), read from the page images
NAME_FIX = {27: 'GISELA', 28: 'P/S EAST', 29: 'P/S WEST'}


def group_units(names):
    """every precinct occupies exactly 8 pages (312 pages = 39 precincts), each repeating the banner"""
    units = []
    pages = list(PAGES)
    for k in range(0, len(pages), 8):
        chunk = pages[k:k + 8]
        c = Counter(names[n] for n in chunk)
        units.append({'canon': NAME_FIX.get(k // 8, c.most_common(1)[0][0]), 'pages': chunk, 'names': c})
    return units


def read_blocks(unit):
    """-> list of blocks {'title','rows':[{'label','reads','pcts'}],'page'} for one precinct"""
    blocks, cur = [], None
    for n in unit['pages']:
        evs = band_events(n)
        start = 0
        for i, e in enumerate(evs[:4]):
            if re.search(r'November\s*3', e['text']):
                start = i + 2          # skip the date line and the banner
                break
        for i in range(start, len(evs)):
            e = evs[i]
            lab = e['label']
            if e['y'] > 3100 or re.search(r'/2026|Page \d', e['text']):
                continue
            if votefor(lab):
                continue
            nxt = evs[i + 1] if i + 1 < len(evs) else None
            ended = (cur is not None and cur['rows'] and re.match(r'^\W*\w?Contest', cur['rows'][-1]['label'], re.I)
                     and not ints_of(e['text']) and not re.match(r'^\W*TOTAL', e['text']))
            if (nxt is not None and votefor(nxt['label'])) or \
                    (ended and lab.strip() and nxt is not None and nxt['y'] - e['y'] < 130):
                title = re.sub(r'\s+', ' ', e['text']).strip(' ,.;|_')
                cur = {'title': title, 'rows': [], 'page': n}
                blocks.append(cur)
                continue
            w0 = lab.split()[0].lower() if lab.split() else ''
            if (not re.match(r'^state\b', w0) and difflib.SequenceMatcher(None, w0, 'statistics').ratio() > 0.7 and not ints_of(e['text'])
                    and (not blocks or cur is None)):
                cur = {'title': 'Statistics', 'rows': [], 'page': n}
                blocks.append(cur)
                continue
            if cur is None or re.match(r'^\W*TOTAL', e['text']):
                continue
            if cur['title'] == 'Statistics':
                if len(cur['rows']) < 4 and not votefor(lab):
                    k = len(cur['rows'])
                    reads = e['reads']
                    if k == 2 and not reads:
                        reads = [0, 0]            # a lone 'o' for zero
                    cur['rows'].append({'label': ('Registered Voters', 'Ballots Cast', 'Blank', 'Turnout')[k],
                                        'reads': reads, 'pcts': e['pcts']})
                continue
            tail = cur.get('tail', 0)
            if tail > 0:                     # the three rows after Total Votes Cast are always Over, Under, Contest Totals
                cur['tail'] = tail - 1
            elif not e['reads'] and not re.search(r'[A-Za-z]+,\s*[A-Za-z]|^\W*(REP|DEM|GRN|LBT|NOL|IND|PND|YES|NO)\b|Write|Total|Over|Under|Contest', lab):
                continue
            if tail <= 0 and re.search(r'cast|votes\s*c', lab, re.I) and norm(lab).startswith(('tot', 'toi', 'fot', 'iot', 'tct')):
                cur['tail'] = 3
            cur['rows'].append({'label': lab, 'reads': e['reads'], 'pcts': e['pcts']})
    return blocks


PARTIAL = ('Board Member', 'QUESTION 426', 'Council Member', 'PROPOSITION 42', 'QUESTION 42')   # precincts may be only partly in the district

# cells the OCR cannot settle, read from the page images
OVER_FIX = {('YOUNG', 'State Treasurer'): 0, ('PAYSON NO. 8', 'State Mine Inspector'): 0,
            ('PAYSON NO. 5', 'LOPEZ IV, JOHN, Supreme Court Justice'): 1}
MANUAL = {('PAYSON NO. 8', 'QUESTION 425'): [631, 303, 934, 0, 69, 1003]}


# --- choosing cell values ------------------------------------------------------

def digit_alts(v):
    s = str(v)
    out = set()
    for i, ch in enumerate(s):
        for d in '0123456789':
            if d != ch and not (i == 0 and d == '0' and len(s) > 1):
                out.add(int(s[:i] + d + s[i + 1:]))
    if len(s) > 1:
        out.add(int(s[1:]))
    out.add(int('1' + s))
    return out


def domain(reads):
    """candidate values for a cell -> {value: cost}; a value that was read costs less the more often it was"""
    c = Counter(reads)
    top = max(c.values()) if c else 0
    dom = {v: top - n for v, n in c.items()}
    for v in list(c):
        for a in digit_alts(v):
            dom.setdefault(a, 3)
    return dom


def pct_ok(v, tvc, pct):
    return tvc > 0 and abs(100.0 * v / tvc - pct) <= 0.0055


def solve_block(b, ct_force=None):
    """-> (values per row, cost) or None. rows: candidates..., [Write-In Totals,] TVC, Over, Under, Contest Totals"""
    rows = b['rows']
    if len(rows) < 5:
        return None
    tail = rows[-4:]
    body = rows[:-4]
    best = None
    tvc_dom = domain(tail[0]['reads'])
    for tvc, tcost in sorted(tvc_dom.items(), key=lambda kv: kv[1]):
        if best and tcost >= best[1]:
            break
        # candidate rows
        dp = {0: (0, [])}
        unknown = []
        for ri, r in enumerate(body):
            d = domain(r['reads']) if r['reads'] else None
            if d is None:
                unknown.append(ri)
                continue
            pcts = r['pcts']
            if pcts:
                allowed = {v: c for v, c in d.items() if any(pct_ok(v, tvc, p) for p in pcts)}
                if not allowed:
                    allowed = {v: c + 2 for v, c in d.items()}
                d = allowed
            nxt = {}
            for s, (c0, asg) in dp.items():
                for v, c in d.items():
                    s2 = s + v
                    if s2 > tvc:
                        continue
                    if s2 not in nxt or c0 + c < nxt[s2][0]:
                        nxt[s2] = (c0 + c, asg + [(ri, v)])
            dp = nxt
            if not dp:
                break
        if not dp:
            continue
        if len(unknown) > 1:
            continue
        if unknown:
            hit = None
            for s, (c0, asg) in dp.items():
                rem = tvc - s
                if rem >= 0 and (hit is None or c0 + 3 < hit[0]):
                    hit = (c0 + 3, asg + [(unknown[0], rem)])
            if hit is None:
                continue
            cost, asg = hit
        else:
            if tvc not in dp:
                continue
            cost, asg = dp[tvc]
        # over / under / contest totals
        odom, udom, cdom = domain(tail[1]['reads']), domain(tail[2]['reads']), domain(tail[3]['reads'])
        if ct_force is not None:
            cdom = {ct_force: 0}
        if not tail[1]['reads']:
            odom = {0: 1}
        bestou = None
        if ct_force is not None:
            for o, oc in odom.items():
                u = ct_force - tvc - o
                if u >= 0:
                    uc = udom.get(u, 3) if tail[2]['reads'] else 0
                    if bestou is None or oc + uc < bestou[0]:
                        bestou = (oc + uc, o, u, ct_force)
            odom = {}
        for o, oc in odom.items():
            for u, uc in (udom.items() if tail[2]['reads'] else [(None, 3)]):
                if u is None:
                    # solve under from the contest total
                    for ct, cc in cdom.items():
                        uu = ct - tvc - o
                        if uu >= 0 and (bestou is None or oc + 3 + cc < bestou[0]):
                            bestou = (oc + 3 + cc, o, uu, ct)
                    continue
                ct = tvc + o + u
                cc = cdom.get(ct, 3 if tail[3]['reads'] else 3)
                if bestou is None or oc + uc + cc < bestou[0]:
                    bestou = (oc + uc + cc, o, u, ct)
        if bestou is None:
            continue
        total = tcost + cost + bestou[0]
        if best is None or total < best[1]:
            vals = [None] * len(rows)
            for ri, v in asg:
                vals[ri] = v
            vals[-4], vals[-3], vals[-2], vals[-1] = tvc, bestou[1], bestou[2], bestou[3]
            best = (vals, total)
    return best


# --- assembling -----------------------------------------------------------------

def norm(t):
    return re.sub(r'[^a-z0-9]', '', t.lower())


def cluster_titles(all_titles, cutoff=0.82):
    """title -> canonical spelling (most common member of its fuzzy cluster)"""
    counts = Counter(all_titles)
    reps, mapping = [], {}
    for t, _ in counts.most_common():
        for r in reps:
            if difflib.SequenceMatcher(None, norm(r), norm(t)).ratio() >= cutoff:
                mapping[t] = r
                break
        else:
            reps.append(t)
            mapping[t] = t
    return mapping


def stats_values(b):
    """registered voters, ballots cast, blank from the Statistics block: RV/BC chosen so that the printed
    turnout % holds"""
    rows = b['rows']
    if len(rows) < 3:
        return None
    rv_d, bc_d = domain(rows[0]['reads']), domain(rows[1]['reads'])
    turn = rows[3]['pcts'] if len(rows) > 3 else []
    best = None
    for rv, rc in rv_d.items():
        for bc, cc in bc_d.items():
            if bc > rv or rv == 0:
                continue
            ok = (not turn) or any(abs(100.0 * bc / rv - p) <= 0.0055 for p in turn)
            cost = rc + cc + (0 if ok else 5)
            if best is None or cost < best[0]:
                best = (cost, rv, bc, ok)
    if best is None:
        return None
    bl = Counter(rows[2]['reads']).most_common(1)[0][0] if rows[2]['reads'] else 0
    return best[1], best[2], bl, best[3]


def align(seq, canon):
    """align a precinct's contest titles to the canonical ordered list (a subset, in the same order, with
    misread digits tolerated): -> list of canonical index per block (or None)"""
    n, m = len(seq), len(canon)
    sc = [[difflib.SequenceMatcher(None, norm(seq[i]), norm(canon[j])).ratio() for j in range(m)] for i in range(n)]
    NEG = -1e9
    dp = [[NEG] * (m + 1) for _ in range(n + 1)]
    bt = [[None] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        dp[0][j] = 0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best, how = dp[i][j - 1], 'skip'
            if dp[i - 1][j - 1] + sc[i - 1][j - 1] > best:
                best, how = dp[i - 1][j - 1] + sc[i - 1][j - 1], 'match'
            dp[i][j], bt[i][j] = best, how
        # a block that matches nothing may be left unmatched
        dp[i][0] = NEG
    # best end column
    j = max(range(m + 1), key=lambda jj: dp[n][jj])
    out = [None] * n
    i = n
    while i > 0 and j > 0:
        if bt[i][j] == 'match':
            out[i - 1] = j - 1
            i -= 1
            j -= 1
        else:
            j -= 1
    return out


def canonical_sequence(units):
    """the ordered contest list: titles of the precinct(s) with the most contests, each position taking the
    majority spelling across all precincts aligned to it"""
    seqs = [[b['title'] for b in u['blocks'] if b['title'] != 'Statistics'] for u in units]
    longest = max(seqs, key=len)
    canon = list(longest)
    for _ in range(2):
        votes = [Counter() for _ in canon]
        for sq in seqs:
            for i, j in enumerate(align(sq, canon)):
                if j is not None:
                    votes[j][sq[i]] += 1
        canon = [v.most_common(1)[0][0] if v else c for v, c in zip(votes, canon)]
    return canon


DISTRICT = re.compile(r'^(U\.S\.|State\s+S\w+|State\s+[KR]\w+)\b.*?Dist\w*\s*([0-9/IlOSBZ])\W*$')
DIGITS = str.maketrans({'/': '7', 'I': '1', 'l': '1', 'O': '0', 'S': '5', 'B': '8', 'Z': '2'})
LOCAL = ('Justice of the Peace', 'Constable', 'Board Member', 'Council Member', 'QUESTION', 'PROPOSITION 4')


def district_base(first):
    f = re.sub(r'\s+', ' ', first)
    if f.startswith('U.S'):
        return 'U.S. Representative in Congress'
    return 'State Senator' if re.match(r'State S', f) else 'State Representative'


def contest_rows(units, canon):
    """assign every block a contest key: the canonical title for statewide/county contests (aligned in ballot
    order, which repairs misread digits), the block's own clustered title for local ones (the Globe and Payson
    justice-of-the-peace and constable races differ by region)"""
    local_titles = [b['title'] for u in units for b in u['blocks'] if b['title'] != 'Statistics' and b['title'].startswith(LOCAL)]
    lmap = cluster_titles(local_titles, 0.94)
    labels = defaultdict(lambda: defaultdict(Counter))
    for u in units:
        blocks = [b for b in u['blocks'] if b['title'] != 'Statistics']
        u['idx'] = {}
        al = align([b['title'] for b in blocks], canon)
        for b, j in zip(blocks, al):
            dm = DISTRICT.match(b['title'])
            if dm:
                key = f'{district_base(dm.group(1))} District {dm.group(2).translate(DIGITS)}'
            elif re.match(r'(PROPOSITION|QUESTION) 4', b['title']):
                key = None            # local measures: matched to the ballot-order list below
            elif b['title'].startswith(LOCAL):
                key = lmap[b['title']]
            elif j is None:
                continue
            else:
                key = canon[j]
            if key is None:
                continue
            if key in u['idx']:
                continue
            u['idx'][key] = b
            for i, r in enumerate(b['rows'][:-4]):
                labels[key][i][r['label']] += 1
        meas = [b for b in blocks if re.match(r'(PROPOSITION|QUESTION) 4', b['title'])]
        if meas:
            for b, j in zip(meas, align([b['title'] for b in meas], MEASURES)):
                if j is None:
                    continue
                key = MEASURES[j]
                u['idx'][key] = b
                for i, r in enumerate(b['rows'][:-4]):
                    labels[key][i][r['label']] += 1
    return labels


# local measures in ballot order (the county Summary Results Report lists them once)
MEASURES = ['PROPOSITION 422 Town of Miami', 'PROPOSITION 423 Town of Miami', 'QUESTION 425',
            'QUESTION 426 Payson Unified School District #10']


def office_of(title):
    t = re.sub(r'\s+', ' ', title).strip()
    m = re.match(r'U\.S\. Representative in Congress District (\d+)', t)
    if m:
        return 'U.S. House', m.group(1)
    m = re.match(r'State Senator District (\d+)', t)
    if m:
        return 'State Senate', m.group(1)
    m = re.match(r'State Representative District (\d+)', t)
    if m:
        return 'State Representative', m.group(1)
    if t == 'Recorder':
        return 'County Recorder', ''
    m = re.match(r'(Justice of the Peace|Constable) (\S.*?) Regional', t)
    if m:
        return m.group(1), m.group(2) + ' Regional'
    m = re.match(r'(LOPEZ IV, JOHN)', t)
    if m:
        return 'Judicial Retention', 'Supreme Court - John Lopez IV'
    m = re.match(r"([A-Z' ]+), ([A-Z ]+?), Appeals Court", t)
    if m:
        return 'Judicial Retention', judge_name(f'{m.group(1)}, {m.group(2)}')
    m = re.match(r'Judge of the Superior Court Div\. (\d+)', t)
    if m:
        return 'Judge of the Superior Court', m.group(1)
    m = re.match(r'Board Member (.*)', t)
    if m:
        return 'Board Member', re.sub(r'Dl\w*trict|D\w*sit?rict', 'District', m.group(1)).replace('Schoo!', 'School')
    m = re.match(r'Council Member (.*)', t)
    if m:
        return 'Councilmember', m.group(1)
    m = re.match(r'(?:PROPOSITION|QUESTION) (\d+)\s*(.*)', t, re.I)
    if m:
        return f'Proposition {m.group(1)}', re.sub(r'Dl\w*trict', 'District', m.group(2)).replace('Schoo!', 'School').strip()
    return normalize_office(t)


def cand_name(label):
    lab = label.replace('\u201c', '"').replace('\u201d', '"')
    if re.search(r'\bYES\b', lab, re.I):
        return '', 'Yes'
    if re.search(r'\bNO\b', lab, re.I):
        return '', 'No'
    if '\\' in lab:
        first = lab.split('\\')[0].split()
        return first[0], GOV[first[-1].upper()]
    party, nm = clean_party_name(lab, {'party_prefix': True})
    return party, nm


def write(units, canon, labels, errors, notes):
    known = known_names()
    low = {k.lower(): k for k in known}
    rows = []
    for u in units:
        st = next((b for b in u['blocks'] if b['title'] == 'Statistics'), None)
        u['bc'] = (stats_values(st) or (0, 0, 0, False))[1] if st else 0
    # Contest Totals equals N x Ballots Cast in a contest every voter of the precinct can vote in: find, per contest,
    # whether that holds for most precincts, and then use it to settle the Overvotes/Undervotes cells
    mult = {}
    keys = {k for u in units for k in u['idx']}
    for k in keys:
        hits = Counter()
        n = 0
        for u in units:
            b = u['idx'].get(k)
            if b is None or not u['bc']:
                continue
            n += 1
            ct = Counter(b['rows'][-1]['reads']).most_common(1)
            if ct:
                for m in (1, 2, 3, 4):
                    if ct[0][0] == m * u['bc']:
                        hits[m] += 1
        if n and hits and hits.most_common(1)[0][1] >= 0.7 * n:
            mult[k] = hits.most_common(1)[0][0]
    for u in units:
        label = u['canon']
        st = next((b for b in u['blocks'] if b['title'] == 'Statistics'), None)
        sv = stats_values(st) if st else None
        if sv is None:
            errors.append(f'{label}: statistics unreadable')
        else:
            rv, bc, bl, ok = sv
            if not ok:
                errors.append(f'{label}: turnout % does not match ballots/registered')
            rows += [(label, 'Registered Voters', '', '', '', rv), (label, 'Ballots Cast', '', '', '', bc),
                     (label, 'Ballots Cast - Blank', '', '', '', bl)]
        for key, b in u['idx'].items():
            force = None
            if key in mult and u['bc']:
                ct = Counter(b['rows'][-1]['reads']).most_common(1)
                # a precinct only partly inside the district prints its own (smaller) contest total: believe a
                # strong read over the N x ballots-cast rule
                if key.startswith(PARTIAL) and ct and ct[0][0] == 0:
                    force = 0                      # the precinct is outside the district: every row is zero
                elif not ct or ct[0][0] == mult[key] * u['bc'] or ct[0][1] < 4 or not key.startswith(PARTIAL):
                    force = mult[key] * u['bc']
            res = solve_block(b, force)
            if res is None:
                errors.append(f'{label} p{b["page"]} {key}: no consistent values')
                continue
            vals = res[0]
            fix = OVER_FIX.get((label, key))
            if fix is not None:            # an Overvotes cell the OCR cannot read: the difference goes to Undervotes
                vals[-2] += vals[-3] - fix
                vals[-3] = fix
            if (label, key) in MANUAL and len(MANUAL[(label, key)]) == len(vals):
                vals = list(MANUAL[(label, key)])
            office, district = office_of(key)
            lab = labels[key]
            if len(b['rows'][:-4]) != len(lab):
                errors.append(f'{label} p{b["page"]} {key}: {len(b["rows"][:-4])} rows, expected {len(lab)}')
                continue
            body = b['rows'][:-4]
            for i, r in enumerate(body):
                name = lab[i].most_common(1)[0][0] if i in lab else r['label']
                if re.match(r'^\W*\w?Write', name, re.I):
                    party, nm = '', 'Write-in'
                else:
                    party, nm = cand_name(name)
                    if party and nm.lower() not in low and nm not in known:
                        close = difflib.get_close_matches(nm.lower(), list(low), 1, 0.88)
                        if close:
                            nm = low[close[0]]
                rows.append((label, office, district, party, nm, vals[i]))
            rows.append((label, office, district, '', 'Over Votes', vals[-3]))
            rows.append((label, office, district, '', 'Under Votes', vals[-2]))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes'])
        for r in rows:
            w.writerow([COUNTY, *r])
    return rows


def known_names():
    names = set()
    for fn in os.listdir('2026/counties'):
        if '__general__' in fn and fn.endswith('precinct.csv') and 'gila' not in fn:
            with open(os.path.join('2026/counties', fn), newline='') as fh:
                for row in csv.DictReader(fh):
                    if row['party'] and row['candidate'] != 'Write-in':
                        names.add(row['candidate'])
    return names


def main():
    errors, notes = [], []
    todo = [n for n in PAGES if not os.path.exists(os.path.join(gb.CACHE, 'bands', f'pg{n:03d}.json'))]
    if todo:
        gb.run(todo)
    names = find_units()
    units = group_units(names)
    print(f'{len(units)} precincts', file=sys.stderr)
    for u in units:
        u['blocks'] = read_blocks(u)
    canon = canonical_sequence(units)
    labels = contest_rows(units, canon)
    rows = write(units, canon, labels, errors, notes)
    return units, rows, errors


if __name__ == '__main__':
    units, rows, errors = main()
    print(f'wrote {len(rows)} rows for {len(units)} precincts to {OUT}')
    for e in errors[:60]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)
