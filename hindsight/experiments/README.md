# Hindsight experiments

Historical measurements and investigations live here so the main Hindsight
README can describe only the active deployment.

| Document | Contents |
| --- | --- |
| [`2026-08-installation-and-tuning-log.md`](2026-08-installation-and-tuning-log.md) | August 2026 installation audit, incidents, reranker measurements, GPT-OSS template work, operation benchmarks, and model comparisons. |
| [`gemma4.md`](gemma4.md) | Focused Gemma 4 deployment configuration, failure analysis, mitigations, and validation results. |
| [`reranker-jina-v3.md`](reranker-jina-v3.md) | Jina v3 against Qwen3-Reranker 0.6B on 600 labelled queries at 50/100/150 candidates; scripts in `reranker-eval/`. |
| [`../benchmark/README.md`](../benchmark/README.md) | Database-derived Hindsight workload shape. |

These files are evidence and history. They describe the llama.cpp and vLLM
stacks, since removed; the scripts and presets they name are in git history.
For ports, versions, active models, and operational commands, use
[`../README.md`](../README.md).
