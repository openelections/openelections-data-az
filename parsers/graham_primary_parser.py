"""Graham 2026 primary (2026-07-21): countywide Summary Results Report (scanned PDF pp. 12-31;
the PDF has no precinct results) -> 2026/counties/20260721__az__primary__graham__county.csv
Columns: TOTAL, Election Day, Early, Provisional, Late Early. OCR (tesseract TSV, 300 dpi, cached in
~/.cache/openelections-az/graham_primary/h-NN.tsv) is checked against: candidates+write-ins = Total
Votes Cast, TVC+over+under = Contest Totals, and each vote-method column adding to TOTAL.
Run from the repo root."""
import csv, os, re, sys

CACHE = os.path.expanduser("~/.cache/openelections-az/graham_primary")
OUT = "2026/counties/20260721__az__primary__graham__county.csv"
EDGES = [852, 1173, 1332, 1491, 1651]       # right edges: TOTAL, Election Day, Early, Provisional, Late Early
PARTIES = ("REP", "DEM", "LBT", "GRN", "NOL")
FIX = {(13, "REP State Senator Dist. 19", "Write-In Totals"): [17, 2, 15, 0, 0]}                                      # (page, contest, label) -> list of 5 values, read from the images


def lines_of(path):
    rows = [l.rstrip("\n").split("\t") for l in open(path)][1:]
    ws = []
    for r in rows:
        if len(r) < 12 or not r[11].strip() or float(r[10]) < 0:
            continue
        ws.append((int(r[6]), int(r[7]), int(r[8]), int(r[9]), r[11].strip()))
    ws.sort(key=lambda w: w[1])
    out = []
    for w in ws:
        if out and abs(w[1] - out[-1][0]) < 14:
            out[-1][1].append(w)
        else:
            out.append([w[1], [w]])
    return [sorted(g, key=lambda w: w[0]) for _, g in out]


def tonum(s):
    s = s.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1").replace("|", "1")
    s = re.sub(r"[^\d]", "", s)
    return int(s) if s else None


NAMES = {"El! Crane": "Eli Crane"}          # OCR misreads of names


def proper(name):
    last, first = [x.strip() for x in name.split(",", 1)] if "," in name else ("", name)
    s = f"{first} {last}".strip()
    s = " ".join(w.capitalize() if not w.startswith(('"', "(")) else w.capitalize() for w in s.split())
    s = re.sub(r"\"(\w)", lambda m: '"' + m.group(1).upper(), s)
    s = re.sub(r"\bMc(\w)", lambda m: "Mc" + m.group(1).upper(), s)
    s = re.sub(r"'(\w)", lambda m: "'" + m.group(1).upper(), s)
    return NAMES.get(s, s)


def office_of(t):
    party = ""
    m = re.match(r"^(REP|DEM|LBT|GRN|NOL)\s+(.*)$", t)
    if m:
        party, t = m.groups()
    for pat, off in ((r"U\.S\. Rep(?:resentative)? in Congress Dist\. (\d+)", "U.S. House"),
                     (r"State Senator Dist\. (\d+)", "State Senate"),
                     (r"State Representative Dist\. (\d+)", "State Representative")):
        m = re.match(pat, t)
        if m:
            return party, off, m.group(1)
    m = re.match(r"(Town|City) of ([\w ]+?) Council Member", t)
    if m:
        return party, "Councilmember", f"{m.group(1)} of {m.group(2)}"
    return party, t, ""


def parse():
    contests = []
    for pg in range(12, 32):
        ls = lines_of(f"{CACHE}/h-{pg}.tsv")
        edges = page_edges(ls)
        cur = None
        for i, g in enumerate(ls):
            text = " ".join(w[4] for w in g)
            if g[0][4] == "Vote" and g[1][4] == "For" and i:
                t = " ".join(w[4] for w in ls[i - 1])
                cur = {"title": t, "page": pg, "rows": []}
                contests.append(cur)
                continue
            if cur is None or i + 1 < len(ls) and ls[i + 1][0][4] == "Vote" and ls[i + 1][1][4] == "For":
                continue
            label = " ".join(w[4] for w in g if w[0] + w[2] < 700 and not re.fullmatch(r"[\d,]+|\d+\.\d+%", w[4]))
            nums = [w for w in g if w[0] > 700 and re.fullmatch(r"[\dOolI|,]+", w[4])]
            if not label or label.startswith(("Vote For", "TOTAL", "Election", "Precincts", "Early", "Day")):
                continue
            if (not nums and "," not in label) or not re.search(r"[A-Za-z]", label):
                continue
            vals = [None] * 5
            for w in nums:
                r = w[0] + w[2]
                j = min(range(5), key=lambda j: abs(edges[j] - r))
                if abs(edges[j] - r) < 45:
                    vals[j] = tonum(w[4])
            if kind(label) == "cand" and "," not in label:
                continue                       # OCR junk
            cur["rows"].append((label, vals))
    return contests


def page_edges(ls):
    """Right edges of the five number columns on this page (scan offset varies a little)."""
    xs = sorted(w[0] + w[2] for g in ls for w in g if w[0] > 700 and re.fullmatch(r"[\d,]+", w[4]) and w[0] + w[2] < 1800 and not (940 < w[0] + w[2] < 1060 and False))
    cl = []
    for x in xs:
        if cl and x - cl[-1][-1] < 40:
            cl[-1].append(x)
        else:
            cl.append([x])
    cl = [c for c in cl if len(c) >= 4]
    cen = [sorted(c)[len(c) // 2] for c in cl]
    if len(cen) == 5:
        return cen
    # fall back: shift the default edges by the median offset of clusters nearest to them
    off = sorted(c - min(EDGES, key=lambda e: abs(e - c)) for c in cen)
    d = off[len(off) // 2] if off else 0
    return [e + d for e in EDGES]


def kind(label):
    l = label.lower()
    if l.startswith("write"): return "write"
    if l.startswith("total votes"): return "tvc"
    if l.startswith("overv"): return "over"
    if l.startswith("undervote"): return "under"
    if l.startswith("contest tot"): return "ct"
    return "cand"


def propagate(rows):
    """Fill None cells that an identity pins down (row: TOTAL = methods; column sums)."""
    ch = True
    while ch:
        ch = False
        cons = []
        for k, l, v in rows:
            cons.append([(v, 0, 1)] + [(v, j, -1) for j in (1, 2, 3, 4)])
        for j in range(5):
            cs = [v for k, l, v in rows if k in ("cand", "write")]
            tv = [v for k, l, v in rows if k == "tvc"]
            ov = [v for k, l, v in rows if k == "over"]
            un = [v for k, l, v in rows if k == "under"]
            ct = [v for k, l, v in rows if k == "ct"]
            if tv:
                cons.append([(v, j, 1) for v in cs] + [(tv[0], j, -1)])
            if tv and ov and un and ct:
                cons.append([(tv[0], j, 1), (ov[0], j, 1), (un[0], j, 1), (ct[0], j, -1)])
        for c in cons:
            nn = [(v, j, sg) for v, j, sg in c if v[j] is None]
            if len(nn) == 1:
                v0, j0, sg0 = nn[0]
                tot = sum(sg * v[j] for v, j, sg in c if v[j] is not None)
                val = -tot * sg0
                if val >= 0:
                    v0[j0] = val
                    ch = True


def consistent(rows):
    for k, l, v in rows:
        if None in v or v[0] != sum(v[1:]):
            return False
    for j in range(5):
        cs = sum(v[j] for k, l, v in rows if k in ("cand", "write"))
        d = {k: v[j] for k, l, v in rows if k in ("tvc", "over", "under", "ct")}
        if set(d) != {"tvc", "over", "under", "ct"} or cs != d["tvc"] or d["tvc"] + d["over"] + d["under"] != d["ct"]:
            return False
    return True


def repair(rows, title):
    """Smallest set (<=3) of cells whose blanking lets the identities restore a consistent grid."""
    import itertools, copy
    if consistent(rows):
        return rows
    cells = [(i, j) for i in range(len(rows)) for j in range(5)]
    for n in (1, 2, 3):
        sols = []
        for sub in itertools.combinations(cells, n):
            r = [(k, l, list(v)) for k, l, v in rows]
            for i, j in sub:
                r[i][2][j] = None
            propagate(r)
            if consistent(r):
                sols.append((sub, r))
        if sols:
            vals = {tuple(tuple(v) for _, _, v in r) for _, r in sols}
            if len(vals) == 1:
                sub, r = sols[0]
                for i, j in sub:
                    if rows[i][2][j] != r[i][2][j]:
                        print("  fixed", title, rows[i][1], "col", j, rows[i][2][j], "->", r[i][2][j])
                return r
            print("  AMBIGUOUS", title, n, len(vals))
            return rows
    return rows


def main():
    out, bad = [], 0
    for c in parse():
        party, office, dist = office_of(c["title"])
        rows = [(kind(l), l, v) for l, v in c["rows"]]
        for i, (k, l, v) in enumerate(rows):
            if (c["page"], c["title"], l) in FIX:
                rows[i] = (k, l, FIX[(c["page"], c["title"], l)])
        for _k, _l, _v in rows:
            _v[:] = list(_v)
        propagate(rows)
        rows = repair(rows, c["page"] and f'{c["page"]} {c["title"]}')
        for j in range(5):                     # repair a single missing cell per column by identities
            def col(k): return [r[2][j] for r in rows if r[0] == k]
            cand = [r[2][j] for r in rows if r[0] in ("cand", "write")]
            tvc, over, under, ct = (col(k) for k in ("tvc", "over", "under", "ct"))
            if None in cand + tvc + over + under + ct or not tvc:
                pass
        for j in range(5):
            cand = [r[2][j] for r in rows if r[0] in ("cand", "write")]
            tv = [r[2][j] for r in rows if r[0] == "tvc"]
            ov = [r[2][j] for r in rows if r[0] == "over"]
            un = [r[2][j] for r in rows if r[0] == "under"]
            ct = [r[2][j] for r in rows if r[0] == "ct"]
            ok = (tv and ov and un and ct and None not in cand + tv + ov + un + ct and sum(cand) == tv[0]
                  and tv[0] + ov[0] + un[0] == ct[0])
            if not ok:
                bad += 1
                print("BAD", c["page"], c["title"], "col", j, cand, tv, ov, un, ct)
        if True:                                # method columns sum to TOTAL
            for k, l, v in rows:
                if k in ("cand", "write", "tvc") and None not in v and v[0] != sum(v[1:]):
                    bad += 1
                    print("SUM", c["page"], c["title"], l, v)
        for k, l, v in rows:
            if k == "cand":
                out.append((office, dist, party, proper(l), v))
            elif k == "write":
                out.append((office, dist, party, "Write-in", v))
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("county,office,district,party,candidate,votes,election_day,early_voting,late_early_voting,provisional".split(","))
        # registered voters (Recorder's canvass, p. 35 total of active voters) and ballots cast (sum of the
        # party contest totals in the statewide county file: REP 4,016 + DEM 1,290 + LBT 14 + GRN 3 + NOL 51)
        w.writerow(["Graham", "Registered Voters", "", "", "", 22743, "", "", "", ""])
        w.writerow(["Graham", "Ballots Cast", "", "", "", 5377, "", "", "", ""])
        for o, d, p, n, v in out:
            w.writerow(["Graham", o, d, p, n, v[0], v[1], v[2], v[4], v[3]])
    print(len(out), "rows;", bad, "problems")
    sys.exit(1 if bad else 0)


main()
