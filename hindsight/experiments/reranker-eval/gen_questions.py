#!/usr/bin/env python3
"""Sample memories per bank and have qwen-local write an EN and RU question each one answers."""
import json, subprocess, sys, concurrent.futures as cf, urllib.request

BANKS = ["psychology", "teams-chat", "hermes"]
PER_BANK = 100
OUT = sys.argv[1]

PROMPT = """Below is one stored memory from a personal knowledge base.
Write the question a person would type into a search box when the answer they want is exactly this memory.
Rules:
- Paraphrase; do not copy distinctive phrases from the memory.
- Include enough specifics (names, topics) that this memory is the best answer, but do not include the answer itself.
- One sentence each.
Return JSON only: {{"en": "<question in English>", "ru": "<the same question in Russian>"}}

Memory:
{text}"""


def sample(bank):
    sql = (f"select id, text from memory_units where bank_id='{bank}' and fact_type in ('world','experience') "
           f"order by md5(id::text || 'rr1') limit {PER_BANK}")
    out = subprocess.run(["psql", "--dbname", "hindsight", "-AtF", "\x1f", "-R", "\x1e", "-c", sql],
                         check=True, capture_output=True, text=True).stdout
    return [dict(zip(("id", "text"), r.split("\x1f"))) for r in out.split("\x1e") if r.strip()]


def ask(mem):
    body = {"model": "qwen-local", "temperature": 0.3, "max_tokens": 400, "reasoning_effort": "none",
            "messages": [{"role": "user", "content": PROMPT.format(text=mem["text"])}]}
    req = urllib.request.Request("http://127.0.0.1:8080/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    for _ in range(3):
        txt = json.load(urllib.request.urlopen(req, timeout=300))["choices"][0]["message"]["content"]
        try:
            s = txt[txt.index("{"): txt.rindex("}") + 1]
            q = json.loads(s)
            if q.get("en") and q.get("ru"):
                return q
        except Exception:
            pass
    raise RuntimeError(f"bad output for {mem['id']}: {txt!r}")


rows = []
for bank in BANKS:
    for m in sample(bank):
        m["bank"] = bank
        rows.append(m)
with cf.ThreadPoolExecutor(4) as ex:
    for m, q in zip(rows, ex.map(ask, rows)):
        m.update(q)
json.dump(rows, open(OUT, "w"), ensure_ascii=False, indent=1)
print(len(rows), "memories")
