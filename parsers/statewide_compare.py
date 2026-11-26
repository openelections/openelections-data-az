"""Compare the statewide canvass county file with rollups of the county precinct files.

python3 parsers/statewide_compare.py [county ...]
Prints every (county, contest, candidate) where the precinct sum differs from the statewide canvass.
"""
import csv
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / '2026/counties'
SW = ROOT / '2026/20261103__az__general__county.csv'


def norm(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'[^a-z ]', ' ', s)
    return ' '.join(w for w in s.split() if w not in ('jr', 'sr', 'ii', 'iii', 'iv'))


def last(s):
    w = norm(s).split()
    return w[-1] if w else ''


def load_sw():
    sw = defaultdict(int)      # (county, office, district) -> {cand: votes}
    d = defaultdict(lambda: defaultdict(dict))
    wi = defaultdict(int)
    for r in csv.DictReader(open(SW)):
        key = (r['county'], r['office'], r['district'])
        v = int(r['votes'])
        d[key][(r['party'], r['candidate'])] = v
    return d


def rollup(county):
    f = D / f"20261103__az__general__{county.lower().replace(' ', '_')}__precinct.csv"
    acc = defaultdict(lambda: defaultdict(int))
    sup = defaultdict(lambda: defaultdict(int))
    for r in csv.DictReader(open(f)):
        key = (county, r['office'], r['district'])
        v = r['votes']
        c = r['candidate']
        if v.strip() == '****':
            sup[key][c] += 1
            continue
        acc[key][c] += int(v)
    return acc, sup


def main(counties):
    sw = load_sw()
    nmiss = 0
    suppressed = []
    for cty in counties:
        acc, sup = rollup(cty)
        # index statewide contests for this county
        swk = {k: v for k, v in sw.items() if k[0] == cty}
        seen = set()
        for k, cands in sorted(swk.items()):
            if k[1] in ('Registered Voters', 'Ballots Cast'):
                pr = acc.get((cty, k[1], ''), {})
                pv = sum(pr.values())
                tv = list(cands.values())[0]
                if pv != tv and not sup.get((cty, k[1], '')):
                    print(f'DIFF {cty} {k[1]}: precincts {pv} statewide {tv}')
                continue
            # find matching precinct contest(s): same office+district
            cand_keys = [pk for pk in acc if pk[1] == k[1] and (pk[2].strip() == k[2].strip() if k[1] != 'Judicial Retention' else norm(pk[2]) == norm(k[2]))]
            if k[1] == 'Judicial Retention' and not cand_keys:
                import difflib
                cand_keys = [pk for pk in acc if pk[1] == k[1] and difflib.SequenceMatcher(None, last(pk[2]), last(k[2])).ratio() > 0.85]
            if not cand_keys:
                print(f'MISSING-IN-PRECINCT {cty} {k[1]} {k[2]}')
                nmiss += 1
                continue
            pk = cand_keys[0]
            seen.add(pk)
            pr = acc[pk]
            swwi = 0
            for (party, name), v in cands.items():
                n = norm(name)
                m = [c for c in pr if norm(c) == n] or [c for c in pr if last(c) == last(name) and last(name)]
                if name in ('Yes', 'No'):
                    m = [c for c in pr if c.lower().split('/')[0].strip() == name.lower()]
                if not m:
                    swwi += v          # named write-in: compare to 'Write-in' total
                    continue
                if pr[m[0]] != v:
                    if cty == 'Maricopa' and sup.get(pk) and pr[m[0]] < v:
                        suppressed.append((k, name, v - pr[m[0]]))
                        continue
                    print(f'DIFF {cty} {k[1]} {k[2]} | {name}: precincts {pr[m[0]]} statewide {v}')
            wr = [c for c in pr if c.lower().replace('-', '') in ('writein', 'write in')]
            if wr or swwi:
                pw = pr[wr[0]] if wr else 0
                if pw < swwi:
                    print(f'DIFF {cty} {k[1]} {k[2]} | Write-in: precincts {pw} < statewide named write-ins {swwi}')
            # precinct candidates not in statewide
            swnames = {norm(n) for (_, n) in cands} | {last(n) for (_, n) in cands}
            for c in pr:
                if c in ('Over Votes', 'Under Votes', 'Write-in', 'Registered Voters', 'Ballots Cast', '') or c.lower().split('/')[0].strip() in ('yes', 'no'):
                    continue
                if norm(c) not in swnames and last(c) not in swnames and pr[c]:
                    print(f'EXTRA-IN-PRECINCT {cty} {k[1]} {k[2]} | {c}: {pr[c]}')
        # statewide-level contests present in precinct but not in statewide (state/federal only)
        for pk in acc:
            if pk in seen or pk[1] not in ('U.S. House', 'Governor', 'State Senate', 'State Representative', 'Secretary of State',
                                           'Attorney General', 'State Treasurer', 'Superintendent of Public Instruction',
                                           'State Mine Inspector', 'Corporation Commissioner'):
                continue
            if any(v for v in acc[pk].values()):
                print(f'MISSING-IN-STATEWIDE {pk[0]} {pk[1]} {pk[2]}')
    if suppressed:
        print(f'Maricopa: {len(suppressed)} candidate totals fall short of the canvass by {min(x[2] for x in suppressed)}-{max(x[2] for x in suppressed)} votes (precinct rows printed as **** are not in the rollup)')
    print('done')


if __name__ == '__main__':
    cs = sys.argv[1:] or ['Apache', 'Cochise', 'Coconino', 'Gila', 'Graham', 'Greenlee', 'La Paz', 'Maricopa', 'Mohave',
                          'Navajo', 'Pima', 'Pinal', 'Santa Cruz', 'Yavapai', 'Yuma']
    main(cs)
