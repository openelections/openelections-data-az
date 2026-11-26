"""Choose every cell of a table of OCR'd numbers so that all of the report's own identities hold.

cells: {key: [reads]}; constraints: [{key: coefficient}] each meaning sum(coef * value) == 0. Each cell may take any
value that was read, a one-digit misreading of one, or (if never read) 0; a read value costs less the more often it
was read. Solved as one integer program (scipy.optimize.milp), minimising the total cost."""
from collections import Counter

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix


def digit_alts(v):
    s = str(v)
    out = set()
    for i, ch in enumerate(s):
        for d in '0123456789':
            if d != ch and not (i == 0 and d == '0' and len(s) > 1):
                out.add(int(s[:i] + d + s[i + 1:]))
    if len(s) > 1:
        out.add(int(s[1:]))
    out.add(int('1' + s))
    return out


def domain(reads, wide=True):
    c = Counter(reads)
    if not c:
        return {0: 2}
    top = max(c.values())
    dom = {v: top - n for v, n in c.items()}
    if wide:
        for v in list(c):
            if v < 10 ** 6:
                for a in digit_alts(v):
                    dom.setdefault(a, 3)
    return dom


def add_implied(doms, cells, constraints):
    """also allow, for each cell, the value an identity implies from the other cells' most-read values"""
    mode = {k: (Counter(r).most_common(1)[0][0] if r else 0) for k, r in cells.items()}
    for con in constraints:
        for k, ck in con.items():
            if k not in doms:
                continue
            rest = sum(c * mode[j] for j, c in con.items() if j != k and j in mode)
            if rest % ck == 0 and -rest // ck >= 0:
                doms[k].setdefault(-rest // ck, 5)


def solve(cells, constraints, time_limit=60, wide=True, implied=False, fixed=None):
    """fixed: {key: value} cells whose value is known"""
    fixed = fixed or {}
    doms = {k: domain(r, wide) for k, r in cells.items()}
    if implied:
        add_implied(doms, cells, constraints)
    for k, v in fixed.items():
        doms[k] = {v: 0}
    idx = {}
    n = 0
    for k, d in doms.items():
        for v in d:
            idx[(k, v)] = n
            n += 1
    rows = len(doms) + len(constraints)
    A = lil_matrix((rows, n))
    lo, hi = np.zeros(rows), np.zeros(rows)
    for r, (k, d) in enumerate(doms.items()):
        for v in d:
            A[r, idx[(k, v)]] = 1
        lo[r] = hi[r] = 1
    base = len(doms)
    for j, con in enumerate(constraints):
        for k, coef in con.items():
            if k in doms:
                for v in doms[k]:
                    A[base + j, idx[(k, v)]] += coef * v
    cost = np.zeros(n)
    for (k, v), i in idx.items():
        cost[i] = doms[k][v]
    res = milp(cost, constraints=LinearConstraint(A.tocsr(), lo, hi), integrality=np.ones(n),
               bounds=Bounds(0, 1), options={'time_limit': time_limit})
    if res.x is None or res.status not in (0, 1):
        return None
    out = {}
    for (k, v), i in idx.items():
        if res.x[i] > 0.5:
            out[k] = v
    return out
