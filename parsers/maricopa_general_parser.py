#!/usr/bin/env python3
"""Parse Maricopa County's 2026 general election precinct results.

Source: ~/code/openelections-sources-az/2026/general/Maricopa 11-03-2026-1 Final
SOV - OFFICIAL CANVASS REPORT.pdf (4,030 pages). Relevant parts:

* pages 5-87: countywide summary, one block per contest. Used for the ballot
  order of each contest's choices (names, parties) and as a cross-check;
* pages 89-116: "Registered Voters / Voters Cast" for every precinct;
* pages 117-3273: Final Statement of Votes Cast. Each contest is a series of
  page blocks: a left page (precinct, Times Cast, Registered, Undervotes,
  Overvotes, then the precinct repeated with the first candidate columns) and,
  for wide contests, one or more right pages carrying the remaining columns
  (the rest of the candidates, Write-in, Total Votes, then named write-ins).

The report gives totals only (no Election Day / Early / Provisional split), and
a precinct's cells for a contest are printed as ``****`` ("Insufficient Turnout
to Protect Voter Privacy") when too few voters took part. Those rows are written
with votes ``****``, not reconstructed by subtraction, which would undo the
county's privacy suppression.

Run from the repo root: ``python3 parsers/maricopa_general_parser.py``. Writes
2026/counties/20261103__az__general__maricopa__precinct.csv.
"""

import csv
import os
import re
import subprocess
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from general_clarity_parser import flip_name, judge_name, titlecase  # noqa: E402

PDF = os.path.expanduser('~/code/openelections-sources-az/2026/general/'
                         'Maricopa 11-03-2026-1 Final SOV - OFFICIAL CANVASS REPORT.pdf')
OUT = '2026/counties/20261103__az__general__maricopa__precinct.csv'
COUNTY = 'Maricopa'
SUMMARY_PAGES = (5, 88)       # 1-based, inclusive
LIST_PAGES = (89, 116)
SOV_PAGES = (117, 3273)
TOTAL_RV, TOTAL_BC = 2_589_827, 1_559_706

PARTIES = ('REP', 'DEM', 'GRN', 'LBT', 'NOL', 'IND', 'NON', 'PND')
NUM = r'(?:\d[\d,]*|\*{4})'
PCT = r'(?:\d+\.\d\d%|\*{4})'


def read_pages():
    txt = subprocess.run(['pdftotext', '-layout', PDF, '-'], check=True,
                         capture_output=True, text=True).stdout
    return txt.split('\f')


def to_int(tok):
    return int(tok.replace(',', ''))


# --- titles -----------------------------------------------------------------

def title_case_place(s):
    s = titlecase(s)
    return re.sub(r"\b(Uhsd|Usd|Esd|Gbm)\b", lambda m: m.group(1).upper(), s)


JP_DISTRICTS = {}      # filled lazily: UPPER -> printed case (from the primary file)


def office_district(title):
    """Printed contest title -> (office, district)."""
    t = re.sub(r'\s+', ' ', title.strip())
    m = re.fullmatch(r'US Rep Dist CD-(\d+)', t)
    if m:
        return 'U.S. House', m.group(1)
    m = re.fullmatch(r'State Senator Dist-(\d+)', t)
    if m:
        return 'State Senate', m.group(1)
    m = re.fullmatch(r'State Rep Dist-(\d+)', t)
    if m:
        return 'State Representative', m.group(1)
    if t == 'Corporation Commission':
        return 'Corporation Commissioner', ''
    if t in ('Governor', 'Secretary of State', 'Attorney General', 'State Treasurer',
             'Superintendent of Public Instruction', 'State Mine Inspector',
             'Clerk of the Superior Court'):
        return t, ''
    m = re.fullmatch(r'(JP|Constable)-\s*(.+)', t)
    if m:
        office = 'Justice of the Peace' if m.group(1) == 'JP' else 'Constable'
        return office, place(m.group(2))
    m = re.fullmatch(r'(Supreme Court|Appeals Court|Superior Court) (.+)', t)
    if m:
        return 'Judicial Retention', judge_name(m.group(2))
    m = re.fullmatch(r'PROPOSITION (\d+)', t)
    if m:
        return f'Proposition {m.group(1)}', ''
    m = re.fullmatch(r'COUNTY PROP (\d+)', t)
    if m:
        return f'Proposition {m.group(1)}', 'Maricopa County'
    m = re.fullmatch(r'(MCCCD|EVIT|MC Special Healthcare) ?-? ?(AT LARGE|Dist \d+)', t, re.I)
    if m:
        body = m.group(1).upper()
        at_large = m.group(2).upper() == 'AT LARGE'
        num = '' if at_large else m.group(2).split()[1]
        if body == 'MCCCD':
            dist = 'Maricopa County Community College District ' + ('At Large' if at_large else num)
        elif body == 'EVIT':
            dist = f'East Valley Institute of Technology District {num}'
        else:
            dist = f'Maricopa County Special Health Care District {num}'
        return 'Governing Board Member', dist
    m = re.fullmatch(r'(Peoria) Councilmember-(.+?) Dist\.?', t)
    if m:
        return 'Councilmember', f'{m.group(1)} {titlecase(m.group(2))} District'
    # "<jurisdiction>-<contest>" (school districts, cities)
    if '-' in t:
        head, tail = t.split('-', 1)
        head, tail = head.strip(), tail.strip()
        if head.endswith(' -') or head == '':
            head, tail = t, ''
        office, extra = contest_kind(tail)
        if office:
            dist = place(head)
            if extra:
                dist = f'{dist} {extra}'
            return office, dist
    m = re.fullmatch(r'(.+?) - (Mayor)', t)
    if m:
        return 'Mayor', place(m.group(1))
    return t, ''


def place(s):
    s = s.strip().rstrip('.')
    s = re.sub(r'\s+', ' ', s)
    out = []
    for w in s.split(' '):
        if re.fullmatch(r'#\d+', w) or w.upper() in ('UHSD', 'USD', 'ESD', 'ESD.', 'GBM'):
            out.append(w.upper())
        else:
            out.append(titlecase(w))
    s = ' '.join(out)
    s = re.sub(r'\bDist (\d+)\b', r'District \1', s)
    s = re.sub(r'\bMcdowell\b', 'McDowell', s)
    return s


def contest_kind(tail):
    """'GBM-4yr' / 'QUESTION 1' / 'PROPOSITION 430' / 'Councilmember' -> (office, extra)."""
    if re.fullmatch(r'GBM(-\d)?', tail):
        return 'Governing Board Member', ''
    m = re.fullmatch(r'GBM-(\d)yr', tail)
    if m:
        return 'Governing Board Member', f'({m.group(1)}-year term)'
    m = re.fullmatch(r'PROPOSITION (\d+)', tail)
    if m:
        return f'Proposition {m.group(1)}', ''
    m = re.fullmatch(r'QUESTION(?: (\d+))?', tail)
    if m:
        return ('Question ' + m.group(1)) if m.group(1) else 'Question', ''
    if tail in ('Councilmember', 'Mayor'):
        return tail, ''
    m = re.fullmatch(r'Councilmember-(.+)', tail)
    if m:
        return 'Councilmember', m.group(1)
    return None, ''


NUMONLY = re.compile(r'^(?:' + '|'.join(PARTIES) + r')\s+[\d,]+\s+[\d.]+%$')


# --- summary ----------------------------------------------------------------

def parse_summary(pages):
    """-> {title: {'vote_for': n, 'choices': [(label, party, votes)], 'writein': votes|None,
    'total': votes}} in ballot order."""
    out = {}
    cur = None
    lines = []
    for p in pages:
        lines += [l for l in p.splitlines() if l.strip()]
    for i, l in enumerate(lines):
        if l.startswith('Page:'):
            continue
        m = re.match(r'^(\S.*?)\s+\(Vote for (\d+)\)\s*$', l)
        if m:
            cur = {'vote_for': int(m.group(2)), 'rows': [], 'writein': None, 'total': None,
                   'title': m.group(1), 'in_cands': False, 'after_total': False,
                   'over': None, 'under': None}
            out[m.group(1)] = cur
            continue
        if cur is None:
            continue
        s = l.strip()
        m = re.match(r'^(Undervotes|Overvotes)\s+([\d,]+)$', s)
        if m and not cur['in_cands']:
            cur['under' if m.group(1) == 'Undervotes' else 'over'] = to_int(m.group(2))
            continue
        if s.startswith('Candidate'):
            cur['in_cands'] = True
            continue
        if not cur['in_cands'] or cur['after_total']:
            continue
        m = re.match(r'^Total Votes\s+([\d,]+)$', s)
        if m:
            cur['total'] = to_int(m.group(1))
            cur['after_total'] = True
            continue
        m = re.match(r'^Write-in\s+([\d,]+)\s+[\d.]+%$', s)
        if m:
            cur['writein'] = to_int(m.group(1))
            continue
        m = re.match(r'^(.*?)\s*\b(' + '|'.join(PARTIES) + r')\s+([\d,]+)\s+[\d.]+%$', s)
        if m:
            name, party, votes = m.groups()
            if not name:
                # name wrapped around the numbers: A / numbers / C  (or A / numbers)
                name = lines[i - 1].strip()
                nxt = lines[i + 1].strip() if i + 1 < len(lines) else ''
                nxt2 = lines[i + 2].strip() if i + 2 < len(lines) else ''
                if nxt and not re.search(r'\d', nxt) and not NUMONLY.match(nxt2):
                    name = f'{name} {nxt}'
            cur['rows'].append((name.strip(), party, to_int(votes)))
    return out


def split_choice(title, name, party):
    """-> (party, candidate) for a summary row."""
    m = re.search(r'(?:^|, | )(YES|NO)$', name)
    is_measure = m is not None and (party == 'NON' and (name in ('YES', 'NO') or ', ' in name
                                                        or name.endswith((' YES', ' NO'))))
    if is_measure:
        return '', m.group(1).title()
    return ('' if party == 'NON' else party), flip_name(name)


# --- precinct list -----------------------------------------------------------

def parse_list(pages):
    """-> {id: (name, registered, cast)}."""
    out = {}
    lines = []
    for p in pages:
        lines += p.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        m = re.match(r'^(\d{4}) (.+?)\s{2,}([\d,]+)\s+([\d,]+)\s+(?:[\d.]+%|N/A)$', s)
        if m:
            out[m.group(1)] = (re.sub(r'\s+', ' ', m.group(2)), to_int(m.group(3)), to_int(m.group(4)))
        else:
            m = re.match(r'^(\d{4}) ([^\d].*?)\s*$', s)       # wrapped name
            if m and i + 2 < len(lines):
                nums = re.match(r'^([\d,]+)\s+([\d,]+)\s+(?:[\d.]+%|N/A)$', lines[i + 1].strip())
                if nums:
                    name = m.group(2)
                    nxt = lines[i + 2].strip()
                    if nxt and not re.match(r'^(\d{4}\b|Page:)', nxt):
                        name += ' ' + nxt
                    out[m.group(1)] = (re.sub(r'\s+', ' ', name), to_int(nums.group(1)),
                                       to_int(nums.group(2)))
                    i += 2
        i += 1
    return out


# --- statement of votes cast --------------------------------------------------

TOK = re.compile(PCT + '|' + NUM + '|N/A')


def row_tokens(text):
    return TOK.findall(text)


def strip_name(rest):
    """Drop the precinct name that starts a segment (name ends at a 2+ space gap or
    the end of the segment) and return the tokens that follow."""
    m = re.match(r'^\s*(\S+(?: \S+)*)(?:\s{2,}|$)', rest)
    return rest[m.end():] if m else rest


def parse_sov(pages, errors):
    """-> contests: ordered list of (title, vote_for, {id: [stats|None, tokens]})."""
    contests = []
    cur = None
    for pi, p in enumerate(pages):
        lines = p.splitlines()
        for i, l in enumerate(lines):
            m = re.match(r'^(\S.*?)\s*\(Vote for (\d+)\)\s+\*{4} - Insufficient', l)
            if m:
                cur = (m.group(1).strip(), int(m.group(2)), {})
                contests.append(cur)
        if cur is None:
            continue
        rows = cur[2]
        for i, l in enumerate(lines):
            m = re.match(r'^\s*(\d{4}) ', l)
            if not m:
                continue
            pid = m.group(1)
            body = l.strip()
            j = body.find(pid + ' ', 5)
            if j > 0:                                     # left page: stats, then the right half
                left, right = body[:j], body[j:]
                stats = row_tokens(strip_name(left[5:]))
                if len(stats) < 4 and i + 1 < len(lines):  # wrapped precinct name: numbers below
                    nxt = lines[i + 1].strip()
                    if nxt and re.fullmatch(r'(?:' + NUM + r'\s*)+', nxt):
                        stats = row_tokens(nxt)
                toks = row_tokens(strip_name(right[5:]))
                if len(stats) != 4:
                    errors.append(f'{cur[0]} {pid}: stats {stats}')
                entry = rows.setdefault(pid, [None, []])
                entry[0] = stats
                entry[1] += toks
            else:                                          # right page (or single-column)
                toks = row_tokens(strip_name(body[5:]))
                entry = rows.setdefault(pid, [None, []])
                entry[1] += toks
    return contests


# --- assembling -----------------------------------------------------------------

def main():
    errors, notes = [], []
    pages = read_pages()
    summary = parse_summary(pages[SUMMARY_PAGES[0] - 1:SUMMARY_PAGES[1]])
    plist = parse_list(pages[LIST_PAGES[0] - 1:LIST_PAGES[1]])
    contests = parse_sov(pages[SOV_PAGES[0] - 1:SOV_PAGES[1]], errors)
    print(f'{len(summary)} summary contests, {len(plist)} precincts, {len(contests)} SOV contests',
          file=sys.stderr)

    rv_total = sum(v[1] for v in plist.values())
    bc_total = sum(v[2] for v in plist.values())
    if (rv_total, bc_total) != (TOTAL_RV, TOTAL_BC):
        errors.append(f'precinct list totals {rv_total}/{bc_total} != {TOTAL_RV}/{TOTAL_BC}')
    names = defaultdict(list)
    for pid, (nm, _, _) in plist.items():
        names[nm].append(pid)
    label = {}
    for nm, ids in names.items():
        for pid in ids:
            label[pid] = nm if len(ids) == 1 else f'{nm} ({pid})'

    out_rows = []
    sums = defaultdict(int)                 # (title, choice) -> parsed precinct sum
    suppressed = defaultdict(list)
    wi_short = []
    ou_off = []
    seen_ids = set()
    for title, vote_for, rows in contests:
        info = summary.get(title)
        if info is None:
            errors.append(f'{title}: not in summary')
            continue
        office, district = office_district(title)
        choices = [(split_choice(title, n, p), v) for n, p, v in info['rows']]
        has_wi = info['writein'] is not None
        ncols = len(choices) + (1 if has_wi else 0)
        csum = sum(v for _, v in choices)
        # Total Votes counts the Write-in column in some contests but not in others
        incl_wi = (True if has_wi and csum + info['writein'] == info['total']
                   else False if csum == info['total'] else None)
        for pid, (stats, toks) in sorted(rows.items()):
            if pid not in plist:
                errors.append(f'{title}: unknown precinct {pid}')
                continue
            seen_ids.add(pid)
            need = 2 * ncols + 1
            if toks and all(t == '0' for t in toks):      # zero-turnout row: bare zeros, no %
                vals, total_tok = ['0'] * ncols, '0'
            else:
                if len(toks) < need:
                    errors.append(f'{title} {pid}: only {len(toks)} tokens, need {need}')
                    continue
                vals = []
                for c in range(ncols):
                    v, pc = toks[2 * c], toks[2 * c + 1]
                    if not (pc.endswith('%') or pc == '****'):
                        errors.append(f'{title} {pid}: misaligned {toks[:need]}')
                        break
                    vals.append(v)
                else:
                    total_tok = toks[2 * ncols]
                if len(vals) != ncols:
                    continue
            if '****' in vals or total_tok == '****':
                suppressed[title].append(pid)
                if not all(v == '****' for v in vals) or total_tok != '****':
                    errors.append(f'{title} {pid}: partially suppressed {vals} {total_tok}')
                for ((party, cand), _), v in zip(choices, vals):
                    out_rows.append((label[pid], office, district, party, cand, '****'))
                if has_wi:
                    out_rows.append((label[pid], office, district, '', 'Write-in', '****'))
                if stats and len(stats) == 4:
                    out_rows.append((label[pid], office, district, '', 'Over Votes', '****'))
                    out_rows.append((label[pid], office, district, '', 'Under Votes', '****'))
                continue
            vals = [to_int(v) for v in vals]
            total = to_int(total_tok)
            cands = sum(vals[:len(choices)])
            wi = vals[-1] if has_wi else 0
            if incl_wi is False:
                ok = total == cands
            else:                   # Total Votes may be a few short of candidates + Write-in
                ok = cands <= total <= cands + wi
            if not ok:
                errors.append(f'{title} {pid}: candidates {cands} (+ write-in {wi}) != '
                              f'Total Votes {total}')
                continue
            if incl_wi is not False and total != cands + wi:
                wi_short.append((title, pid, cands + wi - total))
            for ((party, cand), _), v in zip(choices, vals):
                out_rows.append((label[pid], office, district, party, cand, v))
                sums[(title, party, cand)] += v
            if has_wi:
                out_rows.append((label[pid], office, district, '', 'Write-in', wi))
                sums[(title, '', 'Write-in')] += wi
            if stats and len(stats) == 4:
                under_t, over_t = stats[2], stats[3]
                for nm, tok in (('Over Votes', over_t), ('Under Votes', under_t)):
                    if tok == '****':
                        out_rows.append((label[pid], office, district, '', nm, '****'))
                    else:
                        out_rows.append((label[pid], office, district, '', nm, to_int(tok)))
                        sums[(title, '', nm)] += to_int(tok)
                if '****' not in (under_t, over_t) and stats[0] != '****' \
                        and total + to_int(under_t) + to_int(over_t) != vote_for * to_int(stats[0]):
                    ou_off.append((title, pid, total + to_int(under_t) + to_int(over_t) - vote_for * to_int(stats[0])))
        # contest-level cross-check against the countywide summary
        short = {}
        for ((party, cand), v) in choices:
            short[(party, cand)] = v - sums[(title, party, cand)]
        if has_wi:
            short[('', 'Write-in')] = info['writein'] - sums[(title, '', 'Write-in')]
        for key_, nm in (('over', 'Over Votes'), ('under', 'Under Votes')):
            if info.get(key_) is not None:
                short[('', nm)] = info[key_] - sums[(title, '', nm)]
        bad = {k: d for k, d in short.items() if d != 0}
        if bad and not suppressed.get(title):
            errors.append(f'{title}: precinct sums differ from summary with no suppressed '
                          f'precincts: {bad}')
        elif any(d < 0 for d in bad.values()):
            errors.append(f'{title}: precinct sums exceed summary: {bad}')
        if suppressed.get(title):
            notes.append((title, len(suppressed[title]), sum(bad.values()) if bad else 0))

    for title in summary:
        if title not in {c[0] for c in contests}:
            errors.append(f'{title}: in summary but not in the precinct report')

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    present = {r[0] for r in out_rows}
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes'])
        n = 0
        for pid in sorted(plist):
            nm, rv, bc = plist[pid]
            if label[pid] not in present and not (rv or bc):
                continue
            w.writerow([COUNTY, label[pid], 'Registered Voters', '', '', '', rv])
            w.writerow([COUNTY, label[pid], 'Ballots Cast', '', '', '', bc])
            n += 2
        for r in sorted(out_rows, key=lambda r: (r[0],)):   # stable: contest order kept
            w.writerow([COUNTY, *r])
            n += 1
    print(f'wrote {n} rows to {OUT}')
    print(f'{sum(k for _, k, _ in notes)} precinct/contest rows suppressed ("****") across '
          f'{len(notes)} contests', file=sys.stderr)
    if ou_off:
        print(f'note: {len(ou_off)} precinct/contest rows where Total Votes + Overvotes + Undervotes '
              f'differs from vote-for x Times Cast (printed as is)', file=sys.stderr)
    for t, pid, d in wi_short:
        print(f'note: {t} precinct {pid}: Total Votes is {d} below candidates + Write-in '
              f'(printed as is)', file=sys.stderr)
    for e in errors[:80]:
        print('VALIDATION ERROR:', e, file=sys.stderr)
    print(f'{len(errors)} validation errors')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
