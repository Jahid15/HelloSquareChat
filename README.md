# HelloSquareChat — Multimodal RAG Customer Support for Facebook Commerce

An AI sales and support assistant for a Bangladeshi Facebook shop. Customers message the shop on
**Facebook Messenger**, **WhatsApp** or the **website chat** in Bangla, English or Banglish, or send a
**screenshot of a product**. The system recognises the product from the picture, retrieves the
right prices and policies, answers like a shop salesperson, **takes orders**, and hands difficult
chats to a human. Shop staff manage everything from a responsive web dashboard.

## Live demo

| | |
|---|---|
| Dashboard (no password needed) | <https://hellosquarechat.147-139-190-202.sslip.io> |
| Customer chat (try a question or a product photo) | <https://hellosquarechat.147-139-190-202.sslip.io/chat> |
| API docs | <https://hellosquarechat.147-139-190-202.sslip.io/docs> |
| Source code | <https://github.com/Jahid15/HelloSquareChat> |
| Project files (Google Drive) | <https://drive.google.com/drive/folders/10tBZywNz6_w_8ghB9jrAwrkYfVO-wPIr?usp=sharing> |

The live demo runs on an Alibaba Cloud VPS (2 vCPU, 1 GB RAM shared with another site) as a systemd
service behind nginx with a Let's Encrypt HTTPS certificate: Python 3.12, SQLite, int8 ONNX models
(`EMBED_BACKEND=onnx`) and `ADMIN_LOGIN=false` so reviewers can open the dashboard without a
password. Replies are written by `claude-haiku-5-5`.

> **Demo shop.** "HelloSquareChat" and its five products are invented for this academic project
> (earbuds, smart watch, power bank, rechargeable fan, Bluetooth speaker). All prices, phone numbers
> and addresses are fictional.

| | |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy (PostgreSQL / SQLite) |
| Retrieval | OpenCLIP ViT-B-32 (images), multilingual Sentence-Transformer (text), FAISS |
| LLM | Claude (Anthropic API), tool use for orders and handover |
| Frontend | React 19 + Vite + TypeScript, responsive (desktop, tablet, phone) |
| Channels | Messenger + WhatsApp Cloud API webhooks (one Meta app), website chat |
| Deployment | Docker Compose (PostgreSQL + backend + nginx), Alibaba Cloud ECS (1 GB RAM) |

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Quick start (local PC)](#quick-start-local-pc)
- [Run with Docker](#run-with-docker)
- [Connect Messenger and WhatsApp](#connect-messenger-and-whatsapp)
- [Add real product photos and videos](#add-real-product-photos-and-videos)
- [Test lab: reply breakdown and model comparison](#test-lab-reply-breakdown-and-model-comparison)
- [API usage and cost tracking](#api-usage-and-cost-tracking-dashboard--usage)
- [Evaluation results](#evaluation-results)
- [Project structure](#project-structure)
- [Documentation index](#documentation-index)

## What it does

**For customers (Messenger / WhatsApp / web chat)**
- Ask anything about products, prices, colours, stock, delivery, payment (COD, bKash, Nagad),
  returns and warranty, in Bangla, English or Banglish. The reply comes in the same style.
- Send a photo or a screenshot of a product video; the bot identifies which product it is.
- Place an order in the chat: the bot collects name, phone and address, quotes the exact total
  (delivery charge by zone, free delivery from ৳3000), and creates the order only after the customer
  confirms.
- Check or cancel their own orders.
- Ask for a human at any time.

**For shop staff (dashboard)**
- **Inbox**: all conversations from all channels in one place, live. Each AI reply shows what it
  retrieved, which tools it used, latency and token use.
- **Human handover**: the AI hands over angry customers, returns, wholesale and anything it can't
  answer. Staff can take over any chat, reply, and hand it back to the AI. If a staff member replies
  from **Meta Business Suite**, the bot notices and pauses for that customer.
- **Orders**: status workflow (pending → confirmed → shipped → delivered / cancelled / returned),
  with stock restored on cancel.
- **Customers**: profiles collected from chats (name, phone, address, district, notes), order
  history and total spent.
- **Products**: change price and stock; the AI uses the new values immediately.
- **Follow-ups**: reminders such as "call to confirm the advance payment" with due dates.
- **Overview**: chats waiting for a human, pending orders, revenue, % answered by AI, median reply time.

## Architecture

```mermaid
flowchart LR
    subgraph Channels
        M[Messenger] -->|webhook| W
        WA[WhatsApp Cloud API] -->|webhook| W
        WEB[Website chat] -->|/api/chat| S
    end
    W[Webhook handler<br/>signature check, dedupe,<br/>reply in background] --> S[Chat service]
    S -->|save| DB[(PostgreSQL<br/>customers, conversations,<br/>messages, orders)]
    S --> R[Multimodal retriever]
    R -->|image| CLIP[OpenCLIP image embedding] --> FI[(FAISS image index<br/>product photos +<br/>video frames)]
    R -->|text| ST[Multilingual text embedding] --> FT[(FAISS text index<br/>products, policies, FAQ)]
    R -->|keywords| AL[Bangla/Banglish aliases]
    S --> A[Claude agent]
    A -->|tools| T[quote_order, create_order,<br/>get_my_orders, cancel_order,<br/>save_customer_info,<br/>handover_to_human]
    T --> DB
    A -->|reply| S -->|Send API| Channels
    D[React dashboard] -->|/api/admin| DB
```

**How one message is answered**

1. A webhook arrives. The handler checks Meta's signature, drops duplicates (Meta retries) and
   returns `200` immediately; the work continues in the background.
2. The message and any picture are saved. If a human owns the chat, the bot stays silent.
3. **Retrieval**
   - Picture: OpenCLIP embedding → FAISS search over product photos and video frames → best score
     per product. A score above the threshold counts as a confident match.
   - Text: multilingual embedding → FAISS top-k chunks from products, policies and FAQ, plus a
     keyword match on Bangla/Banglish product names ("ঘড়ি", "charger fan", "airpods").
4. **Generation**: Claude receives the shop rules and catalogue (cached system prompt), the
   conversation history, the customer's picture, and the retrieved context. The context goes in a
   separate operator-level system message, never mixed with the customer's words, which protects
   against prompt injection.
5. **Tools**: Claude can quote and create orders, look up and cancel the customer's own orders, save
   profile details, and hand over to a human. **All prices, totals, stock and validation are computed
   in Python, never by the model.**
6. The reply is saved with retrieval scores, tool calls, tokens and latency, then sent back through
   the same channel. If the AI fails (outage, refusal), the customer gets a polite message and the
   chat is flagged for a human.

**Running on a 1 GB server.** With PyTorch, the two embedding models use about 1.26 GB RAM. For
the server they are exported to **int8 ONNX** and run with onnxruntime, and the 250k-word
multilingual tokenizer runs on plain SentencePiece instead of the Hugging Face tokenizer. Together
that brings the backend to **~436 MB** with retrieval quality unchanged (see
[docs/REPORT.md](docs/REPORT.md)).

## Quick start (local PC)

Requirements: Python 3.12, Node 20+, a Claude API key (for real AI replies).

```bash
# 1. Backend
cd backend
py -3.12 -m venv .venv                  # Windows  (Linux/macOS: python3.12 -m venv .venv)
.venv\Scripts\activate                  # Windows  (Linux/macOS: source .venv/bin/activate)
pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-dev.txt
copy .env.example .env                  # then put your ANTHROPIC_API_KEY in .env

python -m scripts.make_placeholder_media   # demo pictures until real photos are added
python -m scripts.build_index              # builds data/index/torch/
uvicorn app.main:app --reload --port 8000

# 2. Frontend (new terminal)
cd frontend
npm install
npm run dev                                # http://localhost:5173
```

- Dashboard: <http://localhost:5173> (password from `ADMIN_PASSWORD`, default `admin123`)
- Customer test chat: <http://localhost:5173/chat>
- API docs: <http://localhost:8000/docs>

No API key yet? Set `LLM_MODE=mock` in `.env`: everything works except the replies are a
retrieved snippet instead of an AI answer.

**Optional: use the small server models locally**

```bash
python -m scripts.export_onnx                  # once: writes backend/models/onnx/
set EMBED_BACKEND=onnx                         # (Linux/macOS: export EMBED_BACKEND=onnx)
python -m scripts.build_index                  # builds data/index/onnx/
```

**Tests**

```bash
cd backend
python -m pytest -q                            # 28 tests: order maths, validation, webhooks, handover, API, knowledge base
python -m eval.evaluate_retrieval              # retrieval accuracy (Bangla / Banglish / English, images)
```

## Run with Docker

```bash
cp backend/.env.example backend/.env           # fill in the keys
docker compose up --build                      # http://localhost:8080
```

Compose starts PostgreSQL, the backend (int8 ONNX models, no PyTorch) and nginx, which serves the
dashboard and forwards `/api`, `/media` and `/webhooks` to the backend. The first build exports
the ONNX models in a temporary build stage, so it takes a while and needs internet access.
Server deployment: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Connect Messenger and WhatsApp

One Meta app serves both channels. Webhook URLs:

| Channel | Callback URL | Fields to subscribe |
|---|---|---|
| Messenger | `https://<your-domain>/webhooks/messenger` | `messages`, `message_echoes` |
| WhatsApp | `https://<your-domain>/webhooks/whatsapp` | `messages` |

The verify token is `META_VERIFY_TOKEN` from `.env`. Meta requires HTTPS, so for local testing use
a tunnel (Cloudflare Tunnel or ngrok). Step-by-step: [docs/META_SETUP.md](docs/META_SETUP.md).

## Knowledge base builder (dashboard → Knowledge)

Everything the bot knows is entered and checked in the dashboard, not in files:

- **Checklist.** 12 policy sections (shop profile, delivery zones and charges, payment and COD /
  advance rules, order process, returns, refunds, cancellation, warranty, offers, wholesale, bot
  behaviour, FAQ) and every product, each with a completeness score. Required and recommended
  fields are marked; missing ones are listed and clickable. Every section and product has
  **custom fields** and notes for anything the form doesn't cover.
- **Products with variants.** Add options (Color, Size…) and press *Generate variants*: every
  combination gets its own SKU, price, regular price, stock and photos. The bot orders by variant SKU.
- **Photos, videos, voice notes, documents** per variant (or shared). Each upload is checked in the
  background: resolution, blur, brightness, duplicates, "looks like another product" (CLIP);
  Claude labels photos (front / back / in-hand / packaging…), checks the colour matches the
  variant, and writes a caption. Videos give 8 key frames (ffmpeg) for image search, and speech is
  transcribed with Whisper large-v3 (Bangla) when installed; Claude cleans the transcript and flags
  claims that contradict the catalogue (e.g. "750 Tk" in a video when the price is 990).
  Files are renamed after their label and sorted into
  `data/catalog/products/<CODE>-<name>/<variant>/{images,videos,audio,docs}/` with a JSON sidecar.
- **Advisor panel.** Built-in questions an experienced Bangladeshi online seller would ask
  ("Should you take pre-orders for this product?", "Who pays the courier when a parcel is
  refused?"…). Answers become knowledge for the bot. *Ask the advisor* runs Claude Opus 5.5 as a
  seasoned f-commerce owner: it reads the section or product with the rest of the shop and returns
  findings (critical / important / suggestion / question) with a ready-to-apply value and common
  practice. It may search the web and must cite a page before naming another company or a number.
  A whole-shop review looks for contradictions between sections.
- **Build vector database.** One button rebuilds the FAISS indexes from the knowledge base; the
  page shows when knowledge changed since the last build. The bot keeps answering from the old
  index while a build runs.

On first start the demo shop (`data/shop/*`) is imported, with some refund and pre-order details
left empty on purpose so the checklist and advisor have something to show.
`python -m scripts.build_index` does the same build from the command line.

## Test lab: reply breakdown and model comparison

`/chat` is the customer's view. **Dashboard → Test lab** is the admin view of the same bot.

**Choose the AI first.** The lab opens with "Which AI should answer?": Claude models, OpenRouter models
and any other provider. Pick one for a normal test, or **up to 4 to compare them side by side**: you type
once as the customer, the message goes to every AI at the same time, and each AI answers in its own
column (its own chat and memory) with reply time, cost in USD and Taka, tokens, and a Breakdown per reply.
This shows real differences quickly, e.g. which model actually calls the photo tool, keeps the customer's
language, or asks for the order details. "Change AI" goes back to the choice; "New chat" restarts with the same AIs.

**OpenRouter** (one key, hundreds of models: GPT, Gemini, DeepSeek, Qwen, Llama…) is built in:
put `OPENROUTER_API_KEY=sk-or-…` in `backend/.env` and restart. Settings → OpenRouter checks the key and
credit, lists the models shown in the pickers, and searches OpenRouter's full model list (prices and
abilities come from OpenRouter, newest first). Each reply's cost is what OpenRouter actually charged.
Models that cannot use tools get no tools (they cannot send photos or place orders), and models that cannot
read images get the photo-search result instead of the photo; the breakdown says so.

In one-AI mode:

- **Model per message.** Pick provider, model and effort before each message.
- **Breakdown of every reply** (also in Inbox → details → Full breakdown), with time, tokens and cost
  (USD and Taka) per step:
  1. customer message (text / photo)
  2. question → vector (model, 384 numbers) and photo → vector (OpenCLIP, 512 numbers)
  3. FAISS search: every passage scanned with its score, which chunks were kept and why others were skipped;
     for photos the nearest product photos and the threshold decision (confident match or not)
  4. keyword matches (product aliases, policy words) and what they added
  5. the exact context the AI receives, or what happens when nothing is found
  6. the full prompt: system instructions, chat memory, customer message, context, tools, model settings
  7. each AI call: reasoning summary (lab only), text, tool requests, stop reason, tokens, cost
  8. each tool call: input, result, and for photos how they were chosen (candidates, labels, skipped files)
  9. the reply and photos sent, and how they are delivered on each channel
- **Compare models.** Re-answer a customer message with up to 4 models side by side (reply, photos,
  time, cost, tools, breakdown). Dry run: orders, stock and profile changes are rolled back.

**Dashboard → Settings** chooses the AI that answers customers (no restart). Besides Claude, any
OpenAI-compatible provider can be added (OpenAI, Google Gemini, OpenRouter, Groq, DeepSeek, local
Ollama) with its base URL, key, model names and prices. Keys are stored in the database and never
sent back to the browser. Breakdowns are stored in `reply_traces`; the system prompt is stored once
per version in `prompt_texts`.

### Customers who send many messages quickly

People often split one question over several short messages ("hi" / "earbuds ache?" / "kalo ta r dam?").
Answering each one separately would start overlapping AI runs, give duplicate replies and cost several
times as much. Instead, each conversation has a small batcher (`app/services/chat.py`):

1. Every message is saved at once (the Meta webhook and the chat endpoints return immediately).
2. The reply waits until the customer has sent nothing for **4 s** ("seconds between 2 messages that still
   count as one"), but never more than **15 s** after the first
   message (Settings → "Customers who send many messages quickly"; `REPLY_QUIET_SECONDS`,
   `REPLY_MAX_WAIT_SECONDS`; 0 = answer every message on its own).
3. All waiting messages (text and photos) go to retrieval and the AI as **one turn**, and one reply answers them.
   Only one reply runs at a time per conversation.
4. People type at different speeds, so a pause is never a perfect signal. If a new message arrives while the
   reply is still being written, that **draft is thrown away** and all messages are answered together
   (at most 2 times; its small cost is still recorded). A draft that already placed or cancelled an order,
   saved customer details or handed over to a human is always sent, and the new message gets the next reply.
5. The breakdown starts with "Customer messages (N, answered together)" and "Waited for the customer to
   finish typing" (plus "Draft thrown away: customer kept typing" with the unsent draft); the reply's `meta.answers` lists the message ids it answered. Compare models re-runs the whole burst.

**Many customers at the same time.** Every conversation has its own timer and batch, so messages from
different customers never mix. At most `MAX_PARALLEL_REPLIES` (default 6) replies are written at the same
time across all customers; the rest wait their turn in arrival order (the breakdown then shows "Waited for a
free reply slot"), and messages a customer sends while waiting join that same reply. This protects the
1 GB server and the AI rate limit during a rush. `GET /api/health` shows `replies: {writing, queued, limit}`.
The wait between messages can also be changed in the Test lab header ("Messages within 4 s = one reply").

Both test screens behave the same way: you can keep sending while the bot is "typing", like on Messenger.
Messages left unanswered by a restart are answered when the server starts again (if under 15 minutes old).

## API usage and cost tracking (dashboard → Usage)

Every Claude request (customer replies, the advisor, photo/video/document checks) is written to an
`api_calls` ledger with its model, tokens (uncached input, cache read, cache write, output), web
searches, time taken and cost at list prices (`backend/app/llm/costs.py`). The dashboard shows:

| Where | What |
|---|---|
| Usage page | Spend today (Bangladesh time) / 7 / 30 days / all time, in USD and Taka; average cost per AI reply and per 1,000 replies; tokens the AI reads per reply (instructions + catalogue + chat memory + found facts) and the share served from the prompt cache; a 14-day chart by feature; spend by feature and by model; the most expensive conversations; every recent request; server RAM |
| Estimated balance | Anthropic has no API for the prepaid credit balance. Type the balance from the Console billing page once; the page subtracts the spend recorded since and estimates how many replies are left |
| Anthropic's own figure | Optional: with `ANTHROPIC_ADMIN_KEY` (an Admin API key) the page reads the organization's cost report to check the estimate (it lags by a few hours) |
| Inbox | Cost of each conversation in the list and header; cost and tokens under every AI reply (hover for the breakdown) |
| Test chat | When you are logged in to the dashboard in the same browser: cost of each reply and of the whole session |

Measured on the demo shop with `claude-haiku-5-5`: about **$0.0005 per reply** (≈ ৳0.06), so
1,000 customer replies cost about $0.51. A reply reads about 6,000 tokens, more than half of them
from the prompt cache. The public chat endpoint does not expose these numbers to customers.

## Evaluation results

Current results use a 30-question custom test set (9 Bangla, 12 Banglish, 9 English) and the
placeholder product pictures, on the knowledge base built in the dashboard. Full method and
discussion: [docs/REPORT.md](docs/REPORT.md).

| Text retrieval (k=4) | Hit@1 | Hit@4 | MRR | Context recall* |
|---|---|---|---|---|
| PyTorch fp32 | 0.667 | 0.800 | 0.725 | 1.000 |
| ONNX int8 (server) | 0.667 | 0.767 | 0.717 | 1.000 |

\* Context recall: the final context sent to Claude (vector search + product and policy keyword
boost) contains a correct chunk. The policy keywords were written after looking at this test set,
so context recall is optimistic until it is re-measured on new questions.

| Image retrieval (placeholder pictures, 20 test images) | Top-1 | Top-3 |
|---|---|---|
| PyTorch fp32 / ONNX int8 | 1.00 / 1.00 | 1.00 / 1.00 |

The image score is high because the placeholder drawings are easy; it must be re-measured with
real product photos. Load test (100 simulated users, no failures, p95 280 ms excluding Claude):
[docs/LOAD_TEST.md](docs/LOAD_TEST.md).

## Project structure

```
backend/
  app/
    main.py              FastAPI app, startup (DB, seed, model warm-up)
    config.py            settings from environment / .env
    models.py db.py      database tables and connection
    kb/                  knowledge base builder: schema, variants, uploads + checks, advisor, build
    rag/                 knowledge chunks, embeddings (torch + ONNX), FAISS indexes, retriever
    llm/                 Claude agent loop, system prompt, tools (orders, handover)
    channels/meta.py     Messenger + WhatsApp webhooks and Send API
    services/chat.py     one entry point for every channel
    api/routes.py        web chat + dashboard API
  scripts/               build_index, export_onnx, make_placeholder_media
  eval/                  retrieval evaluation
  tests/                 pytest suite
frontend/                React dashboard + customer test chat
data/shop/               demo shop imported on first start (products.json, policies.md, faq.md, media/)
data/catalog/            uploaded files sorted per product / variant (created by the app)
data/eval/               text_queries.json, images/<SKU>/
loadtest/locustfile.py   load test
docs/                    requirements, report, load test, deployment, Meta setup
AI_USAGE.md              how AI was used to build this project
docker-compose.yml
```

## Documentation index

| Document | Content |
|---|---|
| [docs/REQUIREMENTS_ANALYSIS.md](docs/REQUIREMENTS_ANALYSIS.md) | Problem, stakeholders, functional and non-functional requirements, use cases, constraints, risks, traceability |
| [docs/REPORT.md](docs/REPORT.md) | Methodology, design decisions, evaluation method and results, limitations |
| [docs/LOAD_TEST.md](docs/LOAD_TEST.md) | Load test method, results, bottleneck found and fixed, capacity estimate |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Deploying on Alibaba Cloud (1 GB) with Docker Compose and HTTPS |
| [docs/META_SETUP.md](docs/META_SETUP.md) | Connecting a Facebook Page and WhatsApp to the system |
| [AI_USAGE.md](AI_USAGE.md) | How AI tools were used in building the project, and how AI is used inside the product |
