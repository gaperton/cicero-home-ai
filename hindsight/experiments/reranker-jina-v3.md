# Reranker: Jina v3 against Qwen3-Reranker 0.6B (2026-11-21)

Both rerankers run on vLLM 0.33.0rc1 on `seneca`: `jinaai/jina-reranker-v3` on
`:8082` (32K context), `Qwen/Qwen3-Reranker-0.6B` on `:8080` (4096 per pair).
Hindsight 1.1.0 moved from Qwen with 150 candidates to Jina with 100, with Qwen
as failover member 1. Later that day Jina moved to `seneca:8080`, Qwen was
retired, and member 1 became `rrf`.

## Method

Scripts are in [`reranker-eval/`](reranker-eval/); run them with `python3 -I`.

1. `gen_questions.py`: 100 `world`/`experience` memories each from
   `psychology`, `teams-chat` and `hermes` (fixed hash order). `qwen-local`
   (thinking off) wrote one English and one Russian search question per memory
   without copying its wording. That gives 600 queries, each labelled with its
   source memory.
2. `collect_pools.py`: one traced recall per query against live Hindsight
   (`types` world+experience). The trace holds the full RRF-fused order and,
   for each reranked candidate, its recency, temporal and proof-count factors.
3. `rerank_all.py`: rerank the top 50, 100 and 150 RRF candidates with each
   model. Document text is built as Hindsight builds it
   (`[Date: …] context: text`). Qwen's scores matched the production trace with
   the same top 10. The remaining differences (median 0.0001) come from vLLM
   batching.
4. `analyze.py`: rank of the source memory under four orders. **RRF** is no
   reranker. **raw** is the reranker's own score order. **final** is what
   Hindsight returns: scores in [0,1] pass through, others get a sigmoid, then
   each score is multiplied by `(1+0.2(recency−0.5))(1+0.2(temporal−0.5))(1+0.1(proof−0.5))`.
   **rrf-final** is the same boosts applied to Hindsight's no-reranker seed
   (RRF rank mapped to 1.0…0.1).

The simulated Qwen@150 final order matched production in aggregate (MRR@10
0.330 simulated against 0.329 measured from the returned results).

## Results (600 queries)

The source memory was in the RRF top 50/100/150 for 94.3% / 99.0% / 99.5% of
queries.

| Window | Order | H@1 | H@5 | H@10 | MRR@10 |
| --- | --- | --- | --- | --- | --- |
| 50 | no reranker (rrf-final) | 0.162 | 0.468 | 0.643 | 0.293 |
| 50 | Qwen raw | 0.822 | 0.923 | 0.930 | 0.866 |
| 50 | Jina raw | 0.877 | 0.935 | 0.937 | 0.903 |
| 50 | Qwen final | 0.287 | 0.537 | 0.628 | 0.392 |
| 50 | Jina final | 0.875 | 0.933 | 0.937 | 0.902 |
| 100 | no reranker (rrf-final) | 0.148 | 0.445 | 0.640 | 0.278 |
| 100 | Qwen raw | 0.850 | 0.957 | 0.968 | 0.899 |
| 100 | Jina raw | 0.908 | 0.982 | 0.983 | 0.941 |
| 100 | Qwen final | 0.260 | 0.497 | 0.572 | 0.361 |
| 100 | **Jina final** | 0.907 | 0.978 | 0.983 | **0.939** |
| 150 | no reranker (rrf-final) | 0.130 | 0.422 | 0.632 | 0.261 |
| 150 | Qwen raw | 0.838 | 0.955 | 0.973 | 0.893 |
| 150 | Jina raw | 0.905 | 0.983 | 0.988 | 0.941 |
| 150 | Qwen final (previous production) | 0.232 | 0.463 | 0.533 | 0.330 |
| 150 | Jina final | 0.903 | 0.977 | 0.988 | 0.939 |

- **Raw order:** Jina beats Qwen at every window (at 150, better on 80 queries
  and worse on 30, sign test p = 2e-6). The gain is largest in Russian.
- **Final order:** Qwen collapses. A median query has 44 of 150 candidates
  scored above 0.99 (p90: 147), so the ±10% recency boost reorders those
  near-ties by date. On `teams-chat` Qwen final scored MRR@10 0.056, below no
  reranker (0.286). Jina's scores do not saturate, and its final order is
  within 0.002 of its raw order.
- **Window:** Jina is level from 100 to 150 (MRR@10 0.939 both, H@10 0.983 vs
  0.988), and 50 loses the 5.7% of sources ranked 51–150 by RRF. Qwen raw
  peaks at 100.
- **By group** (Jina final MRR@10 at 100): `hermes` 0.968, `psychology` 0.940,
  `teams-chat` 0.908, English 0.963, Russian 0.915.

Latency, one request at a time (50 queries):

| Window | Qwen p50 / p90 | Jina p50 / p90 | Jina prompt tokens p50 / max (600 queries) |
| --- | --- | --- | --- |
| 50 | 0.16 / 0.23 s | 0.16 / 0.36 s | 5.6K / 10.6K |
| 100 | 0.29 / 0.45 s | 0.40 / 1.04 s | 10.8K / 20.8K |
| 150 | 0.42 / 0.65 s | 0.77 / 2.03 s | 15.8K / 30.4K |

With four requests in flight, Jina's p50 rose to about 2.2 s and its p90 to
5–6 s at every window; Qwen stayed under 1.3 s.

Jina's score for the same document changes slightly with the other documents
in the request (median 0.004 between windows 50 and 150), as a listwise model
should. Over 32,768 prompt tokens, vLLM rejects the whole request with HTTP
400; that is what the Qwen failover member catches.

## Why Qwen did badly

The Qwen serving is correct. On one `en` pool per bank, Qwen3-Reranker-0.6B run on CPU
with the model card's template matched vLLM's scores (Spearman 0.99 / 0.94 /
0.99) and the same saturation: 93, 150 and 11–12 of 150 candidates above 0.99
for `psychology`, `teams-chat` and `hermes`. Without the template, scores did
not correlate with vLLM's (about 0). The model answers "yes, relevant" for any
memory about the same people and topic, which on `teams-chat` is nearly all of
them.

Hindsight's combination did not change either: `apply_combined_scoring` and
the [0,1] pass-through are the same in 0.10.1 as in 1.1.0. The 2026-10-08
"150 is the knee" note (+0.04 nDCG@10 over 100) measured Qwen's own order,
which this test confirms is good (MRR@10 0.89). Hindsight's final order was not
measured before this test.

## Live check

After the switch, 200 of the queries went through live Hindsight. Jina@100
returned the source memory in the top 10 for 99.5% of them, with MRR@10 0.962.
On the same queries, the earlier Qwen@150 production order scored 48.0% and
0.292. No recall failed over.

## Hindsight 1.2.3

After the upgrade (Jina on `:8080`, `rrf` fallback), the same 200 queries gave
MRR@10 0.948 and H@10 0.995 (1.1.0: 0.962 and 0.995). 1.2.3 fills the top-100
pool differently (the same set for only 39 of 200 queries), but the source
memory stayed in the pool for all 200 at the same median RRF rank (6). The
difference is 5 queries that lost first place.
