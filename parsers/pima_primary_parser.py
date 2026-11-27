#!/usr/bin/env python3
"""Pima 2026 primary (2026-07-21) precinct results from the county's Statement of Votes Cast
(text-layer Clarity PDF; precinct pages start at PDF p. 212, countywide Summary Results pp. 169-210)
-> 2026/counties/20260721__az__primary__pima__precinct.csv

Reuses general_clarity_parser; contest titles carry the party ("DEM Governor") so the party is
encoded into the office while parsing and split out afterwards. Columns printed: TOTAL, Election Day,
Early, Provisional. Over/Under votes are dropped (primary files don't carry them). Validates candidates
(+ write-ins) = Total Votes Cast per precinct and contest, and the precinct sums against the county
Summary Results Report. Run from the repo root."""
import csv, os, re, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(__file__))
import general_clarity_parser as g

PDF = os.path.expanduser("~/code/openelections-sources-az/2026/primary/Pima AZ 2026 Primary Official Canvass.pdf")
OUT = "2026/counties/20260721__az__primary__pima__precinct.csv"
BANNER = "County of Pima, State of Arizona"
CFG = dict(county="Pima", methods=["election_day", "early_voting", "provisional"], pct=False, party_prefix=False,
           banner_end=BANNER, unit=lambda r: re.search(r"\d+", r).group())

_orig = g.normalize_office


def norm(title):
    m = re.match(r"^(REP|DEM|LBT|GRN|NOL) (.*)$", title.strip())
    party, t = m.groups() if m else ("", title)
    t = re.sub(r"\s+", " ", t)
    if (m := re.fullmatch(r"U\.S\. Representative in Congress District (\d+)", t)):
        office, dist = "U.S. House", m.group(1)
    elif (m := re.fullmatch(r"State Senator District (\d+)", t)):
        office, dist = "State Senate", m.group(1)
    elif (m := re.fullmatch(r"State Representative District (\d+)", t)):
        office, dist = "State Representative", m.group(1)
    elif (m := re.fullmatch(r"Board of Supervisors District (\d+)", t)):
        office, dist = "Board of Supervisors", m.group(1)
    elif (m := re.fullmatch(r"(Justice of the Peace|Constable) Precinct (\d+)", t)):
        office, dist = m.group(1), f"Justice Prec. {m.group(2)}"      # as in the 2026 general file
    elif (m := re.fullmatch(r"Council Member - (?:(Town|City) of )?(.+?)(?: City of South Tucson)?", t)) or \
            (m := re.fullmatch(r"Council Member - (.+)", t)):
        name = re.sub(r"^(Town|City) of ", "", m.group(m.lastindex)).replace(" City of South Tucson", "")
        kind = "City" if "South Tucson" in t else "Town"
        office, dist = "Councilmember", f"{kind} of {name}"
    elif (m := re.fullmatch(r"Mayor - (?:Town of )?(.+)", t)) or (m := re.fullmatch(r"Mayor (.+)", t)):
        office, dist = "Mayor", f"Town of {m.group(1)}"
    elif (m := re.fullmatch(r"Precinct Committeeman, Prec\. (\d+) Prec\. \d+", t)):
        office, dist = "Precinct Committeeman", m.group(1)
    elif t == "PROPOSITION 420":
        office, dist = "Proposition 420", "Town of Sahuarita"       # General Plan ratification (p. 147)
    else:
        office, dist = _orig(t)
    return (f"{party}|{office}", dist)


g.normalize_office = norm


def clean(pages):
    return [re.sub(r"^.*?County of Pima, State of Arizona[^\n]*\n", BANNER + "\n", p, count=1, flags=re.S) for p in pages]


def split(rows):
    out = defaultdict(dict)
    for unit, crow in rows.items():
        for (o, d, p, c), v in crow.items():
            if c in ("Over Votes", "Under Votes"):
                continue
            party, office = o.split("|", 1)
            out[unit][(office, d, party, c)] = v
    return out


def main():
    errors = []
    pages = clean(g.pdf_pages(PDF, 212, None))
    rows, totals, stats = g.parse_pages(pages, CFG, errors)
    g.validate(rows, totals, stats, CFG, errors)
    out = split(rows)
    spages = clean(g.pdf_pages(PDF, 169, 210))
    srows, stotals, _ = g.parse_pages(spages, CFG, errors, unitless=True)
    sm = split(srows)["COUNTY"] if "COUNTY" in srows else {}
    got = defaultdict(int)
    for crow in out.values():
        for k, v in crow.items():
            got[k] += v[0]
    for k, v in sm.items():
        if got.get(k, 0) != v[0]:
            errors.append(f"summary mismatch {k}: precincts {got.get(k, 0)} != summary {v[0]}")
    for k in got:
        if k not in sm and got[k]:
            errors.append(f"not in summary: {k}")
    use = CFG["methods"]
    idx = {m: 1 + use.index(m) for m in use}
    n = 0
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["county", "precinct", "office", "district", "party", "candidate", "votes"] + use)
        for unit in sorted(out):
            s = stats[unit]
            w.writerow(["Pima", unit, "Registered Voters", "", "", "", s["rv"], "", "", ""])
            w.writerow(["Pima", unit, "Ballots Cast", "", "", "", s["bc"][0]] + [s["bc"][idx[m]] for m in use])
            w.writerow(["Pima", unit, "Ballots Cast - Blank", "", "", "", s["blank"][0]] + [s["blank"][idx[m]] for m in use])
            n += 3
            for (o, d, p, c), v in out[unit].items():
                w.writerow(["Pima", unit, o, d, p, c.strip(), v[0]] + [v[idx[m]] for m in use])
                n += 1
    print(f"wrote {n} rows for {len(out)} precincts to {OUT}")
    for e in errors[:40]:
        print("VALIDATION ERROR:", e, file=sys.stderr)
    print(len(errors), "validation errors")
    sys.exit(1 if errors else 0)


main()
