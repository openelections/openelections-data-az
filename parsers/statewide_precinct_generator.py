"""Merge the 2026 general county precinct files into one statewide precinct file.

python3 parsers/statewide_precinct_generator.py   (from the repo root)
Writes 2026/20261103__az__general__precinct.csv with the statewide contests only: Registered Voters,
Ballots Cast, U.S. House, Governor and the other statewide offices, State Senate / State Representative,
the statewide propositions (141-144, 316-320) and Judicial Retention.  Local contests are left in the county
files.  Counties without vote-method columns (Gila, Maricopa, Mohave, Navajo) get blanks.
"""
import csv
import glob
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / '2026/20261103__az__general__precinct.csv'
COLS = ['county', 'precinct', 'office', 'district', 'party', 'candidate', 'votes',
        'election_day', 'early_voting', 'provisional', 'late_early_voting']
OFFICES = {'Registered Voters', 'Ballots Cast', 'U.S. House', 'Governor', 'State Senate', 'State Representative',
           'Secretary of State', 'Attorney General', 'State Treasurer', 'Superintendent of Public Instruction',
           'State Mine Inspector', 'Corporation Commissioner', 'Judicial Retention'}
STATEWIDE_PROP = re.compile(r'^Proposition (141|142|144|316|317|318|319|320)$')


def keep(r):
    o = r['office']
    if o in OFFICES or STATEWIDE_PROP.match(o):
        # Judicial Retention: only the statewide-printed judges' contests exist under that office already
        return True
    return False


rows = []
for f in sorted(glob.glob(str(ROOT / '2026/counties/20261103__az__general__*__precinct.csv'))):
    n = 0
    with open(f, newline='') as fh:
        for r in csv.DictReader(fh):
            if keep(r):
                rows.append([r.get(c, '') or '' for c in COLS])
                n += 1
    print(Path(f).name, n)
with open(OUT, 'w', newline='') as fh:
    w = csv.writer(fh, lineterminator='\n')
    w.writerow(COLS)
    w.writerows(rows)
print(len(rows), 'rows ->', OUT)
