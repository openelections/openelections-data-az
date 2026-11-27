#!/usr/bin/env python3
"""Graham 2026 primary (2026-07-21) precinct results from the county's Precinct Summary
(text-layer Clarity PDF, 428 pages: one page per precinct per ~contest group) ->
2026/counties/20260721__az__primary__graham__precinct.csv

Reuses general_clarity_parser: contest titles carry the party ("REP Governor"), so the
party is encoded into the office while parsing and split out afterwards. Columns printed:
TOTAL, VOTE %, Election Day, Early, Provisional, Late Early. Over/Under votes are dropped
(primary files don't carry them). Validates candidates (+ write-ins) = Total Votes Cast per
precinct and contest, and the precinct sums against the county Summary Results Report
(graham_primary_parser.py output). Run from the repo root."""
import csv, os, re, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import general_clarity_parser as g

PDF = os.path.expanduser("~/code/openelections-sources-az/2026/primary/2026_Primary_Canvass_Graham-Statement.pdf")
OUT = "2026/counties/20260721__az__primary__graham__precinct.csv"
CFG = dict(county="Graham", methods=["election_day", "early_voting", "provisional", "late_early_voting"],
           pct=True, party_prefix=False, banner_end="Graham County, State of Arizona", unit=lambda r: r)

_orig = g.normalize_office


def norm(title):
    m = re.match(r"^(REP|DEM|LBT|GRN|NOL) (.*)$", title.strip())
    party, t = m.groups() if m else ("", title)
    t = re.sub(r"U\.S\. Rep in Congress", "U.S. Representative in Congress", t)
    office, dist = _orig(t)
    return (f"{party}|{office}", dist)


g.normalize_office = norm


def main():
    errors = []
    pages = g.pdf_pages(PDF)
    pages = [re.sub(r"^.*?Graham County, State of Arizona[^\n]*\n", "Graham County, State of Arizona\n", p, count=1, flags=re.S) for p in pages]
    rows, totals, stats = g.parse_pages(pages, CFG, errors)
    g.validate(rows, totals, stats, CFG, errors)
    # split party out of the office; drop over/under votes
    out = defaultdict(dict)
    for unit, crow in rows.items():
        for (o, d, p, c), v in crow.items():
            if c in ("Over Votes", "Under Votes"):
                continue
            party, office = o.split("|", 1)
            out[unit][(office, d, party, c)] = v
    # compare with the county report
    cty = {}
    for r in csv.DictReader(open("2026/counties/20260721__az__primary__graham__county.csv")):
        cty[(r["office"], r["district"], r["party"], r["candidate"])] = int(r["votes"])
    got = defaultdict(int)
    for crow in out.values():
        for k, v in crow.items():
            got[k] += v[0]
    for k, v in cty.items():
        if k[0] in ("Registered Voters", "Ballots Cast"):
            continue
        if got.get(k) != v:
            errors.append(f"county report mismatch {k}: precincts {got.get(k)} != county {v}")
    for k in got:
        if k not in cty and got[k]:
            errors.append(f"not in county report: {k} = {got[k]}")
    use = ["election_day", "early_voting", "provisional", "late_early_voting"]
    idx = {m: 1 + CFG["methods"].index(m) for m in use}
    n = 0
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["county", "precinct", "office", "district", "party", "candidate", "votes"] + use)
        for unit in sorted(out):
            s = stats[unit]
            w.writerow(["Graham", unit, "Registered Voters", "", "", "", s["rv"], "", "", "", ""])
            w.writerow(["Graham", unit, "Ballots Cast", "", "", "", s["bc"][0]] + [s["bc"][idx[m]] for m in use])
            w.writerow(["Graham", unit, "Ballots Cast - Blank", "", "", "", s["blank"][0]] + [s["blank"][idx[m]] for m in use])
            n += 3
            for (o, d, p, c), v in out[unit].items():
                w.writerow(["Graham", unit, o, d, p, c.strip(), v[0]] + [v[idx[m]] for m in use])
                n += 1
    print(f"wrote {n} rows for {len(out)} precincts to {OUT}")
    for e in errors[:40]:
        print("VALIDATION ERROR:", e, file=sys.stderr)
    print(len(errors), "validation errors")
    sys.exit(1 if errors else 0)


main()
