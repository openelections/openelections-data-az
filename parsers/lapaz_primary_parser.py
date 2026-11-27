"""La Paz 2026 primary (2026-07-21) precinct results from the text-layer
'Votes Cast - Precinct Report' PDF -> 2026/counties/20260721__az__primary__la_paz__precinct.csv

Header names are rotated text: words are assigned to the numeric column whose x-centre
is nearest; within a column they read by descending x (wrapped lines) then ascending top.
Run from the repo root."""
import csv, os, re, sys
import pdfplumber

SRC = os.path.expanduser("~/code/openelections-sources-az/2026/primary/2026_Primary_Canvass_La_Paz-PrecinctReport.pdf")
OUT = "2026/counties/20260721__az__primary__la_paz__precinct.csv"
PARTIES = {"REP", "DEM", "GRN", "LBT", "NOL"}
NUM = re.compile(r"^-?[\d,]+$")
PREC = re.compile(r"^\d{3}$")
KEYS = ("write-in", "unofficial", "assigned", "total votes", "overvotes", "undervotes", "contest total")


def num(s):
    return int(s.replace(",", ""))


def title_of(words):
    """Words above the 'VOTE FOR' line -> (party, office, district)."""
    vf = [w for w in words if w["text"] == "VOTE"]
    if not vf:
        return None
    y = vf[0]["top"]
    tt = [w["top"] for w in words if w["text"] == "Totals" and w["top"] < y]
    lo = max(tt) + 5 if tt else 55
    lines = {}
    for w in words:
        if lo < w["top"] < y - 1:
            lines.setdefault(round(w["top"]), []).append(w)
    t = " ".join(w["text"] for k in sorted(lines) for w in sorted(lines[k], key=lambda w: w["x0"]))
    t = re.sub(r"^(REP|DEM|GRN|LBT|NOL) \1 ", r"\1 ", t)
    t = re.sub(r"\s+La Paz County$", "", t)
    return t.strip()


def office_of(t):
    party = ""
    m = re.match(r"^(REP|DEM|GRN|LBT|NOL)\s+(.*)$", t)
    if m:
        party, t = m.groups()
    d = ""
    if (m := re.match(r"U\.S\. Representative in Congress Dist\. (\d+)", t)):
        return party, "U.S. House", m.group(1)
    if (m := re.match(r"State Senator- Dist\. (\d+)", t)):
        return party, "State Senate", m.group(1)
    if (m := re.match(r"State Representative- Dist\. (\d+)", t)):
        return party, "State Representative", m.group(1)
    if (m := re.match(r"Town of (\w+) Council Member", t)):
        return party, "Councilmember", "Town of " + m.group(1)
    return party, t, d


def cand_name(s):
    s = re.sub(r"\s+", " ", s).strip()
    if "," in s:
        last, first = s.split(",", 1)
        s = f"{first.strip()} {last.strip()}"
    return s


def main():
    pdf = pdfplumber.open(SRC)
    rows = []
    # statistics (page 1 total, page 2 blank)
    reg, bc, blank = {}, {}, {}
    for pn in (0, 1):
        for ln in pdf.pages[pn].extract_text().split("\n"):
            m = re.match(r"^(\d{3} [A-Za-z ]+?)\s+([\d,]+.*)$", ln)
            if not m:
                continue
            p, rest = m.groups()
            vals = rest.split()
            if pn == 0:
                reg[p] = num(vals[0]); bc[p] = num(vals[7])
            else:
                blank.setdefault(p, num(vals[0]))
    for p in reg:
        rows += [(p, "Registered Voters", "", "", "", reg[p]),
                 (p, "Ballots Cast", "", "", "", bc[p]),
                 (p, "Ballots Cast - Blank", "", "", "", blank[p])]
    bad = 0
    for pn in range(1, len(pdf.pages)):
        words = pdf.pages[pn].extract_words()
        t = title_of(words)
        if not t:
            continue
        party, office, dist = office_of(t)
        # data rows
        groups = []
        for w in sorted(words, key=lambda w: w["top"]):
            if groups and w["top"] - groups[-1][-1]["top"] < 4:
                groups[-1].append(w)
            else:
                groups.append([w])
        vtop = [w["top"] for w in words if w["text"] == "VOTE"][0]
        data = []
        for g in groups:
            if g[0]["top"] < vtop:
                continue
            ws = sorted(g, key=lambda w: w["x0"])
            if PREC.match(ws[0]["text"]) and ws[0]["x0"] < 30:
                name = " ".join(w["text"] for w in ws if w["x0"] < 150 and not NUM.match(w["text"]) or (w["x0"] < 40))
                nums = [w for w in ws if w["x0"] >= 150 and NUM.match(w["text"])]
                data.append((name, nums, ws[0]["top"]))
        if not data:
            continue
        top0 = data[0][2]
        centers = [(w["x0"] + w["x1"]) / 2 for w in data[0][1]]
        hdr = [w for w in words if w["top"] < top0 - 1 and w["x0"] > 150 and w["top"] > vtop]
        cols = [[] for _ in centers]
        for w in hdr:
            c = (w["x0"] + w["x1"]) / 2
            i = min(range(len(centers)), key=lambda j: abs(centers[j] - c))
            cols[i].append(w)
        names = []
        for ws in cols:
            ws.sort(key=lambda w: (-round(w["x0"] / 3), w["top"]))
            names.append(" ".join(w["text"] for w in ws))
        n = 0
        while n < len(names) and not any(k in names[n].lower() for k in KEYS):
            n += 1
        cands = [cand_name(x) for x in names[:n]]
        if not cands and not any("write-in" in x.lower() for x in names):
            continue
        # sanity: candidate columns must precede all keyword columns
        for p, nums, _ in data:
            v = [num(w["text"]) for w in nums]
            for c, x in zip(cands, v):
                rows.append((p, office, dist, party, c, x))
            if len(v) > n:
                rows.append((p, office, dist, party, "Write-in", v[n]))
        # checks vs. the Totals row when the full row is on the page
        tot = [d for d in data if d[0].startswith("Totals")]
        pr = [d for d in data if not d[0].startswith("Totals")]
        if tot:
            tv = [num(w["text"]) for w in tot[0][1]]
            for i in range(min(len(tv), n + 1)):
                s = sum(num(d[1][i]["text"]) for d in pr)
                if s != tv[i]:
                    bad += 1
                    print("ERR", pn + 1, t, i, s, tv[i])
    rows = [r for r in rows if not r[0].startswith("Totals")]
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("county,precinct,office,district,party,candidate,votes".split(","))
        for p, o, d, pa, c, v in rows:
            w.writerow(["La Paz", p, o, d, pa, c, v])
    print(len(rows), "rows;", bad, "errors")
    sys.exit(1 if bad else 0)


main()
