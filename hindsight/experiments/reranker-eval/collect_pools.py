#!/usr/bin/env python3
"""Traced Hindsight recall per question: RRF pool (top 150), boost components, production final order."""
import json, sys, concurrent.futures as cf, urllib.request

QS, OUT = sys.argv[1], sys.argv[2]
rows = json.load(open(QS))
tasks = [(m, lang) for m in rows for lang in ("en", "ru")]


def recall(t):
    m, lang = t
    body = {"query": m[lang], "types": ["world", "experience"], "trace": True, "max_tokens": 32768}
    req = urllib.request.Request(f"http://127.0.0.1:8888/v1/default/banks/{m['bank']}/memories/recall",
                                 json.dumps(body).encode(), {"Content-Type": "application/json"})
    d = json.load(urllib.request.urlopen(req, timeout=300))
    tr = d["trace"]
    rrf = [r["node_id"] for r in sorted(tr["rrf_merged"], key=lambda r: r["final_rrf_rank"])]
    comps = {r["node_id"]: r["score_components"] for r in tr["reranked"]}
    return {"id": m["id"], "bank": m["bank"], "lang": lang, "query": m[lang],
            "rrf_all_len": len(rrf), "rrf": rrf[:150], "comps": comps,
            "prod_final": [r["id"] for r in d["results"]]}


out = []
with cf.ThreadPoolExecutor(4) as ex:
    for i, r in enumerate(ex.map(recall, tasks)):
        out.append(r)
        if i % 100 == 0:
            print(i, flush=True)
json.dump(out, open(OUT, "w"))
print(len(out), "pools")
