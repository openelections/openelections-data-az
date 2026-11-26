#!/usr/bin/env python3
"""Parse Cochise County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Cochise GE Canvass.pdf, a 948-page scan.
PDF pages 72-598 are the "Statement of Votes Cast / Precinct Summary Results Report": one
precinct at a time (55 precincts), each a Statistics block followed by one block per contest
with TOTAL, VOTE %, Election Day, Early Voting and Provisional columns -- the same layout as
the countywide Summary Results Report (cochise_summary_parser.py).

Pages are read as row bands (cochise_bands.py: deskew, dotted underlines removed, every row
and every number cell OCR'd with tesseract), cells are chosen by vote and repaired from the
report's identities (La Paz's solver), and the result is checked against the countywide
Summary Results Report: for every contest and row, the precinct values must add up to the
county value in each of the Election Day / Early Voting / Provisional columns.

Writes 2026/counties/20261103__az__general__cochise__precinct.csv. Run from the repo root:
``python3 parsers/cochise_precinct_parser.py`` (OCR of the 527 pages takes about half an hour
the first time; cached under ~/.cache/openelections-az/cochise/bands).
"""
import csv
import difflib
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(__file__))
import cochise_bands as cb  # noqa: E402
import cochise_summary_parser as sp  # noqa: E402
from general_clarity_parser import GOV, clean_party_name  # noqa: E402
from lapaz_general_parser import VOTEFOR, resolve_block  # noqa: E402

PAGES = range(72, 599)
OUT = '2026/counties/20261103__az__general__cochise__precinct.csv'
COUNTY = 'Cochise'
VF = re.compile(r'^\W{0,3}\w{0,2}\W?ote\s*F\w{1,3}\s*([1-9])\W{0,3}$')


def votefor(label):
    return VF.match(label.strip())


STATS = {      # unit -> (registered voters, ballots cast (total, ED, EV, prov), blank (same)), read from the page images
    1: (1851, (1063, 243, 819, 1), (6, 0, 6, 0)),
    2: (2306, (1438, 374, 1062, 2), (7, 0, 7, 0)),
    3: (2257, (1356, 312, 1043, 1), (14, 0, 14, 0)),
    4: (1291, (961, 84, 875, 2), (10, 0, 10, 0)),
    5: (1399, (843, 153, 687, 3), (7, 0, 7, 0)),
    6: (1411, (968, 125, 841, 2), (24, 0, 24, 0)),
    7: (280, (143, 50, 91, 2), (0, 0, 0, 0)),
    8: (1721, (1105, 315, 789, 1), (6, 1, 5, 0)),
    9: (1678, (661, 100, 561, 0), (6, 0, 6, 0)),
    10: (2149, (964, 159, 805, 0), (10, 0, 10, 0)),
    11: (2266, (720, 157, 561, 2), (13, 0, 13, 0)),
    12: (1672, (552, 107, 443, 2), (5, 0, 5, 0)),
    13: (1828, (610, 129, 480, 1), (3, 0, 3, 0)),
    14: (1976, (1176, 273, 902, 1), (11, 0, 11, 0)),
    15: (1633, (1128, 207, 919, 2), (10, 0, 10, 0)),
    16: (1112, (571, 188, 377, 6), (7, 0, 7, 0)),
    17: (1022, (647, 204, 443, 0), (4, 0, 4, 0)),
    18: (807, (339, 57, 281, 1), (3, 0, 3, 0)),
    19: (1208, (701, 163, 535, 3), (2, 0, 2, 0)),
    20: (1585, (657, 131, 525, 1), (7, 0, 7, 0)),
    21: (1240, (784, 173, 609, 2), (1, 0, 1, 0)),
    22: (366, (276, 14, 261, 1), (3, 0, 3, 0)),
    23: (248, (137, 36, 96, 5), (0, 0, 0, 0)),
    24: (2010, (1321, 372, 944, 5), (9, 0, 9, 0)),
    25: (584, (365, 97, 268, 0), (1, 0, 1, 0)),
    26: (2578, (1566, 300, 1259, 7), (12, 0, 12, 0)),
    27: (2846, (1856, 428, 1426, 2), (10, 0, 10, 0)),
    28: (2223, (1100, 259, 839, 2), (4, 0, 4, 0)),
    29: (1252, (638, 131, 505, 2), (6, 0, 6, 0)),
    30: (1051, (449, 108, 341, 0), (4, 0, 4, 0)),
    31: (1964, (1086, 231, 850, 5), (4, 0, 4, 0)),
    32: (2138, (1626, 230, 1396, 0), (15, 0, 15, 0)),
    33: (2227, (1262, 293, 965, 4), (6, 0, 6, 0)),
    34: (1784, (889, 174, 714, 1), (9, 0, 9, 0)),
    35: (2195, (1380, 365, 1013, 2), (9, 0, 9, 0)),
    36: (1547, (888, 216, 670, 2), (10, 0, 10, 0)),
    37: (1658, (1089, 211, 878, 0), (7, 1, 6, 0)),
    38: (1245, (758, 163, 592, 3), (3, 0, 3, 0)),
    39: (2959, (1168, 284, 877, 7), (13, 0, 13, 0)),
    40: (2061, (1313, 264, 1046, 3), (9, 0, 9, 0)),
    41: (2563, (1649, 331, 1316, 2), (9, 0, 9, 0)),
    42: (2020, (1031, 233, 795, 3), (17, 0, 17, 0)),
    43: (2244, (1707, 288, 1417, 2), (7, 0, 7, 0)),
    44: (1747, (1105, 400, 702, 3), (15, 0, 15, 0)),
    45: (605, (329, 125, 201, 3), (2, 0, 2, 0)),
    46: (2632, (1525, 428, 1093, 4), (10, 0, 10, 0)),
    47: (1541, (817, 279, 536, 2), (3, 0, 3, 0)),
    48: (1310, (713, 235, 476, 2), (3, 0, 3, 0)),
    49: (1139, (558, 188, 366, 4), (0, 0, 0, 0)),
    50: (118, (65, 18, 47, 0), (1, 0, 1, 0)),
    51: (97, (62, 5, 57, 0), (1, 0, 1, 0)),
    52: (686, (506, 107, 398, 1), (1, 0, 1, 0)),
    53: (288, (183, 31, 150, 2), (2, 0, 2, 0)),
    54: (16, (13, 0, 13, 0), (0, 0, 0, 0)),
    55: (0, (0, 0, 0, 0), (0, 0, 0, 0)),
}


# Blocks whose cells the OCR cannot settle (dotted rules through the numbers), read from the page images:
# (precinct, page, contest title prefix) -> rows in page order, each (total, election day, early voting, provisional)
MANUAL = {
    (6, 130, 'Judge of the Superior Court Div. 2'): [(489, 68, 420, 1), (17, 0, 17, 0), (17, 0, 17, 0), (0, 0, 0, 0), (506, 68, 437, 1),
               (0, 0, 0, 0), (462, 57, 404, 1), (968, 125, 841, 2)],
    (23, 289, 'PROPOSITION 142'): [(74, 21, 52, 1), (60, 15, 41, 4), (134, 36, 93, 5), (0, 0, 0, 0), (3, 0, 3, 0), (137, 36, 96, 5)],
    (26, 312, 'Corporation'): [(843, 210, 628, 5), (733, 177, 552, 4), (607, 72, 534, 1), (554, 59, 494, 1), (48, 11, 37, 0),
                (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (2785, 529, 2245, 11), (2, 0, 2, 0), (345, 71, 271, 3),
                (3132, 600, 2518, 14)],
    (50, 545, 'Corporation'): [(46, 16, 30, 0), (43, 13, 30, 0), (16, 2, 14, 0), (15, 3, 12, 0), (1, 0, 1, 0), (0, 0, 0, 0),
                (1, 0, 1, 0), (0, 0, 0, 0), (121, 34, 87, 0), (0, 0, 0, 0), (9, 2, 7, 0), (130, 36, 94, 0)],
    (51, 555, 'Clerk'): [(43, 5, 38, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (43, 5, 38, 0), (0, 0, 0, 0),
                (19, 0, 19, 0), (62, 5, 57, 0)],
    (53, 571, 'U.S.'): [(122, 26, 94, 2), (54, 4, 50, 0), (4, 1, 3, 0), (2, 0, 2, 0), (0, 0, 0, 0), (0, 0, 0, 0),
                (0, 0, 0, 0), (2, 0, 2, 0), (0, 0, 0, 0), (182, 31, 149, 2), (0, 0, 0, 0), (1, 0, 1, 0), (183, 31, 150, 2)],
    (54, 586, 'Judge of the Superior Court Div. 1'): [(7, 0, 7, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (7, 0, 7, 0), (0, 0, 0, 0), (6, 0, 6, 0),
                (13, 0, 13, 0)],
}


DIGIT = str.maketrans({'O': '0', 'o': '0', 'I': '1', 'l': '1', '|': '1', 'S': '5', 'B': '8'})


def parse_unit(label, prev):
    m = re.match(r'^([0-9OIl|SB]{1,2})\s+(\S.*)$', label.strip())
    if not m:
        return None
    num = m.group(1).translate(DIGIT)
    if not num.isdigit() or not (prev <= int(num) <= prev + 1):
        return None
    return int(num), re.sub(r'\s+', ' ', m.group(2)).strip()


def find_headers():
    """-> {page: (unit number, name)} from the precinct banner at the top of every page. The banner is
    read as '47 WI KANSAS SETTLEMENT' in most pages and garbled in a few ('4/ WI KANSAS SEI TLEMENI'); a
    garbled one is matched to the previous or next precinct by name."""
    found, names = {}, {}
    unit = 0
    pending = []
    for n in PAGES:
        evs = sp.band_events(n)
        hit = None
        for e in evs[:3]:
            txt = e['text'].strip() or e['label']
            u = parse_unit(txt, unit)
            if u:
                hit = u
                break
        if hit:
            unit = hit[0]
            names.setdefault(unit, Counter())[hit[1]] += 1
            found[n] = hit
        else:
            pending.append(n)
    for n in pending:
        # nearest earlier found page gives the previous precinct; compare the banner text with it and the next one
        prev = max((m for m in found if m < n), default=None)
        nxt = min((m for m in found if m > n), default=None)
        evs = sp.band_events(n)
        txt = ' '.join(re.sub(r'^\S+\s+', '', (e['text'].strip() or e['label'])) for e in evs[:3] if re.match(r'^\S{1,3}\s+[A-Z]', e['text'].strip() or e['label']))
        cand = [found[m][0] for m in (prev, nxt) if m]
        if not txt or not cand:
            found[n] = found[prev] if prev else (1, '')
            continue
        best = max(set(cand), key=lambda u: max(difflib.SequenceMatcher(None, txt.upper(), nm.upper()).ratio() for nm in names[u]))
        found[n] = (best, names[best].most_common(1)[0][0])
    return found


def zero_fill(b):
    """a contest nobody in the precinct could vote in prints every row as zeros, which the OCR often
    leaves unread: when Total Votes Cast (or Contest Totals) reads as all zeros, the unread rows are zeros"""
    def zero(kind):
        r = next((r for r in b['rows'] if r['kind'] == kind), None)
        return r is not None and all(x and Counter(x).most_common(1)[0][0] == 0 for x in r['reads'])
    if zero('total_votes'):
        kinds = ('cand', 'wi_named', 'wi_total', 'not_assigned')
        for r in b['rows']:
            if r['kind'] in kinds and not any(r['reads']):
                r['reads'] = [[0, 0], [0, 0], [0, 0], [0, 0]]
    if zero('contest_total'):
        for r in b['rows']:
            if r['kind'] in ('over', 'under', 'total_votes') and not any(r['reads']):
                r['reads'] = [[0, 0], [0, 0], [0, 0], [0, 0]]


def read_units(errors):
    """-> units: {number: {'names': Counter, 'blocks': [block]}}"""
    units = {}
    unit, cur = 0, None
    headers = find_headers()
    for n in PAGES:
        evs = sp.band_events(n)
        hu = headers[n]
        if hu[0] != unit:
            cur = None
        unit = hu[0]
        units.setdefault(unit, {'names': Counter(), 'blocks': []})['names'][hu[1]] += 1
        # drop the banner bands themselves
        evs = [e for e in evs[:3] if not re.match(r'^\S{1,3}\s+[A-Z][A-Za-z .&/\-]+$', (e['text'].strip() or e['label']))
               or sp.row_ints(e['text']) != [] and False] + evs[3:] if False else evs
        for i, e in enumerate(evs):
            lab = e['label']
            if i < 3 and re.match(r'^[0-9OIl|/]{1,3}\s+[A-Za-z]', (e['text'].strip() or lab)) and not sp.row_ints(' '.join(e['text'].split()[1:])):
                continue
            if votefor(lab):
                continue
            nxt = evs[i + 1] if i + 1 < len(evs) else None
            ended = cur is not None and cur['rows'] and re.match(r'^\W*Contest\s*Tot', cur['rows'][-1]['label'], re.I) \
                and not sp.row_ints(e['text']) and cur['title'] != 'Statistics' and not sp.HEADER_RE.match(lab) \
                and 'VOTE%' not in e['text'] and not re.search(r'/2026', e['text']) and e['y'] < 3100 \
                and not sp.STRUCT.match(lab) and nxt is not None and nxt['y'] - e['y'] < 120
            if (nxt is not None and votefor(nxt['label'])) or (ended and lab.strip()):
                m = votefor(nxt['label']) if nxt is not None else None
                if m is None:
                    m = re.match(r'(\d)', '1')
                full = re.sub(r'\s+', ' ', e['text']).strip(' ,.;|_')
                title = full if difflib.SequenceMatcher(None, full[:len(lab)].lower(), lab.lower()).ratio() > 0.8 else lab
                cur = {'title': sp.clean_title(title), 'vote_for': int(m.group(1)),
                       'rows': [], 'page': n, 'unit': unit}
                units[unit]['blocks'].append(cur)
                continue
            first_of_unit = not units[unit]['blocks']
            if re.match(r'^Stat(?!e\b)', lab) or (first_of_unit and cur is None and not sp.row_ints(e['text'])
                                                   and difflib.SequenceMatcher(None, lab.lower(), 'statistics').ratio() > 0.6):
                cur = {'title': 'Statistics', 'vote_for': 0, 'rows': [], 'page': n, 'unit': unit}
                units[unit]['blocks'].append(cur)
                continue
            if cur is None or sp.SKIP_RE.match(lab) or sp.HEADER_RE.match(lab) or re.match(r'^\W*TOTAL\b', e['text']) or 'VOTE%' in e['text'] or 'Early Voting' in e['text']:
                continue
            if re.match(r'^(Precincts?|Election Day Precincts|Absentee|Voter)', lab, re.I):
                continue
            if cur['title'] == 'Statistics':
                if len(cur['rows']) < 3 and sp.row_ints(e['text']) and not re.match(r'^(Voter|Precinct)', lab):
                    k = len(cur['rows'])
                    name = ('Registered Voters - Total', 'Ballots Cast - Total', 'Ballots Cast - Blank')[k]
                    cur['rows'].append({'kind': 'stat', 'label': name, 'reads': sp.contest_reads(
                        dict(e, label=name), True)})
                continue
            if e['y'] > 3100 or re.search(r'/2026', e['text']):
                continue                    # page footer
            if not sp.row_ints(e['text']) and not any(e['cells'][k][0] or e['cells'][k][1] for k in ('total', 'ed', 'ev', 'prov')) \
                    and not sp.STRUCT.match(lab) and not re.search(r'[A-Za-z]+,\s*[A-Za-z]|^\W*(REP|DEM|GRN|LBT|NOL|IND|PND)\b|^\W*(YES|NO)\W*$', lab):
                continue
            cur['rows'].append({'kind': 'cand', 'label': lab, 'reads': sp.contest_reads(e), 'page': n})
    for u, d in units.items():
        for b in d['blocks']:
            if b['title'] != 'Statistics':
                sp.assign_kinds(b, errors)
                zero_fill(b)
    return units


def canonical_blocks(county_resolved):
    return {b['title']: (b, v) for b, v in county_resolved if b['title'] != 'Statistics'}


def match_title(title, canon):
    pre = [t for t in canon if title.lower().startswith(t.lower())]
    if pre:                              # trailing OCR junk after the title
        return max(pre, key=len)
    if re.search(r'M\W?[&8Q2]\W?[O0Q]|M20|Rud|Budg', title) and 'USD' not in title.upper()[:3]:
        for k in canon:
            if 'Bisbee USD' in k and re.search(r'No\W*2|LISD|USD|Rich|Rish', title):
                return k
    norm = lambda t: re.sub(r'[^a-z0-9%&]', '', t.lower())
    scored = sorted(((difflib.SequenceMatcher(None, norm(title), norm(t)).ratio(), t) for t in canon), reverse=True)
    (r1, best), (r2, _) = scored[0], scored[1]
    return best if r1 >= 0.85 or (r1 >= 0.55 and r1 - r2 >= 0.08) else None


def name_key(label):
    """candidate label without its party prefix, lower-cased letters only (OCR clips first characters)"""
    toks = label.replace('\u201c', '"').replace('\u201d', '"').split()
    if len(toks) > 1 and (len(toks[0]) <= 4 and toks[0].isupper() or (toks[0][:1] in 'JtfEDRGNIi{(\u2018' and len(toks[0]) <= 4)):
        toks = toks[1:]
    return re.sub(r'[^a-z]', '', ' '.join(toks).lower())


def map_rows(b, cb_):
    """precinct block row index -> county block row index (candidates matched by name: the
    precinct pages list candidates in a different order); None for rows that cannot be matched."""
    rows, crow = b['rows'], cb_['rows']
    mapping = [None] * len(rows)
    taken = set()
    for kind in ('wi_total', 'not_assigned', 'total_votes', 'over', 'under', 'contest_total'):
        ri = [i for i, r in enumerate(rows) if r['kind'] == kind]
        ci = [i for i, r in enumerate(crow) if r['kind'] == kind]
        if len(ri) != 1 or len(ci) != 1:
            if len(ri) != len(ci):
                return None
            continue
        mapping[ri[0]] = ci[0]
        taken.add(ci[0])
    import itertools
    pr = [i for i, r in enumerate(rows) if r['kind'] == 'cand']
    cr = [i for i, r in enumerate(crow) if r['kind'] == 'cand']
    if len(pr) != len(cr):
        return None
    if len(pr) <= 7:
        sc = [[difflib.SequenceMatcher(None, name_key(rows[a]['label']), name_key(crow[c]['label'])).ratio()
               for c in cr] for a in pr]
        best = max(itertools.permutations(range(len(cr))), key=lambda perm: sum(sc[i][perm[i]] for i in range(len(pr))))
        for i, a in enumerate(pr):
            mapping[a] = cr[best[i]]
            taken.add(cr[best[i]])
    for kind in ('cand', 'wi_named'):
        for ri, r in enumerate(rows):
            if mapping[ri] is not None:
                continue
            if r['kind'] != kind:
                continue
            key = name_key(r['label']) if kind == 'cand' else re.sub(r'[^a-z]', '', r['label'].lower().split(':', 1)[-1])
            best, score = None, 0.0
            for ci, cr in enumerate(crow):
                if cr['kind'] != kind or ci in taken:
                    continue
                ck = name_key(cr['label']) if kind == 'cand' else re.sub(r'[^a-z]', '', cr['label'].lower().split(':', 1)[-1])
                sc = difflib.SequenceMatcher(None, key, ck).ratio()
                if sc > score:
                    best, score = ci, sc
            if best is not None and score >= 0.6:
                mapping[ri] = best
                taken.add(best)
            elif kind == 'cand':
                return None
    n_c = sum(1 for r in crow if r['kind'] == 'cand')
    if sum(1 for ri, r in enumerate(rows) if r['kind'] == 'cand' and mapping[ri] is not None) != n_c:
        return None
    return mapping


def name_score(b, cb_):
    """how well the candidate rows of precinct block b match those of county block cb_ (0..1)"""
    pr = [name_key(r['label']) for r in b['rows'] if r['kind'] == 'cand']
    cr = [name_key(r['label']) for r in cb_['rows'] if r['kind'] == 'cand']
    if not pr or len(pr) != len(cr) or any(k in ('yes', 'no', 'ves', 'ye') for k in pr):
        return 0.0
    left, tot = list(cr), 0.0
    for k in pr:
        sc = [(difflib.SequenceMatcher(None, k, c).ratio(), c) for c in left]
        r, c = max(sc)
        tot += r
        left.remove(c)
    return tot / len(pr)


def select_canon(b, canon, t):
    """a title with a digit in it (Prec. 5, Div. 2) is easily misread; when the block has named candidates,
    prefer the county block whose candidates match"""
    if t is None or not t.startswith(('Justice of the Peace', 'Judge of the Superior Court', 'State Senator', 'State Representative')):
        return t
    best = max(canon, key=lambda k: name_score(b, canon[k][0]))
    return best if name_score(b, canon[best][0]) >= 0.8 else t


def build(units, resolved, county_resolved, errors, notes):
    """-> rows [(precinct, office, district, party, candidate, cells)], checked against the county"""
    canon = canonical_blocks(county_resolved)
    cstats = next((b, v) for b, v in county_resolved if b['title'] == 'Statistics')
    known = sp.known_names()
    out = []
    sums = defaultdict(lambda: [0, 0, 0, 0])            # (canonical title, row index) -> column sums
    stat_sums = {'rv': 0, 'bc': [0] * 4, 'blank': [0] * 4}
    for u in sorted(resolved):
        name = units[u]['names'].most_common(1)[0][0]
        label = f'{u:02d} {name}'
        jp_n = None
        for b, v in resolved[u]:
            if b['title'] == 'Statistics':
                rv, bc, bl = STATS[u]
                out.append((label, 'Registered Voters', '', '', '', (rv, None, None, None)))
                out.append((label, 'Ballots Cast', '', '', '', bc))
                out.append((label, 'Ballots Cast - Blank', '', '', '', bl))
                stat_sums['rv'] += rv
                for c in range(4):
                    stat_sums['bc'][c] += bc[c]
                    stat_sums['blank'][c] += bl[c]
                continue
            t = select_canon(b, canon, match_title(b['title'], canon))
            if t is not None and t.startswith('Justice of the Peace'):
                jp_n = t.rsplit(' ', 1)[-1]
            elif t is not None and t.startswith('Constable') and jp_n:
                t = f'Constable Prec. {jp_n}'
            if t is None:
                errors.append(f'{label} p{b["page"]}: unknown contest {b["title"]!r}')
                continue
            cb_, cv = canon[t]
            mapping = map_rows(b, cb_)
            if mapping is None:
                errors.append(f'{label} p{b["page"]} {t}: rows {[r["kind"] for r in b["rows"]]} do not match the county report')
                continue
            office, district = sp.map_title(t)
            emitted = set()
            for ri, r in enumerate(b['rows']):
                ci = mapping[ri]
                cells = tuple(v[(ri, c)] for c in range(4))
                if ci is not None:
                    for c in range(4):
                        sums[(t, ci)][c] += cells[c] or 0
                    emitted.add(ci)
                    cr = cb_['rows'][ci]
                else:
                    continue
                if r['kind'] == 'cand':
                    if cr['label'].strip().upper() in ('YES', 'NO'):
                        party, nm = '', cr['label'].strip().capitalize()
                    else:
                        lab = cr['label'].replace('\u201c', '"').replace('\u201d', '"')
                        party, nm = clean_party_name(lab, {'party_prefix': True})
                        if '/' in lab:
                            nm = GOV[lab.split('/')[0].split()[-1].upper()]
                        if party and nm not in known:
                            low = {k.lower(): k for k in known}
                            close = difflib.get_close_matches(nm.lower(), list(low), 1, 0.88)
                            if close:
                                nm = low[close[0]]
                elif r['kind'] == 'wi_total':
                    party, nm = '', 'Write-in'
                elif r['kind'] == 'over':
                    party, nm = '', 'Over Votes'
                elif r['kind'] == 'under':
                    party, nm = '', 'Under Votes'
                else:
                    continue
                out.append((label, office, district, party, nm, cells, t, ci))
    # precinct sums vs the county's Summary Results Report
    bad = 0
    for (t, ri), tot in sums.items():
        cv = canon[t][1]
        want = [cv[(ri, c)] for c in range(4)]
        if tot != want:
            bad += 1
            errors.append(f'{t} row {canon[t][0]["rows"][ri]["label"]!r}: precincts {tot} != county {want}')
    sb, sv = cstats
    for key, lab in (('bc', 'Ballots'), ('blank', 'lank')):
        ri = next(i for i, r in enumerate(sb['rows']) if lab in r['label'] and (key == 'blank') == ('lank' in r['label']))
        want = [sv[(ri, c)] for c in range(4)]
        if stat_sums[key] != want:
            errors.append(f'{key}: precincts {stat_sums[key]} != county {want}')
    ri = next(i for i, r in enumerate(sb['rows']) if r['label'].startswith('Registered'))
    if stat_sums['rv'] != sv[(ri, 0)]:
        errors.append(f'registered voters: precincts {stat_sums["rv"]} != county {sv[(ri, 0)]}')
    return out


def write_csv(rows):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes',
                    'election_day', 'early_voting', 'provisional'])
        for r in rows:
            label, office, district, party, nm, cells = r[:6]
            w.writerow([COUNTY, label, office, district, party, re.sub(r'\bLl\b', 'II', nm)] +
                       ['' if c is None else c for c in cells])
    return len(rows)


def main():
    errors, notes = [], []
    todo = [n for n in PAGES if not os.path.exists(os.path.join(cb.CACHE, 'bands', f'pg{n:03d}.json'))]
    if todo:
        cb.run(todo)
    units = read_units(errors)
    print(f'{len(units)} precincts', file=sys.stderr)
    resolved = {}
    for u, d in units.items():
        resolved[u] = []
        for b in d['blocks']:
            if b['title'] == 'Statistics':
                resolved[u].append((b, {}))
                continue
            vals, bad = resolve_block(b, None, notes)
            man = next((m for (mu, mp, mt), m in MANUAL.items() if (mu, mp) == (u, b['page']) and b['title'].startswith(mt)), None)
            if man is not None:
                if len(man) == len(b['rows']):
                    vals = {(ri, c): man[ri][c] for ri in range(len(man)) for c in range(4)}
                    bad = []
                else:
                    errors.append(f'precinct {u} p{b["page"]} {b["title"]}: manual rows {len(man)} != parsed rows {len(b["rows"])}')
            if bad:
                errors.append(f'precinct {u} p{b["page"]} {b["title"]}: {len(bad)} unresolved identities')
            resolved[u].append((b, vals))
    return units, resolved, errors, notes


if __name__ == '__main__':
    units, resolved, errors, notes = main()
    county, cerrors, cnotes = sp.main()
    rows = build(units, resolved, county, errors, notes)
    n = write_csv(rows)
    print(f'wrote {n} rows for {len(units)} precincts to {OUT}')
    print(f'{len(notes)} OCR cells repaired from identities', file=sys.stderr)
    for e in errors[:80]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)
