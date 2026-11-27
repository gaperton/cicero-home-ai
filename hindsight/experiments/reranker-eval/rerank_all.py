#!/usr/bin/env python3
"""Rerank the top-W RRF candidates of each pool with Qwen and Jina; doc text built as Hindsight builds it."""
import json, sys, time, subprocess, concurrent.futures as cf, urllib.request, urllib.error
from datetime import datetime

POOLS, OUT = sys.argv[1], sys.argv[2]
WINDOWS = [int(w) for w in (sys.argv[3] if len(sys.argv) > 3 else "50,100,150").split(",")]
THREADS = int(sys.argv[4]) if len(sys.argv) > 4 else 4
LIMIT = int(sys.argv[5]) if len(sys.argv) > 5 else None
MODELS = {"qwen": ("http://seneca.local:8080/v1/rerank", "qwen3-reranker"),
          "jina": ("http://seneca.local:8082/v1/rerank", "jina-reranker-v3")}

pools = json.load(open(POOLS))[:LIMIT]
ids = sorted({i for p in pools for i in p["rrf"]})
sql = ("set timezone='UTC'; select id, text, coalesce(context,''), coalesce(to_char(occurred_start,'YYYY-MM-DD'),'') "
       f"from memory_units where id in ({','.join(repr(i) for i in ids)})")
raw = subprocess.run(["psql", "--dbname", "hindsight", "-qAtF", "\x1f", "-R", "\x1e"], input=sql + ";",
                     check=True, capture_output=True, text=True).stdout
docs = {}
for r in raw.split("\x1e"):
    if not r.strip():
        continue
    i, text, ctx, d = r.split("\x1f"); i = i.strip(); d = d.strip()
    t = f"{ctx}: {text}" if ctx else text
    if d:
        dt = datetime.strptime(d, "%Y-%m-%d")
        t = f"[Date: {dt.strftime('%B %d, %Y')} ({d})] {t}"
    docs[i] = t
missing = [i for i in ids if i not in docs]
print(f"{len(docs)} docs, {len(missing)} missing", flush=True)


def call(model, query, texts):
    url, name = MODELS[model]
    body = {"model": name, "query": query, "documents": texts, "top_n": len(texts)}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        d = json.load(urllib.request.urlopen(req, timeout=300))
    except urllib.error.HTTPError as e:
        return {"error": f"{e.code} {e.read()[:300]!r}", "sec": time.perf_counter() - t0}
    sec = time.perf_counter() - t0
    scores = [None] * len(texts)
    for it in d["results"]:
        scores[it["index"]] = it["relevance_score"]
    return {"scores": scores, "sec": sec, "tokens": d.get("usage", {}).get("prompt_tokens")}


tasks = [(pi, w, m) for pi in range(len(pools)) for w in WINDOWS for m in MODELS]


def run(t):
    pi, w, m = t
    p = pools[pi]
    cand = [i for i in p["rrf"][:w] if i in docs]
    r = call(m, p["query"], [docs[i] for i in cand])
    r.update(pool=pi, window=w, model=m, ids=cand)
    return r


out = []
with cf.ThreadPoolExecutor(THREADS) as ex:
    for k, r in enumerate(ex.map(run, tasks)):
        out.append(r)
        if "error" in r:
            print("ERR", r["model"], r["window"], r["error"], flush=True)
        if k % 500 == 0:
            print(k, "/", len(tasks), flush=True)
json.dump(out, open(OUT, "w"))
print("done", len(out))
