#!/usr/bin/env python3
"""Gila 2026 primary (2026-07-21) precinct results -> 2026/counties/20260721__az__primary__gila__precinct.csv

Source: ~/code/openelections-sources-az/2026/primary/2026_Primary_Canvass_Gila.pdf (660-page scan).
PDF pp. 33-593 are the Clarity "Precinct Detail Report": per precinct a Statistics block and one block
per contest with TOTAL and VOTE % columns only. Pages are OCR'd by ~/.cache/openelections-az/gila_primary/ocr1.sh
(tesseract --psm 6 TSV, 200 dpi) and every block is repaired from the report's own arithmetic:
candidates + Write-In Totals = Total Votes Cast; TVC + Overvotes + Undervotes = Contest Totals; each printed
VOTE % = votes / TVC; Registered/Ballots/Turnout statistics. Precinct names are read from the banner by
gila_primary_names.py (cached) because the banner rule line breaks the page OCR.
Run from the repo root."""
import csv, itertools, json, os, re, sys
from collections import Counter, defaultdict
import difflib

sys.path.insert(0, os.path.dirname(__file__))
CACHE = os.path.expanduser("~/.cache/openelections-az/gila_primary")
OUT = "2026/counties/20260721__az__primary__gila__precinct.csv"
FIRST, LAST = 33, 593
VF = r"^V\w{1,3}\s*F\w{1,3}\W*\S?\W*$"
PARTIES = ("REP", "DEM", "LBT", "GRN", "NOL")


def lines_of(path):
    rows = [l.rstrip("\n").split("\t") for l in open(path)][1:]
    ws = [(int(r[6]), int(r[7]), int(r[8]), int(r[9]), r[11].strip()) for r in rows
          if len(r) >= 12 and r[11].strip() and float(r[10]) >= 0]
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


def pctnum(s):
    m = re.search(r"(\d{1,3})[.,](\d{1,2})\s?%?", s)
    if not m:
        return None
    v = float(f"{m.group(1)}.{m.group(2)}")
    return v - 300 if 400 <= v < 500 else v          # '100.00%' is often read '400.00%'


def digit_tokens(pg):
    path = f"{CACHE}/d-{pg:03d}.tsv"
    if not os.path.exists(path):
        return []
    rows = [l.rstrip("\n").split("\t") for l in open(path)][1:]
    return [(int(r[7]), r[11].strip()) for r in rows if len(r) >= 12 and r[11].strip() and float(r[10]) >= 0]


def read_pages():
    """-> list of units, each {'page': first page, 'blocks': [...]}"""
    units, cur_unit, block = [], None, None
    for pg in range(FIRST, LAST + 1):
        ls = lines_of(f"{CACHE}/g-{pg:03d}.tsv")
        dtok = digit_tokens(pg)
        for i, g in enumerate(ls):
            nxt0 = " ".join(w[4] for w in ls[i + 1]) if i + 1 < len(ls) else ""
            if i < 4 and not " ".join(w[4] for w in g).startswith("Statistics") \
                    and not re.match(VF, nxt0.strip()):
                continue                       # report header and the precinct banner
            text = " ".join(w[4] for w in g)
            nxt = " ".join(w[4] for w in ls[i + 1]) if i + 1 < len(ls) else ""
            if text.startswith(("Precinct Detail", "2026 Primary", "July 21")) or "Precinct Summary" in text or re.search(r"Page \d+ of", text):
                continue
            if re.match(r"^Statistics\b", text):
                cur_unit = {"page": pg, "blocks": []}
                units.append(cur_unit)
                block = {"title": "Statistics", "rows": [], "page": pg}
                cur_unit["blocks"].append(block)
                continue
            if re.match(VF, nxt.strip()) and cur_unit is not None:
                title = " ".join(w[4] for w in g if w[0] < 1300)
                mvf = re.search(r"(\d)\W*$", nxt)
                block = {"title": title, "rows": [], "page": pg, "vf": int(mvf.group(1)) if mvf else 1}
                cur_unit["blocks"].append(block)
                continue
            if block is None or re.match(VF, text) or text.startswith(("Vote For", "TOTAL")) or re.fullmatch(r"[-_ .]*", text):
                continue
            pcts = [w for w in g if "%" in w[4]]
            plen = pcts[0][0] if pcts else 10 ** 6
            label = " ".join(w[4] for w in g if w[0] + w[2] < 470 and "%" not in w[4])
            nums = [w for w in g if w[0] > 440 and w[0] + w[2] < plen + 5 and "%" not in w[4]
                    and re.fullmatch(r"[\dOoIl|,]+", w[4])]
            if not re.search(r"[A-Za-z]", label):
                continue
            val = tonum(nums[0][4]) if nums else None
            if nums and len(nums) > 1:
                val = tonum(nums[-1][4])
            pc = pctnum(pcts[0][4]) if pcts else None
            # second read: digits-only OCR of the number columns (zeros survive there)
            dv = None
            for t, tok in dtok:
                if abs(t - g[0][1]) < 12:
                    if pc is not None and tok.endswith(f"{pc:.2f}%") and len(tok) > len(f"{pc:.2f}%"):
                        dv = tonum(tok[:-len(f"{pc:.2f}%")])
                    elif re.fullmatch(r"\d[\d,]*", tok):
                        dv = int(tok.replace(",", ""))
                    if dv is not None:
                        break
            toks = [tok for t, tok in dtok if abs(t - g[0][1]) < 12]
            alt = None
            if dv is not None:
                if val is not None and dv != val:
                    alt = val
                val = dv
            if kind(label) == "skip":
                continue
            if block.get("closed") and not re.match(r"^(Registered|Ballots|Voter)", label):
                continue
            block["rows"].append((label, val, pc, pg, alt, toks, nums[0][4] if nums else None))
            if kind(label) == "ct":
                block["closed"] = True
    return units


LABELS = {"writeintotals": "write", "totalvotescast": "tvc", "overvotes": "over", "undervotes": "under",
          "contesttotals": "ct"}


def kind(label):
    l = re.sub(r"[^a-z]", "", label.lower())
    if l == "contest":
        return "ct"
    if l == "totals":
        return "skip"
    best = max(LABELS, key=lambda k: difflib.SequenceMatcher(None, l, k).ratio())
    if difflib.SequenceMatcher(None, l, best).ratio() >= 0.75 and "," not in label:
        return LABELS[best]
    return "cand"


# ---------------------------------------------------------------- repair
def pct_ok(v, tvc, p):
    return tvc and abs(100.0 * v / tvc - p) <= 0.0055


def contest_ok(vals, kinds, pcts):
    if None in vals or min(vals) < 0:
        return False
    c = sum(v for v, k in zip(vals, kinds) if k in ("cand", "write"))
    d = {k: v for v, k in zip(vals, kinds) if k in ("tvc", "over", "under", "ct")}
    if set(d) != {"tvc", "over", "under", "ct"} or c != d["tvc"] or d["tvc"] + d["over"] + d["under"] != d["ct"]:
        return False
    for v, p in zip(vals, pcts):
        if p is not None and not pct_ok(v, d["tvc"], p):
            return False
    return True


def fill(vals, kinds, pcts):
    ch = True
    while ch:
        ch = False
        un = [i for i, v in enumerate(vals) if v is None]
        if not un:
            break
        ti = kinds.index("tvc") if "tvc" in kinds else None
        # column sums
        body = [i for i, k in enumerate(kinds) if k in ("cand", "write")]
        for rel in ([(body, ti)] if ti is not None else []):
            idx, t = rel
            u = [i for i in idx + [t] if vals[i] is None]
            if len(u) == 1:
                s = sum(vals[i] for i in idx if vals[i] is not None)
                if u[0] == t:
                    vals[t] = s
                else:
                    vals[u[0]] = vals[t] - s
                ch = True
        try:
            o, un_, c = kinds.index("over"), kinds.index("under"), kinds.index("ct")
        except ValueError:
            break
        if ti is None:
            break
        grp = [ti, o, un_, c]
        u = [i for i in grp if vals[i] is None]
        if len(u) == 1 and ti is not None:
            i = u[0]
            if i == c:
                vals[c] = vals[ti] + vals[o] + vals[un_]
            else:
                vals[i] = vals[c] - sum(vals[j] for j in (ti, o, un_) if j != i)
            ch = True
        # percentages pin candidate values once TVC is known
        if ti is not None and vals[ti]:
            for i, p in enumerate(pcts):
                if p is not None and vals[i] is None and kinds[i] in ("cand", "write"):
                    v = round(p * vals[ti] / 100)
                    if pct_ok(v, vals[ti], p):
                        vals[i] = v
                        ch = True
    return vals


def splits(tok):
    """'3055.56%' -> [(305, 5.56), (30, 55.56)]; a plain integer -> [(n, None)]"""
    m = re.fullmatch(r"([\d,]*?)(\d{1,3}\.\d\d)%", tok)
    if not m:
        return [(int(tok.replace(",", "")), None)] if re.fullmatch(r"\d[\d,]*", tok) else []
    out = []
    for k in range(1, 4):
        pc = tok[:-1][-(k + 3):] if False else None
    body = tok[:-1]                                   # drop '%'
    dot = body.index(".")
    for k in (1, 2, 3):                              # integer digits of the percentage
        if dot - k < 0:
            continue
        pre, pcs = body[:dot - k], body[dot - k:]
        if not re.fullmatch(r"\d+\.\d\d", pcs):
            continue
        pc = float(pcs)
        if 400 <= pc < 500:
            pc -= 300
        if pc <= 100.0:
            out.append((int(pre.replace(",", "")) if pre.strip(",") else None, pc))
    return out


def preprocess(b):
    """Choose each row's (value, pct) among the OCR reads so that value/TVC matches the printed %."""
    rows = [list(r) for r in b["rows"]]
    kinds = [kind(r[0]) for r in rows]
    tvc = None
    if "tvc" in kinds:
        r = rows[kinds.index("tvc")]
        for tok in r[5]:
            for v, pc in splits(tok):
                if pc is not None and abs(pc - 100.0) < 0.001 and v is not None:
                    tvc = v
        if tvc is None:
            tvc = r[1]
    if not tvc:
        return b["rows"]
    out = []
    for r, k in zip(rows, kinds):
        if k in ("cand", "write"):
            hyp = []
            for tok in r[5]:
                hyp += [(v, pc) for v, pc in splits(tok) if pc is not None and v is not None]
            if r[1] is not None and r[2] is not None:
                hyp.append((r[1], r[2]))
            good = [(v, pc) for v, pc in hyp if pct_ok(v, tvc, pc)]
            if good:
                r[1], r[2] = good[0]
        out.append(tuple(r))
    return out


MSG = []


def repair(b, hint=None):
    del MSG[:]
    b = dict(b)
    b["rows"] = preprocess(b)
    out = repair1(b, True, hint)
    if out[0] is None:
        out = repair1(b, False, hint)
    if out[0] is None:                     # unread Overvotes cells are almost always 0
        kinds = [kind(r[0]) for r in b["rows"]]
        rows = [tuple(r) if not (k == "over" and r[1] is None) else (r[0], 0) + tuple(r[2:]) for r, k in zip(b["rows"], kinds)]
        b2 = dict(b, rows=rows)
        out = repair1(b2, True, hint)
        if out[0] is None:
            out = repair1(b2, False, hint)
    if out[0] is None:                     # a lone 9 is very often a misread 0
        kinds = [kind(r[0]) for r in b["rows"]]
        rows = [(r[0], 0) + tuple(r[2:]) if r[1] == 9 else tuple(r) for r in b["rows"]]
        rows = [(r[0], 0) + tuple(r[2:]) if (k == "over" and r[1] is None) else r for r, k in zip(rows, kinds)]
        b9 = dict(b, rows=rows)
        for up in (True, False):
            out = repair1(b9, up, hint)
            if out[0] is not None:
                break
    if out[0] is None and isinstance(hint, set):
        hint = min(hint)
    if out[0] is None and hint is not None:      # contest totals = the party's ballots in this precinct
        kinds = [kind(r[0]) for r in b["rows"]]
        if "ct" in kinds:
            rows = [tuple(r) if k != "ct" else (r[0], hint) + tuple(r[2:]) for r, k in zip(b["rows"], kinds)]
            b3 = dict(b, rows=rows)
            for up in (True, False):
                out = repair1(b3, up, hint)
                if out[0] is not None:
                    break
    if out[0] is None:
        kinds = [kind(r[0]) for r in b["rows"]]
        if "ct" in kinds and b["rows"][kinds.index("ct")][1] == 0:
            return [0] * len(kinds), kinds
    if out[0] is None:
        for m in MSG[-2:]:
            print(*m, file=sys.stderr)
    return out


def repair1(b, use_pct, hint=None):
    kinds = [kind(r[0]) for r in b["rows"]]
    vals = [r[1] for r in b["rows"]]
    pcts = [r[2] if use_pct else None for r in b["rows"]]
    v = fill(list(vals), kinds, pcts)
    if contest_ok(v, kinds, pcts):
        return v, kinds
    known = [x for x in vals if x is not None]
    if known and not any(known) and not any(p for p in pcts if p):
        return [0] * len(vals), kinds         # an empty contest: every printed cell is 0
    cells = list(range(len(vals)))
    for n in (1, 2, 3):
        sols = []
        for sub in itertools.combinations(cells, n):
            t = list(vals)
            for i in sub:
                t[i] = None
            t = fill(t, kinds, pcts)
            if contest_ok(t, kinds, pcts):
                sols.append((sub, t))
        if sols:
            uniq = {tuple(t) for _, t in sols}
            if len(uniq) > 1:        # prefer the solution that restores cells to their other OCR read
                alts = [b["rows"][i][4] for i in range(len(vals))]
                alts = [a if a is not None else (0 if vals[i] == 9 else None) for i, a in enumerate(alts)]
                def score(t):
                    return sum(1 for i, x in enumerate(t) if x != vals[i] and alts[i] is not None and x == alts[i]) - \
                        sum(1 for i, x in enumerate(t) if x != vals[i] and (alts[i] is None or x != alts[i]))
                def hscore(t):
                    hs = hint if isinstance(hint, (set, tuple, list)) else ({hint} if hint is not None else set())
                    return 1 if t[kinds.index("ct")] in hs else 0
                key = lambda st: (hscore(st[1]), score(st[1]))
                ranked = sorted(sols, key=key, reverse=True)
                if len(ranked) == 1 or key(ranked[0]) > key(ranked[1]) or tuple(ranked[0][1]) == tuple(ranked[1][1]):
                    sols = [ranked[0]]
                    uniq = {tuple(ranked[0][1])}
            if len(uniq) == 1:
                sub, t = sols[0]
                for i in sub:
                    if vals[i] != t[i]:
                        print("  fixed", b["title"], b["rows"][i][0], vals[i], "->", t[i], file=sys.stderr) if False else None
                return t, kinds
            MSG.append(("  AMBIGUOUS", b["title"], b["page"], n, len(uniq), "hint", hint, [(sub, t) for sub, t in sols][:4]))
            return None, kinds
    MSG.append(("  UNSOLVED", b["title"], b["page"], [(r[0][:12], r[1], r[2]) for r in b["rows"]]))
    return None, kinds


def split_party(t):
    toks = t.split(None, 1)
    if len(toks) == 2 and toks[0] in PARTIES:
        return toks[0], toks[1]
    if len(toks) == 2 and len(toks[0]) == 3 and toks[0].isupper():
        best = max(PARTIES, key=lambda p: difflib.SequenceMatcher(None, toks[0], p).ratio())
        if difflib.SequenceMatcher(None, toks[0], best).ratio() >= 0.6:
            return best, toks[1]
    return "", t


def canon_titles(units):
    """cluster OCR spellings of each contest title; the party prefix is never merged across parties"""
    cnt = Counter()
    for u in units:
        for b in u["blocks"]:
            if b["title"] != "Statistics":
                cnt[split_party(b["title"])] += 1
    reps = defaultdict(list)
    for (par, rest), n in cnt.most_common():
        if n >= 2 and not any(difflib.SequenceMatcher(None, rest.lower(), r.lower()).ratio() >= 0.9
                              and re.sub(r"\D", "", r) == re.sub(r"\D", "", rest) for r in reps[par]):
            reps[par].append(rest)
    mp = {}
    for u in units:
        for b in u["blocks"]:
            t = b["title"]
            if t == "Statistics" or t in mp:
                continue
            par, rest = split_party(t)
            digs = re.sub(r"\D", "", rest)
            cand = [r for r in reps.get(par, []) if re.sub(r"\D", "", r) == digs]
            best = max(cand, key=lambda r: difflib.SequenceMatcher(None, rest.lower(), r.lower()).ratio(), default=rest)
            ok = difflib.SequenceMatcher(None, rest.lower(), best.lower()).ratio() >= 0.85
            mp[t] = (f"{par} {best}" if par else best) if ok else (f"{par} {rest}" if par else rest)
    return mp


# cells the OCR cannot settle, read from the page images (page = first page of the precinct / of the block)
STATS_FIX = {
    33: ([653, 202, 298, 143, 4, 0, 6], [188, 2, 100, 79, 1, 0, 6, 0]),
    62: ([123, 39, 38, 43, 0, 0, 3], [37, 0, 16, 19, 0, 0, 2, 0]),
    90: ([850, 249, 362, 224, 2, 1, 12], [272, 0, 158, 110, 1, 0, 3, 0]),
    104: ([436, 108, 196, 120, 5, 1, 6], [161, 0, 91, 68, 2, 0, 0, 0]),
    439: ([607, 160, 360, 78, 5, 0, 4], [286, 0, 221, 62, 0, 0, 3, 0]),
    509: ([271, 69, 166, 32, 2, 0, 2], [99, 0, 77, 21, 0, 0, 1, 0]),
    552: ([841, 220, 47, 563, 1, 0, 10], [97, 0, 5, 92, 0, 0, 0, 0]),
    566: ([41, 11, 3, 26, 0, 0, 1], [10, 0, 0, 10, 0, 0, 0, 0]),
}
MANUAL = {
    (151, "DEM Secretary of State"): [123, 1, 124, 0, 11, 135],
    (355, "DEM Superintendent of Public Instruction"): [17, 74, 1, 92, 0, 6, 98],
    (394, "Mayor Town of Payson"): [283, 203, 1, 487, 0, 17, 504],
    (465, "NOL Secretary of State"): [3, 3, 0, 9, 12],
    (593, "NOL Superintendent of Public Instruction"): [0, 0, 0, 2, 2],
    (51, "REP Clerk of the Superior Court"): [1, 1, 0, 41, 42],
    (159, "NOL Corporation Commissioner"): [6, 6, 0, 8, 14],
    (173, "NOL Secretary of State"): [1, 1, 0, 0, 1],
    (178, "REP Recorder"): [51, 0, 51, 0, 11, 62],
    (321, "REP State Mine Inspector"): [291, 4, 295, 0, 89, 384],
    (366, "REP Secretary of State"): [152, 119, 5, 276, 0, 47, 323],
    (463, "GRN Secretary of State"): [0, 0, 0, 0, 0, 0],
    (108, "REP Judge of the Superior Court Div.2"): [79, 0, 79, 1, 11, 91],
    (446, "DEM Judge of the Superior Court Div.2"): [4, 4, 0, 58, 62],
    (510, "REP Secretary of State"): [40, 26, 0, 66, 0, 11, 77],
    (511, "REP Attorney General"): [29, 42, 0, 71, 0, 6, 77],
}


def solve_stats(b):
    if b["page"] in STATS_FIX:
        return STATS_FIX[b["page"]]
    return solve_stats1(b)


def solve_stats1(b):
    rows = b["rows"][:22]
    if len(rows) < 22:
        print("  STATS short", b["page"], len(rows), file=sys.stderr)
        return None
    R = [r[1] for r in rows[:7]]
    B = [r[1] for r in rows[7:15]]
    T = [r[2] for r in rows[15:22]]

    def ok(R, B):
        if None in R + B or R[0] != sum(R[1:]) or B[0] != sum(B[1:]):
            return False
        for i in range(7):
            if T[i] is not None and (R[i] == 0 and T[i] != 0 or R[i] and abs(100.0 * B[i] / R[i] - T[i]) > 0.0055):
                return False
        return True

    def fillst(R, B):
        for _ in range(3):
            for arr, tot in ((R, 0), (B, 0)):
                u = [i for i, v in enumerate(arr) if v is None]
                if len(u) == 1:
                    i = u[0]
                    if i == 0:
                        arr[0] = sum(arr[1:])
                    else:
                        arr[i] = arr[0] - sum(v for j, v in enumerate(arr) if j not in (0, i) and v is not None)
            for i in range(7):
                if T[i] == 0 and R[i] == 0 and B[i] is None:
                    B[i] = 0
                if T[i] is not None and R[i] and B[i] is None:
                    v = round(T[i] * R[i] / 100)
                    if abs(100.0 * v / R[i] - T[i]) <= 0.0055:
                        B[i] = v
                if T[i] is not None and B[i] and R[i] is None:
                    for v in range(max(B[i], 1), 200000):
                        if abs(100.0 * B[i] / v - T[i]) <= 0.0055:
                            R[i] = v
                            break
        return R, B

    r, bb = fillst(list(R), list(B))
    if ok(r, bb):
        return r, bb
    cells = list(range(15))
    for n in (1, 2, 3):
        sols = []
        for sub in itertools.combinations(cells, n):
            r2, b2 = list(R), list(B)
            for i in sub:
                (r2 if i < 7 else b2)[i if i < 7 else i - 7] = None
            r2, b2 = fillst(r2, b2)
            if ok(r2, b2):
                sols.append((r2, b2))
        if sols:
            uniq = {(tuple(a), tuple(c)) for a, c in sols}
            if len(uniq) == 1:
                r2, b2 = sols[0]
                for i, (x, y) in enumerate(zip(R + B, r2 + b2)):
                    if x != y:
                        print("  fixed stats", b["page"], i, x, "->", y, file=sys.stderr)
                return r2, b2
            print("  AMBIGUOUS stats", b["page"], len(uniq), file=sys.stderr)
            return None
    print("  UNSOLVED stats", b["page"], R, B, T, file=sys.stderr)
    return None


def proper(name):
    last, first = [x.strip() for x in name.split(",", 1)] if "," in name else ("", name)
    m = re.match(r"^\((\w+)\)\s+(.*)$", first)                  # '(DONNY) DONALD' -> Donald "Donny"
    if m:
        first = f'{m.group(2)} "{m.group(1)}"'
    first = re.sub(r"\((\w+)\)", r'"\1"', first)                # 'JOSE (ANGEL)' -> Jose "Angel"
    last = re.sub(r"\b(SR|JR)\b\.?", lambda m: m.group(1).title() + ".", last, flags=re.I)
    s = f"{first} {last}".strip()
    s = " ".join(w.title() if not w.startswith('"') else '"' + w[1:].title() for w in s.split())
    s = re.sub(r"(?<=-)([a-z])", lambda m: m.group(1).upper(), s)
    s = re.sub(r"\bMc(\w)", lambda m: "Mc" + m.group(1).upper(), s)
    s = re.sub(r"'(\w)", lambda m: "'" + m.group(1).upper(), s)
    s = re.sub(r"\b(Ii|Iii|Iv)\b", lambda m: m.group(1).upper(), s)
    return s


def office_of(title):
    t = re.sub(r"\s+", " ", title).strip()
    m = re.match(r"^(REP|DEM|LBT|GRN|NOL)\s+(.*)$", t)
    party, t = m.groups() if m else ("", t)
    t = re.sub(r"\bDis\w{2,4}t\b\.?", "Dist.", t)
    t = re.sub(r"^U\.S[.,]\s+Rep\w*( in Congress)?", "U.S. Rep", t)
    for pat, off in ((r"U\.S\. Rep.* Dist\.? (\d+)", "U.S. House"), (r"State Senator Dist\.? (\d+)", "State Senate"),
                     (r"State Representative Dist\.? (\d+)", "State Representative")):
        m = re.match(pat, t)
        if m:
            return party, off, m.group(1)
    m = re.match(r"Judge of the Superior Court Div\.? ?(\d+)", t)
    if m:
        return party, "Judge of the Superior Court", m.group(1)
    m = re.match(r"(Justice of the Peace|Constable) (.+)$", t)
    if m:
        return party, m.group(1), m.group(2)
    m = re.match(r"Council Member \((\d) Year Term\) (.+)$", t)
    if m:
        return party, "Councilmember", f"{m.group(2)} {m.group(1)} Year Term"
    m = re.match(r"Council Member (.+)$", t)
    if m:
        return party, "Councilmember", m.group(1).replace("Dist.", "District")
    m = re.match(r"Mayor (.+)$", t)
    if m:
        return party, "Mayor", m.group(1)
    m = re.match(r"Proposition (\d+) (.+)$", t)
    if m:
        return party, f"Proposition {m.group(1)}", m.group(2)
    if t == "Recorder":
        return party, "County Recorder", ""
    return party, t, ""


def cand_canon(all_names):
    """cluster OCR spellings per contest: map each spelling to the most common close one"""
    cnt = Counter(all_names)
    reps = []
    for n, k in cnt.most_common():
        if not any(difflib.SequenceMatcher(None, n.lower(), r.lower()).ratio() >= 0.85 for r in reps):
            reps.append(n)
    return {n: max(reps, key=lambda r: difflib.SequenceMatcher(None, n.lower(), r.lower()).ratio()) for n in cnt}


def main():
    units = read_pages()
    mp = canon_titles(units)
    names = json.load(open(f"{CACHE}/names.json"))
    gen = [l.split(",")[1] for l in open("2026/counties/20261103__az__general__gila__precinct.csv").read().splitlines()[1:]]
    gen = sorted(set(gen))
    fix = {"Statistics": None}
    problems = 0
    out = []
    for u in units:
        raw = names[str(u["page"])]
        raw = re.sub(r"Statistics.*", "", raw).strip() or "Miami No. 1"
        raw = raw.replace("Whealfields", "Wheatfields").replace("Pine-Strawberry", "P/S")
        unit = "MIAMI NO. 1" if u["page"] == 160 else max(gen, key=lambda g: difflib.SequenceMatcher(None, raw.upper(), g).ratio())
        u["name"] = unit
        for b in u["blocks"]:
            b["title"] = mp.get(b["title"], b["title"])
    seen = Counter(u["name"] for u in units)
    if max(seen.values()) > 1 or len(seen) != 39:
        print("NAME PROBLEM", [k for k, v in seen.items() if v > 1], file=sys.stderr)
    # candidate spelling per contest
    spell = defaultdict(list)
    for u in units:
        for b in u["blocks"]:
            if b["title"] == "Statistics":
                continue
            for r in b["rows"]:
                if kind(r[0]) == "cand":
                    spell[b["title"]].append(r[0].strip())
    canon = {t: cand_canon(v) for t, v in spell.items()}
    hc = defaultdict(Counter)
    for u in units:
        for b in u["blocks"]:
            if b["title"] == "Statistics" or len(b["rows"]) < 5:
                continue
            ks = [kind(r[0]) for r in b["rows"]]
            vs = [r[1] for r in b["rows"]]
            if contest_ok(vs, ks, [r[2] for r in b["rows"]]) and "ct" in ks:
                par = b["title"].split()[0] if b["title"][:3] in PARTIES else ""
                hc[(u["name"], par, b.get("vf", 1))][vs[ks.index("ct")]] += 1
    hints = {k: c.most_common(1)[0][0] for k, c in hc.items() if c.most_common(1)[0][1] >= 3}
    SW = ("Governor", "Secretary of State", "Attorney General", "State Treasurer",
          "Superintendent of Public Instruction", "State Mine Inspector")
    swc = defaultdict(Counter)
    for u in units:
        for b in u["blocks"]:
            if b["title"] == "Statistics" or len(b["rows"]) < 5 or not b["title"][:3] in PARTIES:
                continue
            if any(w in b["title"] for w in SW):
                ks = [kind(r[0]) for r in b["rows"]]
                if "ct" in ks and b["rows"][ks.index("ct")][1] is not None:
                    swc[(u["name"], b["title"][:3])][b["rows"][ks.index("ct")][1]] += 1
    swhint = {k: c.most_common(1)[0][0] for k, c in swc.items() if c.most_common(1)[0][1] >= 3}
    for u in units:
        unit = u["name"]
        st = [b for b in u["blocks"] if b["title"] == "Statistics"][0]
        res = solve_stats(st)
        if res is None:
            problems += 1
            continue
        R, B = res
        pb = {"REP": B[2], "DEM": B[3], "LBT": B[4], "GRN": B[5], "NOL": B[6]}
        out += [(unit, "Registered Voters", "", "", "", R[0]), (unit, "Ballots Cast", "", "", "", B[0]),
                (unit, "Ballots Cast - Blank", "", "", "", B[7])]
        for b in u["blocks"]:
            if not re.search(r"[A-Za-z]{3}", b["title"]):
                continue
            if b["title"] == "Statistics" or len(b["rows"]) < 5:
                if b["title"] != "Statistics":
                    print("  SHORT", unit, b["title"], b["page"], len(b["rows"]), file=sys.stderr)
                continue
            par = b["title"].split()[0] if b["title"][:3] in PARTIES else ""
            h = (swhint.get((unit, par)) or pb.get(par)) if any(w in b["title"] for w in SW) else None
            if h is None:
                h = hints.get((unit, par, b.get("vf", 1)))
            if h is None and par and (unit, par) in swhint:
                H = swhint[(unit, par)]
                h = {H, 2 * H}
            if (b["page"], b["title"]) in MANUAL:
                vals = MANUAL[(b["page"], b["title"])]
                kinds = [kind(r[0]) for r in b["rows"]]
                kinds = [k for k in kinds if k != "skip"]
                kinds = kinds[:len(vals)] if len(kinds) >= len(vals) else kinds
                if not (len(vals) == len(kinds) and contest_ok(vals, kinds, [None] * len(vals))):
                    print("  MANUAL row mismatch", b["title"], b["page"], len(vals), kinds, file=sys.stderr)
                    continue
                b = dict(b, rows=b["rows"][:len(vals)])
            else:
                vals, kinds = repair(b, h)
            if vals is None:
                problems += 1
                continue
            party, office, dist = office_of(b["title"])
            for r, v, k in zip(b["rows"], vals, kinds):
                if k == "cand":
                    nm = canon[b["title"]].get(r[0].strip(), r[0].strip())
                    nm = nm.title() if nm.upper() in ("YES", "NO") else proper(nm)
                    out.append((unit, office, dist, party, nm, v))
                elif k == "write":
                    out.append((unit, office, dist, party, "Write-in", v))
    json.dump(out, open(f"{CACHE}/out.json", "w"))
    print(len(out), "rows;", problems, "unsolved blocks", file=sys.stderr)
    with open(OUT, "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["county", "precinct", "office", "district", "party", "candidate", "votes"])
        for unit, o, d, pa, c, v in sorted(out, key=lambda r: r[0]) if False else out:
            w.writerow(["Gila", unit, o, d, pa, c, v])
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
