# Load Test

## Goal

Find out how many customers and staff the system can serve at the same time, where it slows
down, and whether it stays within the requirements:

- NFR-1: webhooks answered in under 1 second (otherwise Meta retries and may disable the webhook);
- NFR-4: at least 50 concurrent chatting customers without errors.

## What was tested

**Tool:** [Locust](https://locust.io) 2.48, script [`loadtest/locustfile.py`](../loadtest/locustfile.py).

**Simulated users** (weights = share of users):

| User type | Weight | Behaviour | Wait between actions |
|---|---|---|---|
| Customer (web chat) | 6 | 4× a text question (Bangla / Banglish / English), 1× a product screenshot with "eta koto?" | 2–6 s |
| Meta webhook | 3 | Messenger message delivery from up to 300 different customers | 1–3 s |
| Shop agent | 1 | Dashboard polling: inbox list, stats, orders | 3–5 s |

**What is excluded on purpose:** the Claude API call. The server ran with `LLM_MODE=mock`, which
answers from the retrieved context without calling Claude. This measures **our own system**
(HTTP, database, image and text embedding, FAISS search, webhook handling) without spending money
and without measuring Anthropic's servers. Claude's own latency is measured separately per reply
in production and shown in the dashboard (`llm_ms`).

**Setup:** server started the same way as in production: one Uvicorn worker, `EMBED_BACKEND=onnx`
(int8 models, as on the 1 GB server), `OMP` threads 2. Hardware: the development PC (Ryzen 5 3600)
running both Locust and the server. Database: SQLite in WAL mode (production uses PostgreSQL,
which handles concurrent writes better, so these numbers are conservative for the DB part).
Each run: 60 seconds, ramp-up 10 users/s.

```bash
# server
EMBED_BACKEND=onnx LLM_MODE=mock uvicorn app.main:app --port 8000
# load
locust -f loadtest/locustfile.py --host http://127.0.0.1:8000 --headless -u 100 -r 10 -t 60s --csv docs/results/load_100u
```

Raw results: `docs/results/load_*_stats.csv` (and `*_stats_history.csv` for time series).

## Results

Times in milliseconds. 0 failures in every run.

### 20 users (≈ 6.7 requests/s)

| Endpoint | Requests | p50 | p95 | p99 |
|---|---|---|---|---|
| `/api/chat` text | 137 | 9 | 160 | 310 |
| `/api/chat` image | 48 | 75 | 170 | 445 |
| `/webhooks/messenger` | 184 | 2 | 3 | 38 |
| `/api/admin/conversations` | 19 | 130 | 250 | 250 |
| **All** | 400 | 8 | 160 | 280 |

### 50 users (≈ 16 requests/s)

| Endpoint | Requests | p50 | p95 | p99 |
|---|---|---|---|---|
| `/api/chat` text | 349 | 12 | 210 | 460 |
| `/api/chat` image | 85 | 100 | 290 | 670 |
| `/webhooks/messenger` | 444 | 2 | 8 | 40 |
| `/api/admin/conversations` | 46 | 200 | 310 | 400 |
| **All** | 954 | 9 | 210 | 400 |

### 100 users (≈ 30 requests/s): before and after the fix

| Endpoint | p50 before | p50 after | p95 before | p95 after | p99 before | p99 after |
|---|---|---|---|---|---|---|
| `/api/admin/conversations` | 310 | **23** | 1200 | **100** | 1468 | **120** |
| `/api/chat` text | 47 | 34 | 660 | 450 | 1300 | 1100 |
| `/api/chat` image | 160 | 150 | 1200 | 610 | 1500 | 920 |
| `/webhooks/messenger` | 2 | 2 | 25 | 9 | 81 | 18 |
| **All** | 13 | 10 | 460 | **280** | 1300 | **750** |

The "after" run had a **larger** database (564 conversations, up from ~400), so the improvement is
not caused by less data.

## Bottleneck found and fixed

At 100 users the inbox list (`GET /api/admin/conversations`) was the slowest endpoint (p50 310 ms,
p95 1.2 s). Agents poll it every 4 seconds, so it also slowed the chat requests competing for the
same worker.

**Cause:** to show the last message preview, the endpoint loaded *every message of every
conversation* (`conversation.messages[-1]`), an N+1 query pattern whose cost grows with total chat
history.

**Fix** (`backend/app/api/routes.py`): one grouped query fetches only the last message per
conversation (`MAX(message.id) GROUP BY conversation_id`), and customers are loaded with
`selectinload`. Result: inbox p50 310 → 23 ms (13× faster), overall p95 460 → 280 ms.

## Other observation: the 2-second "localhost" delay

The first runs used `http://localhost:8000` and showed requests of exactly ~2 seconds on every
endpoint, even the trivial webhook. Cause: on Windows, `localhost` resolves to IPv6 `::1` first;
the server listens on IPv4 only, so each new connection waits for the IPv6 attempt to time out.
Using `127.0.0.1` removed it. This is a test-client artefact, not a server problem (in production
nginx connects to the backend by Docker service name).

## Capacity estimate

- **Our system** handles ~30 requests/s on one worker with p95 under 300 ms. A real chatting
  customer sends a message every 20–60 seconds, so one worker covers **several hundred
  simultaneously chatting customers**, far beyond a small Facebook shop (usually < 20 at once).
- **Webhooks** stay at p99 ≤ 81 ms even under load, far under Meta's timeout (NFR-1 met).
- **The real limit in production is the LLM**: each AI reply takes seconds and costs tokens.
  Replies run in background threads, so slow AI calls don't block webhooks. The thread pool
  (default 40) and the Anthropic rate limit for the account set the ceiling on simultaneous AI
  replies.
- **Images** cost ~10× a text query (CLIP embedding ~65 ms). At 100 users, image p95 was 610 ms.

## How to scale further

1. Move the AI step to a job queue (e.g. Redis + worker), so webhook handling and AI replies scale
   separately.
2. Run 2 Uvicorn workers on a 2 GB server (each loads the models: +~300 MB per worker).
3. Serve product images and uploads from object storage (Alibaba OSS) with a CDN.
4. Cache identical frequent questions ("delivery charge koto?") for a few minutes.

## Not tested yet

- The full stack in Docker on the Alibaba server (1 GB RAM, 2 vCPU). This test should be repeated
  there after deployment; results go in `docs/results/server_*`.
- End-to-end with real Claude calls (costs money): planned as a small run (e.g. 5 users × 2 minutes)
  to measure real reply latency and token cost per reply.
