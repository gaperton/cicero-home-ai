# Hindsight

Hindsight is the agent-memory server on `cicero`. It runs bare-metal from a
Python virtual environment as systemd user services, stores memories in the
host PostgreSQL, takes every LLM call from the local radiance stack (`rad/`),
and reranks on `seneca.local`.

## Components

| Component | Endpoint | Runs as | Choice |
| --- | --- | --- | --- |
| Hindsight API | `http://cicero.local:8888` | `hindsight.service` | `hindsight-api` 1.2.3 from PyPI |
| Control Plane (web UI) | `http://cicero.local:9999` | `hindsight-ui.service` | `@vectorize-io/hindsight-control-plane`, same version as the API |
| Database | local socket, `127.0.0.1:5432` | host PostgreSQL 18 | database `hindsight` with `vector` and `pg_trgm`, role `gaperton`, peer authentication |
| LLM (Retain, Consolidation, Reflect) | `http://127.0.0.1:8080/v1` | `cicero-rad.service` | the active radiance profile (Qwen3.8-27B or Qwen3.8-Flash-Next), model id `qwen-local` |
| Reranker | `http://seneca.local:8080/v1` | vLLM on `seneca` | `jinaai/jina-reranker-v3`, model id `jina-reranker-v3` |
| Embeddings | in-process | `hindsight.service` | `BAAI/bge-m3` on CPU, 1024 dimensions |

## How the components connect

```text
 LAN clients (agents, MCP)          browser
          |                            |
          v                            v
   Hindsight API :8888  <-------  Control Plane :9999
          |
          +--> PostgreSQL (local socket)             memories, vectors, llm_requests
          +--> bge-m3 on CPU (in-process)            embeddings
          +--> radiance :8080  qwen-local            Retain, Consolidation, Reflect
          +--> seneca.local:8080  jina-reranker-v3   Recall reranking
```

- **Retain** extracts facts with the local Qwen, with thinking disabled.
- **Consolidation** merges facts into observations with the local Qwen, with
  thinking disabled, one fact per batch.
- **Recall** embeds the query on CPU, fuses the retrieval arms with RRF, keeps
  the top 100 candidates, and reranks them in one `/v1/rerank` request to Jina
  on `seneca`. Jina v3 is listwise: the query and all 100 candidates share one
  32K-token context, and an overflow fails the request with HTTP 400 (100
  candidates peaked at 21K tokens on real banks). When the request fails
  (overflow, or `seneca` down), chain member 1 (`rrf`) keeps the fused order,
  so the recall still answers. Rerank queries and candidate memories cross the
  LAN to `seneca`.
- **Reflect** runs its agent loop on the local Qwen at the model's default
  thinking effort. Mental-model refresh runs the Reflect pipeline with the same
  model. radiance rejects `reasoning_effort: "max"` (it takes `none`,
  `minimal`, `low`, `medium`, `xhigh`), so no effort is set.

radiance fills both cards' VRAM, so the reranker cannot run as a local sidecar.
The radiance stack is shared with Open WebUI and other clients and serves 8
sequences. Hindsight is limited to 4 concurrent LLM calls overall and 3 per
operation; each call must acquire both limits.

## Configuration

`hindsight.service` loads `~/.config/hindsight/hindsight.env`, a symlink to
the active profile `hindsight-qwen3.8-flash-next.env`. Profiles are not tracked
in this repository; keep them mode `600`. Restart the API after editing or
switching.

| Setting | Value |
| --- | --- |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` | `openai`, `http://127.0.0.1:8080/v1`, `qwen-local` |
| `REFLECT_LLM_PROVIDER` / `REFLECT_LLM_BASE_URL` / `REFLECT_LLM_MODEL` | same as `LLM_*`; refresh inherits it |
| `LLM_MAX_CONCURRENT` | `4` |
| `RETAIN_` / `REFLECT_` / `CONSOLIDATION_LLM_MAX_CONCURRENT` | `3` each |
| `MENTAL_MODEL_REFRESH_CONCURRENCY` | `3` |
| `LLM_TIMEOUT` | `300` s per request, Reflect included |
| `REFLECT_WALL_TIMEOUT` | `600` s per Reflect |
| `REFLECT_MAX_CONTEXT_TOKENS` | `200000` |
| `LLM_STRICT_SCHEMA` | `true` |
| `RETAIN_` / `CONSOLIDATION_LLM_EXTRA_BODY` | `{"chat_template_kwargs":{"enable_thinking":false}}` |
| `CONSOLIDATION_LLM_BATCH_SIZE` | `1` |
| `RETAIN_MISSION` | `Every fact object must end with "causal_relations" followed by "from_attachments": write "from_attachments": null when the content has no attachments.` |
| `EMBEDDINGS_PROVIDER` / `EMBEDDINGS_LOCAL_MODEL` | `local`, `BAAI/bge-m3`, CPU forced |
| `RERANKER_PROVIDER` / `RERANKER_LITELLM_API_BASE` / `RERANKER_LITELLM_MODEL` | `litellm`, `http://seneca.local:8080/v1`, `jina-reranker-v3` |
| `RERANKER_1_PROVIDER` | `rrf` (fused order when Jina fails) |
| `RERANKER_MAX_CANDIDATES` / `RERANKER_LITELLM_MAX_TOKENS_PER_DOC` | `100`, `3072` |

All names carry the `HINDSIGHT_API_` prefix.

`RETAIN_MISSION` works around a vLLM structured-output bug. The strict schema
requires `from_attachments`, which Hindsight's Retain prompt never mentions; when
the model tries to close a fact without it, the grammar only allows whitespace
and generation loops until `max_tokens`. Naming the field removed the loops (0 of
64 against 2 of 8 without it). It is kept on radiance, where it is harmless. A
bank with its own retain mission overrides this setting and needs the same
sentence appended; `teams-chat` has it.

Jina replaced Qwen as the primary reranker on 2026-11-21 (see
[`experiments/reranker-jina-v3.md`](experiments/reranker-jina-v3.md)). After
reranking, Hindsight multiplies each score by recency and temporal boosts
(±10% each). Qwen gives dozens of candidates per query scores above 0.99, so
those boosts reordered its top results by date, and the source memory reached
the top 10 in 53% of test queries. Jina's scores do not saturate, and Jina's
final order kept it in the top 10 in 98%. Qwen no longer runs on `seneca`.

Changing the embedding model after memories exist requires re-embedding the
stored data and rebuilding its vector indexes.

## Files

| Path | Purpose |
| --- | --- |
| `hindsight/update.sh` | Back up PostgreSQL, upgrade the API and the matching Control Plane, and verify both |
| `hindsight/ui/` | Control Plane installer and its systemd user unit |
| `hindsight/benchmark/` | End-to-end benchmark of the Hindsight service, and the recorded workload shape |
| `hindsight/experiments/` | Dated investigations and incidents, including the earlier llama.cpp and vLLM deployments |
| `~/.local/share/hindsight/venv` | API Python environment |
| `~/.local/share/hindsight/cache/huggingface` | Embedding-model cache |
| `~/.local/share/hindsight-control-plane` | Control Plane npm install |
| `~/.config/hindsight/hindsight.env` | Active API profile (symlink) |
| `~/.config/hindsight/control-plane.env` | Control Plane access key |
| `~/.config/systemd/user/hindsight.service` | API unit |
| `~/.config/systemd/user/hindsight-ui.service` | Control Plane unit |

## Operation

```bash
systemctl --user status hindsight.service hindsight-ui.service
journalctl --user -u hindsight.service -f
systemctl --user restart hindsight.service      # after changing the profile
./hindsight/ui/install.sh                       # install or refresh the Control Plane
./hindsight/update.sh                           # upgrade to the latest release
./hindsight/update.sh 0.10.1                    # upgrade to a specific release
```

When the version changes, `update.sh` writes a PostgreSQL dump to
`~/backups/hindsight/` before it upgrades the API package. The API applies
database migrations on startup.

Health checks:

```bash
curl -fsS http://cicero.local:8888/health       # API and database pool
curl -fsS http://127.0.0.1:8080/health          # radiance
curl -fsS http://seneca.local:8080/health       # reranker (Jina) on seneca
```

The default API namespace is `http://cicero.local:8888/v1/default`; the schema
is at `/openapi.json`. Read the Control Plane access key with:

```bash
sed -n 's/^HINDSIGHT_CP_ACCESS_KEY=//p' ~/.config/hindsight/control-plane.env
```

## Database and backups

```bash
psql --dbname hindsight
pg_dump --dbname=hindsight --format=custom \
  --file="$HOME/backups/hindsight/hindsight-$(date +%Y%m%d-%H%M%S).dump"
pg_restore --list ~/backups/hindsight/hindsight-TIMESTAMP.dump
```

Stop Hindsight before restoring its database. The `llm_requests` table records
every LLM call with its operation, token counts and duration.

## Security

- The API has no authentication or TLS. Keep port 8888 on the trusted LAN.
- The Control Plane requires its access key, but keep port 9999 on the LAN too.
- PostgreSQL stays bound to localhost.
- All LLM calls stay on `cicero`. Recall queries and candidate memories go to
  `seneca.local` over the LAN, unencrypted, for reranking.
- Do not commit the profile, credentials or memory data to this repository.
