"""Merge the 2026 primary county precinct files into one statewide precinct file.

python3 parsers/statewide_primary_precinct_generator.py   (from the repo root)
Writes 2026/20260721__az__primary__precinct.csv with the statewide-scope contests only: Registered Voters,
Ballots Cast, Ballots Cast - Blank, U.S. House, Governor and the other statewide offices, State Senate /
State Representative.  County and local contests (Clerk of the Superior Court, Recorder, judges, JP,
constable, councils, mayors, school boards, committeemen...) stay in the county files.  Counties without
vote-method columns (Coconino, Gila, La Paz, Navajo) get blanks.
"""
import csv
import glob
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / '2026/20260721__az__primary__precinct.csv'
COLS = ['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes',
        'election_day', 'early_voting', 'provisional', 'late_early_voting']
OFFICES = {'Registered Voters', 'Ballots Cast', 'Ballots Cast - Blank', 'U.S. House', 'Governor',
           'State Senate', 'State Representative', 'Secretary of State', 'Attorney General', 'State Treasurer',
           'Superintendent of Public Instruction', 'State Mine Inspector', 'Corporation Commissioner'}

rows = []
for f in sorted(glob.glob(str(ROOT / '2026/counties/20260721__az__primary__*__precinct.csv'))):
    n = 0
    with open(f, newline='') as fh:
        for r in csv.DictReader(fh):
            if r['office'] in OFFICES:
                rows.append([r.get(c, '') or '' for c in COLS])
                n += 1
    print(Path(f).name, n)
with open(OUT, 'w', newline='') as fh:
    w = csv.writer(fh, lineterminator='\n')
    w.writerow(COLS)
    w.writerows(rows)
print(len(rows), 'rows ->', OUT)
