# Gadget Ghor AI — Multimodal RAG Customer Support for Facebook Commerce

An AI sales and support assistant for a Bangladeshi Facebook shop. Customers message the shop on
**Facebook Messenger**, **WhatsApp** or the **website chat** in Bangla, English or Banglish, or send a
**screenshot of a product**. The system recognises the product from the picture, retrieves the
right prices and policies, answers like a shop salesperson, **takes orders**, and hands difficult
chats to a human. Shop staff manage everything from a responsive web dashboard.

> **Demo shop.** "Gadget Ghor BD" and its five products are invented for this academic project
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
python -m pytest -q                            # 23 tests: order maths, validation, webhooks, handover, API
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

## Add real product photos and videos

1. Put photos and videos in `data/shop/media/<SKU>/` (e.g. `data/shop/media/GG-FN04/fan_front.jpg`,
   `fan_demo.mp4`). Different angles, backgrounds and lighting help.
2. Extract frames from the videos: `python -m scripts.extract_frames` (OpenCV, drops blurry and
   duplicate frames; `--ffmpeg` for scene-change detection).
3. Put **different** pictures (e.g. phone screenshots of the shop's Facebook posts) in
   `data/eval/images/<SKU>/` as the test set.
4. Delete the `placeholder_*` pictures, rebuild the index, and re-run the evaluation. It prints the
   best similarity threshold; set `IMAGE_MATCH_THRESHOLD` to it.

Product text (names, prices, specs, aliases) lives in `data/shop/products.json`; policies and FAQ in
`data/shop/policies.md` and `data/shop/faq.md`. Rebuild the index after editing them.

## Evaluation results

Current results use a 30-question custom test set (9 Bangla, 12 Banglish, 9 English) and the
placeholder product pictures. Full method and discussion: [docs/REPORT.md](docs/REPORT.md).

| Text retrieval (k=4) | Hit@1 | Hit@4 | MRR | Context recall* |
|---|---|---|---|---|
| PyTorch fp32 | 0.633 | 0.900 | 0.750 | 0.900 |
| ONNX int8 (server) | 0.533 | 0.867 | 0.683 | 0.900 |

\* Context recall: the final context sent to Claude (vector search + keyword boost) contains a
correct chunk.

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
    rag/                 knowledge chunks, embeddings (torch + ONNX), FAISS indexes, retriever
    llm/                 Claude agent loop, system prompt, tools (orders, handover)
    channels/meta.py     Messenger + WhatsApp webhooks and Send API
    services/chat.py     one entry point for every channel
    api/routes.py        web chat + dashboard API
  scripts/               build_index, extract_frames, export_onnx, make_placeholder_media
  eval/                  retrieval evaluation
  tests/                 pytest suite
frontend/                React dashboard + customer test chat
data/shop/               products.json, policies.md, faq.md, media/<SKU>/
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
