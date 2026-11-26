#!/usr/bin/env python3
"""Parse 2026 general election precinct results from Clarity-style
"Summary Results Report" PDFs (text layer) into 2026/counties/ CSVs.

Usage (from the repo root):
    python3 parsers/general_clarity_parser.py apache|coconino|graham|pima|pinal|santa_cruz|yuma

Source PDFs live in ~/code/openelections-sources-az/2026/general. Each county is
a CONFIG entry: the PDF, the page range holding precinct units, which numeric
columns follow a row label (total, optional vote %, then vote methods), and how
a unit's name is printed. Every page begins with the report banner, then the
precinct name, then contest blocks ("Vote For N" marks a block; its title is
the line(s) above). Rows inside a block are candidates, "Write-In Totals" (kept
as candidate "Write-in"), "Write-In:" detail rows (skipped), "Not Assigned",
Total Votes Cast, Overvotes, Undervotes and (some counties) Contest Totals.

Validation: per precinct and contest, candidate rows (incl. Write-in) must sum
to "Total Votes Cast" on every vote-method column; per-precinct statistics
methods must sum to their totals; each contest's countywide total must match
the county's summary report where one was supplied.

Known source quirks:
- Santa Cruz: the precinct report omits the "Nogales 8 Federal Only" unit, which
  the statistics table credits with 1 ballot cast, so precinct sums fall 1 short
  of the summary report for U.S. House (Grijalva 10,077 vs 10,078).
- Coconino: Prop 407/408 labels are clipped to the same text on both rows in the
  precinct report; printed order is Yes, then No.
- Pima prints no party for Butierez, Anderson and Swallow; parties are filled in
  from the other counties' files (party_fix).
- Governor tickets print only the governor candidate's surname in prefix-style
  reports; full names come from the GOV table.
"""

import csv
import os
import re
import subprocess
import sys
from collections import defaultdict

SRC = os.path.expanduser('~/code/openelections-sources-az/2026/general')
OUT = '2026/counties/20261103__az__general__{slug}__precinct.csv'

# method column names in printed order after the total (and optional pct)
CONFIG = {
    'apache': dict(
        county='Apache', pdf='Apache Official Results by precinct.pdf',
        summary='Apache Official Results summary.pdf',
        methods=['election_day', 'early_voting', 'provisional'],
        pct=False, party_prefix=True, banner_end='November 3, 2026'),
    'coconino': dict(
        county='Coconino', pdf='Coconino Precinct_Official.pdf',
        summary='Coconino Summary_Official.pdf',
        methods=['election_day', 'early_voting', 'provisional'],
        pct=True, party_prefix=False, banner_end='ARIZONA'),
    'graham': dict(
        county='Graham', pdf='Graham Final Results Precinct Summary.pdf',
        summary=None,
        methods=['election_day', 'provisional', 'early_voting',
                 'late_early_voting', 'spare'],
        pct=True, party_prefix=True, banner_end='November 3, 2026'),
    'yuma': dict(
        county='Yuma', pdf='Yuma 2026 General Election Official Precinct Report.pdf',
        summary='Yuma 2026 General Election Official Summary Report.pdf',
        methods=['election_day', 'early_voting', 'provisional',
                 'late_early_voting'],
        pct=False, party_prefix=True, banner_end='November 3, 2026'),
    'pinal': dict(
        county='Pinal', pdf='Pinal County 11.03.26 General Election Canvass.pdf',
        summary=None, pages=(29, 1334), summary_pages=(1, 28),
        methods=['early_voting', 'election_day', 'provisional', 'late_early_voting'],
        pct=False, party_prefix=True, banner_end='November 3, 2026'),
    'pima': dict(
        # the report prints no party for these candidates; parties per the
        # other counties' 2026 general files
        party_fix={('U.S. House', '7', 'Daniel Francis Butierez Sr.'): 'REP',
                   ('State Representative', '19', "Jackie O'Donnell Anderson"): 'DEM',
                   ('State Representative', '19', 'Aiden Nicholette Swallow'): 'DEM'},
        county='Pima', pdf='Pima 2026 General Canvass_Countywide_SOS with cert.pdf',
        summary=None, pages=(294, 3259), summary_pages=(272, 292),
        methods=['election_day', 'early_voting', 'provisional'],
        pct=False, party_prefix=False, banner_end='November 3, 2026'),
    'santa_cruz': dict(
        county='Santa Cruz', pdf='Santa Cruz County AZ 11032026 General Election_Canvass-2.pdf',
        summary=None,
        methods=['election_day', 'early_voting', 'provisional'],
        pct=True, party_prefix=True, banner_end='November 3, 2026'),
}

def unit_apache(raw):
    fixes = {'Ft. Defiance': 'Ft Defiance', 'St. Johns': 'St Johns',
             'St. Michaels': 'St Michaels', 'Mcnary': 'McNary'}
    m = re.match(r'(\d+) (.+)', raw)
    name = m.group(2).title()
    return f'{m.group(1)} {fixes.get(name, name)}'


def unit_coconino(raw):
    return raw   # printed '01 - FLAGSTAFF 1', as in the county's 2022 file


def unit_plain(raw):
    return raw


def unit_yuma(raw):
    return re.search(r'\d+', raw).group()


def unit_pinal(raw):
    m = re.match(r'(\d+) (.+)', raw)
    return f'{int(m.group(1)):02d} {m.group(2).title()}'


def unit_pima(raw):
    return re.search(r'\d+', raw).group()


def unit_santa_cruz(raw):
    return raw


def merge_santa_cruz(rows, totals, stats):
    """Coronado 5 and Patagonia 14 are split by ballot style into two Clarity
    units ("Coronado 5 05.1", "Coronado 5 05.2, 05.3, ..."); merge them."""
    def name(u):
        return re.sub(r' \d\d\.\d.*$', '', u)
    nrows, ntot, nst = defaultdict(dict), {}, defaultdict(dict)
    for u, crow in rows.items():
        for k, v in crow.items():
            nrows[name(u)][k] = add(nrows[name(u)].get(k), v)
    for (u, *k), v in totals.items():
        ntot[(name(u), *k)] = add(ntot.get((name(u), *k)), v)
    for u, st in stats.items():
        t = nst[name(u)]
        for key, v in st.items():
            t[key] = (t[key] + v if isinstance(v, int) else add(t[key], v)) if key in t else v
    return nrows, ntot, nst


for _s, _f in [('apache', unit_apache), ('coconino', unit_coconino), ('graham', unit_plain),
               ('yuma', unit_yuma), ('santa_cruz', unit_santa_cruz), ('pinal', unit_pinal), ('pima', unit_pima)]:
    CONFIG[_s]['unit'] = _f
CONFIG['santa_cruz']['merge'] = merge_santa_cruz
CONFIG['santa_cruz']['summary_pages'] = (5, 15)

OUT_METHODS = ['election_day', 'early_voting', 'provisional', 'late_early_voting']
NUM = r'\d[\d,]*'
PCT = r'\d+\.\d\d%'
PARTIES = ('REP', 'DEM', 'GRN', 'LBT', 'NOL', 'IND', 'PND', 'NPA')
GOV = {'BIGGS': 'Andy Biggs', 'HOBBS': 'Katie Hobbs', 'LOMBARDO': 'Risa Lombardo',
       'HOURIHAN': 'Teri Ann Hourihan'}

KEYWORDS = ('Write-In', 'Not Assigned', 'Total Votes Cast', 'Overvotes',
            'Undervotes', 'Contest Totals')


def pdf_pages(path, first=None, last=None):
    cmd = ['pdftotext', '-layout']
    if first:
        cmd += ['-f', str(first)]
    if last:
        cmd += ['-l', str(last)]
    text = subprocess.run(cmd + [path, '-'], check=True, capture_output=True,
                          text=True).stdout
    pages = text.split('\f')
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def titlecase(s):
    s = s.title()
    s = re.sub(r"\bMc([a-z])", lambda m: 'Mc' + m.group(1).upper(), s)
    s = re.sub(r"\b(Ii|Iii|Iv)\b", lambda m: m.group(1).upper(), s)
    s = re.sub(r"\bMac([a-z])", lambda m: 'Mac' + m.group(1).upper(), s) \
        if False else s
    return s


def flip_name(raw):
    raw = raw.strip()
    if ',' in raw:
        last, first = raw.split(',', 1)
        return titlecase(f'{first.strip()} {last.strip()}')
    return titlecase(raw)


def split_numbers(line):
    """Return (label, [numeric tokens]) peeling numbers/percents off the end."""
    toks = line.split()
    nums = []
    while toks and re.fullmatch(f'{NUM}|{PCT}', toks[-1]):
        nums.append(toks.pop())
    return ' '.join(toks), nums[::-1]


def to_int(tok):
    return int(tok.replace(',', ''))


JUDGES = {
    'LOPEZ IV': 'Supreme Court - John Lopez IV',
    'EPPICH': 'Karl Eppich', 'GARD': 'Lacey Stover Gard',
    "O'NEIL": "Christopher O'Neil",
}


def judge_name(raw):
    raw = raw.strip()
    if ',' not in raw:
        raw = raw.replace('. ', ', ', 1)    # OCR'd 'EPPICH. KARL'
    last = raw.split(',')[0].strip().upper()
    return JUDGES.get(last, flip_name(raw))


def normalize_office(title):
    """Printed contest title -> (office, district)."""
    t = re.sub(r'\s+', ' ', title.strip())
    t = re.sub(r' (State of Arizona|Coconino County)$', '', t)
    for pat, office in [(r'U\.S\. Rep(?:resentative)?(?: in Congress)? Dist\.?\s*(\d+)', 'U.S. House'),
                        (r'State Senator(?: Dist\.?)?\s*(\d+)', 'State Senate'),
                        (r'State Rep(?:resentative)?(?: Dist\.?)?\s*(\d+)', 'State Representative')]:
        m = re.fullmatch(pat, t)
        if m:
            return office, m.group(1)
    if t.startswith('Governor and Lieutenant Governor'):
        return 'Governor', ''
    alias = {'Clerk of Superior Court': 'Clerk of the Superior Court',
             'Clerk Supr Crt': 'Clerk of the Superior Court',
             'Sup Public Instr': 'Superintendent of Public Instruction',
             'Judge Sup Crt': 'Judge of the Superior Court'}
    t = alias.get(t, t)
    base = {'Secretary of State', 'Attorney General', 'State Treasurer',
            'Superintendent of Public Instruction', 'State Mine Inspector',
            'Corporation Commissioner', 'Clerk of the Superior Court',
            'County Attorney', 'County School Superintendent',
            'Judge of the Superior Court', 'Justice of the Peace', 'Constable'}
    if t in base:
        return t, ''
    m = re.fullmatch(r'(Justice of the Peace|Constable)(?: -)? (.+)', t)
    if m:
        return m.group(1), m.group(2).strip()
    m = re.fullmatch(r'PROPOSITION (\d+)(?: -? ?(.+))?', t, re.I)
    if m:
        return f'Proposition {m.group(1)}', (m.group(2) or '').strip()
    m = re.fullmatch(r'Retain .+?: (.+)', t)
    if m:
        return 'Judicial Retention', judge_name(m.group(1))
    m = re.fullmatch(r'(?:Retain Justice|Retain Judge|Retain|JUSTICE|JUDGE|'
                     r'JUDICIAL RETENTION: SUPREME COURT -|'
                     r'JUDICIAL RETENTION: SUPERIOR COURT DIVISION \w+ -) (.+)', t)
    if m:
        return 'Judicial Retention', judge_name(m.group(1))
    m = re.fullmatch(r'Judge of (?:the )?Superior Court Div\.? (\d+)', t)
    if m:
        return 'Judge of the Superior Court', m.group(1)
    m = re.fullmatch(r'(Mayor|Council|Councilmember|Council Member)'
                     r'(?: -)? ?(?:(?:City|Town) of )?(.*)', t)
    if m and (m.group(2) or t.startswith(('Mayor', 'Council'))):
        office = 'Mayor' if m.group(1) == 'Mayor' else 'Councilmember'
        return office, m.group(2).strip()
    m = re.fullmatch(r'((?:City|Town) of .+?) (Mayor|Vice Mayor|City Council Member|'
                     r'Council Member|Councilmember|Council)', t)
    if m:
        return ('Mayor' if m.group(2) == 'Mayor' else
                'Vice Mayor' if m.group(2) == 'Vice Mayor' else 'Councilmember'), m.group(1)
    m = re.fullmatch(r'(.+?) (Mayor|Council)', t)
    if m:
        return ('Mayor' if m.group(2) == 'Mayor' else 'Councilmember'), m.group(1)
    m = re.fullmatch(r'(?:Board Member|Brd|Governing Board Member|Governing Board)(?: -)? (.+)', t)
    if m:
        return 'Board Member', m.group(1).strip()
    m = re.fullmatch(r'(.+?) Board Member', t)
    if m:
        return 'Board Member', m.group(1).strip()
    return t, ''


def clean_party_name(label, cfg):
    """Return (party, candidate) from a candidate row label."""
    if label.startswith('Write-In Totals'):
        return '', 'Write-in'
    m = re.search(r'(?:^|, )(YES|NO)$', label)
    if m:
        return '', m.group(1).title()
    if cfg['party_prefix']:
        m = re.match(r'(' + '|'.join(PARTIES) + r')\s+(.*)$', label)
        if m:
            party, rest = m.groups()
            if '/' in rest:   # governor ticket "BIGGS/REP KERR"
                first = rest.split('/')[0].strip()
                return party, GOV.get(first, titlecase(first))
            return party, flip_name(rest)
        return '', flip_name(label) if label.upper() not in ('YES', 'NO') \
            else label.title()
    # suffix style: "NEZ, JONATHAN (DEM)" / "HOBBS, KATIE (DEM) / GILES, JOHN"
    first = label.split(' / ')[0].rstrip(' /')
    m = re.match(r'(.*?)\s*\((' + '|'.join(PARTIES) + r')\)$', first)
    if m:
        return m.group(2), flip_name(m.group(1))
    return '', flip_name(first) if label.upper() not in ('YES', 'NO') \
        else label.title()


def add(a, b):
    return list(b) if a is None else [x + y for x, y in zip(a, b)]


HEADER = re.compile(r'(Statistics\b|TOTAL\b|Day\b|Election\b|Early\b|Voting\b|Voter Turnout)')


def parse_pages(pages, cfg, errors, unitless=False):
    """-> rows[unit][(office,district,party,cand)] = [total, *methods],
         totals[(unit, office, district)] = [total, *methods], stats[unit]"""
    nmeth = len(cfg['methods'])
    npct = 1 if cfg['pct'] else 0
    expect = 1 + npct + nmeth
    rows = defaultdict(dict)
    totals = {}
    stats = defaultdict(dict)
    state = 'title'
    contest = None
    for page in pages:
        lines = [l.rstrip() for l in page.split('\n')]
        start = None
        for i, l in enumerate(lines[:12]):
            if l.strip() == cfg['banner_end'] or l.strip().startswith(cfg['banner_end'] + ' '):
                start = i + 1
                break
        if start is None:
            continue
        body = [l.strip() for l in lines[start:] if l.strip()]
        body = [l for l in body if not re.search(r'Page \d+ of \d+$', l)]
        if not body:
            continue
        if unitless:
            unit = 'COUNTY'
        else:
            if len(body) > 1 and (body[0].startswith(('Statistics', 'TOTAL'))
                                  or body[1].startswith('Vote For')):
                continue          # summary page, not a precinct unit
            unit, body = cfg['unit'](body[0]), body[1:]
        title_buf = []
        wrap = False
        pending = None
        skip_cont = False
        for j, line in enumerate(body):
            nxt = body[j + 1] if j + 1 < len(body) else ''
            if line.startswith('Vote For'):
                title = ' '.join(title_buf) if title_buf else None
                if title is None:
                    errors.append(f'{unit}: Vote For without title')
                    continue
                contest = normalize_office(title)
                state = 'block'
                title_buf = []
                wrap = False
                pending = None
                continue
            if nxt.startswith('Vote For'):
                # a title line (also mid-block when a block resumes after a page break)
                if state == 'block':
                    title_buf = []
                title_buf.append(line)
                state = 'title'
                continue
            if (HEADER.match(line) and not line.startswith('Election Day Precincts')) \
                    or line == 's':
                continue
            lab, nums = split_numbers(line)
            if state == 'title':
                if line.startswith('Registered Voters - Total'):
                    stats[unit]['rv'] = to_int(nums[0])
                elif line.startswith('Ballots Cast - Total'):
                    stats[unit]['bc'] = [to_int(n) for n in nums]
                elif line.startswith('Ballots Cast - Blank'):
                    stats[unit]['blank'] = [to_int(n) for n in nums]
                elif not nums:
                    title_buf.append(line)
                continue
            # state == 'block'
            if wrap:
                if line.startswith(KEYWORDS):
                    wrap = False
                else:
                    continue
            if line.startswith('Write-In:'):
                if not nums:
                    wrap = True
                continue
            if line.startswith(('Not Assigned', 'Contest Totals', 'Precincts Reporting')):
                continue
            if not nums:
                if skip_cont and not line.startswith(KEYWORDS):
                    skip_cont = False
                    continue
                if line.startswith('Write-In'):
                    continue
                pending = (pending + ' ' + line) if pending else line
                continue
            if npct and len(nums) == expect - 1:    # zero rows print no vote %
                nums = [nums[0], '0.00%'] + nums[1:]
            if len(nums) != expect:
                errors.append(f'{unit}: bad column count in {line!r}')
                continue
            nvals = [to_int(n) if not n.endswith('%') else None for n in nums]
            vals = [nvals[0]] + nvals[1 + npct:]
            if lab.startswith(('Overvotes', 'Undervotes')):
                name = 'Over Votes' if lab.startswith('Over') else 'Under Votes'
                rows[unit][(*contest, '', name)] = add(rows[unit].get((*contest, '', name)), vals)
                if name == 'Under Votes':
                    state = 'title'
                    title_buf = []
                continue
            if lab.startswith(('Total Votes Cast', 'Write-In Totals')):
                pending, skip_cont = None, False
            if lab.startswith('Total Votes Cast'):
                key = (unit, *contest)
                totals[key] = add(totals.get(key), vals)
                continue
            if pending:
                skip_cont = '/' in pending and not lab
                lab = (pending + ' ' + lab).strip()
                pending = None
            party, cand = clean_party_name(lab, cfg)
            key = (*contest, party, cand)
            if contest[0].startswith('Proposition') and key in rows[unit] \
                    and (unit, *contest) not in totals:
                # label clipped to the same text on both rows (Coconino
                # "BUDGET OVERRIDE"): the printed order is Yes, then No.
                rows[unit][(*contest, party, 'Yes')] = rows[unit].pop(key)
                cand = 'No'
                key = (*contest, party, cand)
            rows[unit][key] = add(rows[unit].get(key), vals)
    return rows, totals, stats


def merge_units(rows, totals, stats):
    return rows, totals, stats


def validate(rows, totals, stats, cfg, errors):
    nm = 1 + len(cfg['methods'])
    for unit, crow in rows.items():
        summed = {}
        for (o, d, p, c), v in crow.items():
            if c in ('Over Votes', 'Under Votes'):
                continue
            summed[(o, d)] = add(summed.get((o, d)), v)
        for k, v in summed.items():
            exp = totals.get((unit, *k))
            if exp is None:
                errors.append(f'{unit} {k}: no Total Votes Cast')
            elif exp != v:
                errors.append(f'{unit} {k}: candidates {v} != Total Votes Cast {exp}')
        for k in [k[1:] for k in totals if k[0] == unit]:
            if k not in summed:
                errors.append(f'{unit} {k}: Total Votes Cast but no candidate rows')
    for unit, s in stats.items():
        for key in ('bc', 'blank'):
            v = s.get(key)
            if v is None:
                errors.append(f'{unit}: missing {key}')
                continue
            if sum(v[1:]) != v[0]:
                errors.append(f'{unit}: {key} methods {v[1:]} != {v[0]}')


def write_csv(slug, cfg, rows, stats):
    fill = cfg.get('party_fix', {})
    for unit in rows:
        for key in list(rows[unit]):
            o, d, p, c = key
            if not p and (o, d, c) in fill:
                rows[unit][(o, d, fill[(o, d, c)], c)] = rows[unit].pop(key)
    use = [m for m in OUT_METHODS if m in cfg['methods']]
    idx = {m: 1 + cfg['methods'].index(m) for m in use}
    path = OUT.format(slug=slug)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = 0
    with open(path, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate',
                    'votes'] + use)

        def meth(v):
            return [v[idx[m]] for m in use]
        for unit in sorted(rows, key=cfg.get('sortkey', lambda u: u)):
            s = stats[unit]
            w.writerow([cfg['county'], unit, 'Registered Voters', '', '', '',
                        s['rv']] + [''] * len(use))
            w.writerow([cfg['county'], unit, 'Ballots Cast', '', '', ''] + [s['bc'][0]] + meth(s['bc']))
            w.writerow([cfg['county'], unit, 'Ballots Cast - Blank', '', '', ''] + [s['blank'][0]] + meth(s['blank']))
            n += 3
            for (o, d, p, c), v in rows[unit].items():
                w.writerow([cfg['county'], unit, o, d, p, c.strip(), v[0]] + meth(v))
                n += 1
    return path, n


def main():
    slug = sys.argv[1]
    cfg = CONFIG[slug]
    errors = []
    pages = pdf_pages(os.path.join(SRC, cfg['pdf']), *cfg.get('pages', (None, None)))
    rows, totals, stats = parse_pages(pages, cfg, errors)
    if 'merge' in cfg:
        rows, totals, stats = cfg['merge'](rows, totals, stats)
    validate(rows, totals, stats, cfg, errors)

    if cfg.get('summary') or cfg.get('summary_pages'):
        if cfg.get('summary'):
            spages = pdf_pages(os.path.join(SRC, cfg['summary']))
        else:
            spages = pdf_pages(os.path.join(SRC, cfg['pdf']), *cfg['summary_pages'])
        srows, stotals, _ = parse_pages(spages, cfg, errors, unitless=True)
        got = defaultdict(int)
        for crow in rows.values():
            for k, v in crow.items():
                got[k] += v[0]
        for k, v in srows['COUNTY'].items():
            if got.get(k, 0) != v[0]:
                errors.append(f'summary mismatch {k}: precincts {got.get(k, 0)} != summary {v[0]}')
        for k in got:
            if k not in srows['COUNTY']:
                errors.append(f'not in summary: {k}')
    path, n = write_csv(slug, cfg, rows, stats)
    print(f'wrote {n} rows for {len(rows)} units to {path}')
    for e in errors[:40]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
