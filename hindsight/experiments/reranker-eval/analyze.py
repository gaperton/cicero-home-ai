#!/usr/bin/env python3
"""Rank of the source memory under RRF, raw reranker order and Hindsight's final (combined) order."""
import json, math, sys, statistics as st
from collections import defaultdict

P = json.load(open(sys.argv[1]))
R = json.load(open(sys.argv[2]))
INF = 10**9


def norm(scores):
    if min(scores) >= 0.0 and max(scores) <= 1.0:
        return list(scores)
    return [1 / (1 + math.exp(-s)) for s in scores]


def combined(c, ce_norm):
    return (ce_norm * (1 + 0.2 * (c["recency"] - 0.5)) * (1 + 0.2 * (c["temporal"] - 0.5))
            * (1 + 0.1 * (c["proof_norm"] - 0.5)))


def rank_of(order, target):
    return order.index(target) + 1 if target in order else INF


ranks = defaultdict(dict)  # (window, ordering) -> {pool: rank}
lat = defaultdict(list)
toks = defaultdict(list)
errors = defaultdict(int)
sim_check = []
for r in R:
    p = P[r["pool"]]
    w, m = r["window"], r["model"]
    if "error" in r:
        errors[(w, m)] += 1
        ranks[(w, m + "-raw")][r["pool"]] = INF
        ranks[(w, m + "-final")][r["pool"]] = INF
        continue
    lat[(w, m)].append(r["sec"])
    toks[(w, m)].append(r["tokens"] or 0)
    ids, sc = r["ids"], r["scores"]
    raw = [i for _, i in sorted(zip(sc, ids), key=lambda x: -x[0])]
    nz = norm(sc)
    fin = [i for _, i in sorted(((combined(p["comps"][i], n), i) for i, n in zip(ids, nz)), key=lambda x: -x[0])]
    ranks[(w, m + "-raw")][r["pool"]] = rank_of(raw, p["id"])
    ranks[(w, m + "-final")][r["pool"]] = rank_of(fin, p["id"])
    ranks[(w, "rrf")][r["pool"]] = rank_of(p["rrf"][:w], p["id"])
    # No reranker: Hindsight seeds CE from RRF rank in [1.0, 0.1], then applies the same boosts.
    pool = p["rrf"][:w]
    den = max(1, len(pool) - 1)
    rf = [i for _, i in sorted(((combined(p["comps"][i], 1.0 - 0.9 * k / den), i) for k, i in enumerate(pool)
                                if i in p["comps"]), key=lambda x: -x[0])]
    ranks[(w, "rrf-final")][r["pool"]] = rank_of(rf, p["id"])
    if w == 150 and m == "qwen":
        sim_check.append(fin[:10] == p["prod_final"][:10])


def metrics(rk, pools):
    v = [rk[i] for i in pools]
    n = len(v)
    return {"H@1": sum(x <= 1 for x in v) / n, "H@5": sum(x <= 5 for x in v) / n,
            "H@10": sum(x <= 10 for x in v) / n, "MRR@10": sum(1 / x for x in v if x <= 10) / n,
            "inpool": sum(x < INF for x in v) / n}


def sign_test(a, b, pools):
    better = sum(a[i] < b[i] for i in pools)
    worse = sum(a[i] > b[i] for i in pools)
    n = better + worse
    k = min(better, worse)
    p = min(1.0, 2 * sum(math.comb(n, j) for j in range(k + 1)) / 2**n) if n else 1.0
    return better, worse, p


allp = list(range(len(P)))
groups = {"all": allp}
for key in ("bank", "lang"):
    for val in sorted({P[i][key] for i in allp}):
        groups[val] = [i for i in allp if P[i][key] == val]

print(f"queries: {len(P)}; simulated final top-10 == production (qwen, 150): {sum(sim_check)}/{len(sim_check)}")
print("errors:", dict(errors) or "none")
for w in (50, 100, 150):
    print(f"\n=== window {w}  (source in pool: {metrics(ranks[(w,'rrf')], allp)['inpool']:.3f})")
    print(f"{'ordering':<12}" + "".join(f"{k:>9}" for k in ("H@1", "H@5", "H@10", "MRR@10")))
    for o in ("rrf", "rrf-final", "qwen-raw", "jina-raw", "qwen-final", "jina-final"):
        mm = metrics(ranks[(w, o)], allp)
        print(f"{o:<12}" + "".join(f"{mm[k]:>9.3f}" for k in ("H@1", "H@5", "H@10", "MRR@10")))
    for o in ("raw", "final"):
        b, wo, pv = sign_test(ranks[(w, "jina-" + o)], ranks[(w, "qwen-" + o)], allp)
        print(f"  jina vs qwen ({o}): jina better {b}, worse {wo}, sign-test p={pv:.3g}")
    for m in ("qwen", "jina"):
        L = sorted(lat[(w, m)])
        print(f"  {m}: latency p50 {st.median(L):.2f}s p90 {L[int(.9*len(L))]:.2f}s  "
              f"prompt tokens p50 {int(st.median(toks[(w,m)]))} max {max(toks[(w,m)])}")

print("\n=== MRR@10 by group, final order")
print(f"{'group':<12}{'n':>5}" + "".join(f"{f'{m}@{w}':>11}" for w in (50, 100, 150) for m in ("rrf", "qwen", "jina")))
for g, pools in groups.items():
    print(f"{g:<12}{len(pools):>5}" + "".join(
        f"{metrics(ranks[(w, m + '-final')], pools)['MRR@10']:>11.3f}" for w in (50, 100, 150) for m in ("rrf", "qwen", "jina")))
print("\n=== H@10 by group, final order")
print(f"{'group':<12}{'n':>5}" + "".join(f"{f'{m}@{w}':>11}" for w in (50, 100, 150) for m in ("rrf", "qwen", "jina")))
for g, pools in groups.items():
    print(f"{g:<12}{len(pools):>5}" + "".join(
        f"{metrics(ranks[(w, m + '-final')], pools)['H@10']:>11.3f}" for w in (50, 100, 150) for m in ("rrf", "qwen", "jina")))

# Listwise check: does Jina's score for a doc change with the other docs in the request?
by = defaultdict(dict)
for r in R:
    if "error" not in r:
        by[(r["pool"], r["model"])][r["window"]] = dict(zip(r["ids"], r["scores"]))
for m in ("qwen", "jina"):
    d = [abs(s50[i] - x[150][i]) for (pi, mm), x in by.items() if mm == m and 50 in x and 150 in x
         for s50 in [x[50]] for i in s50]
    print(f"\n{m}: same doc scored in window 50 vs 150: median |diff| {st.median(d):.4f}, max {max(d):.4f}")
