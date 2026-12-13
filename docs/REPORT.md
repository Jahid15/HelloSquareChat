# Technical Report

AI-Powered Multimodal RAG-Based Customer Support and Management System for Facebook Commerce

## 1. Summary

The system answers Facebook Messenger, WhatsApp and website customers of a (fictional)
Bangladeshi gadget shop in Bangla, English and Banglish, recognises products from pictures,
takes orders through tool calls, and hands hard cases to staff through a dashboard. Retrieval
combines OpenCLIP image search, multilingual text search with FAISS, and a keyword boost for Bangla
and Banglish product names. Claude writes the reply from the retrieved context; all prices and
totals are computed in code. The backend fits a 1 GB server by running both embedding models as
int8 ONNX.

## 2. Data

All knowledge lives in the database and is edited in the dashboard (**Knowledge** page). The demo
shop in `data/shop/` is imported once, on first start.

| Item | Content | Where it is entered / stored |
|---|---|---|
| Policy sections | 12 sections with 90+ typed fields: shop profile, delivery zones table (zone, areas, charge, days, COD), payment methods and advance rule, order process, returns, refunds, cancellation, warranty, offers and coupons, wholesale, bot behaviour, FAQ | Knowledge → section forms (`kb_sections`) |
| Products | Name (English + Bangla), status, category, product type (original / non-brand / replica…), descriptions, aliases, specs, warranty, pre-order, custom fields | Knowledge → product (`kb_products`) |
| Variants | Every combination of the product's options (e.g. Color × Size), each with SKU, price, regular price, stock, active flag | Knowledge → product → Variants |
| Media | Photos, videos, voice notes and documents per variant or shared, with label, caption, checks, transcript | `kb_media` + `data/catalog/products/<CODE>-<name>/<variant>/…` |
| Owner's answers | Answers to the advisor's questions (e.g. pre-order rules) | stored per section / product; embedded with it |
| Text test set | 30 questions: 9 Bangla, 12 Banglish, 9 English, each with the expected chunk(s) | `data/eval/text_queries.json` |
| Image test set | 4 held-out pictures per product | `data/eval/images/<SKU>/` |

**Chunking.** One chunk per product (all fields, variants with price and stock, owner's answers),
one per policy section, one per FAQ entry, one per transcript or document: 36 chunks for the demo
shop. The multilingual text model reads only about 128 tokens, so each chunk is embedded as several
short passages (about 280 characters, each starting with the chunk title): 69 passages. A search
hit on any passage returns the whole chunk.

**Media pipeline** (`app/kb/media.py`, one background worker). Photos: resolution, blur (variance of
the Laplacian), brightness, near-duplicates and "looks more like another product" (CLIP cosine
similarity against all other products' photos), then Claude vision returns a label, caption,
colours and whether it matches the product and variant. Videos: ffprobe, 8 key frames (ffmpeg),
which go into the image index with the variant, and speech-to-text with Whisper large-v3 (local
Bengali script, GPU). Audio: speech-to-text. Documents: text from txt / md / csv / json / pdf. For
transcripts and documents Claude corrects obvious speech-to-text errors and lists statements that
contradict the catalogue. Files are renamed after their label and moved to their variant folder
with a JSON sidecar.

## 3. Method

### 3.1 Retrieval

| Part | Choice | Reason |
|---|---|---|
| Image embedding | OpenCLIP ViT-B-32, `laion2b_s34b_b79k` | Strong zero-shot visual similarity, small enough for CPU (88M parameters) |
| Text embedding | `paraphrase-multilingual-MiniLM-L12-v2` (384-dim) | Supports Bangla and 50+ languages; small (118M) and fast on CPU |
| Vector search | FAISS `IndexFlatIP` on L2-normalised vectors (= cosine) | Exact search is instant at this size; no tuning needed |
| Image scoring | Best similarity per product among its reference images and frames; confident if ≥ threshold | Many references per product cover angles; per-product max is robust |
| Keyword boost | Product chunk always added when a name or alias appears ("ঘড়ি", "charger fan", "airpods"); policy section added when a customer word for it appears ("ferot", "ক্যাশ অন", "dhakar baire") | Fixes the multilingual model's weakness on short Banglish and Bangla queries |
| Passages | Long chunks are split into short passages for embedding | The text model truncates at ~128 tokens |
| Image → context | The matched product's chunk is always added to the context | Claude gets full facts for the recognised product |

### 3.2 Generation (Claude)

- **Model:** `claude-opus-5-5` (configurable with `CLAUDE_MODEL`), adaptive thinking at **low
  effort** for fast, inexpensive chat replies. Server-side refusal fallback is enabled, so a
  declined request is retried on a fallback model instead of failing.
- **System prompt** (`llm/prompts.py`): shop identity, the compact catalogue, language and tone
  rules (mirror Bangla / English / Banglish; short chat-style replies), grounding rules (facts only
  from catalogue, context and tools), the order procedure, handover rules, and safety rules. It
  never changes between requests, so it is cached (prompt caching), which cuts cost and latency.
- **Context injection:** the retrieved chunks, image-match scores and the known customer profile
  go in a **mid-conversation system message** after the customer's turn, not in the customer's
  text. Customer text therefore can't pretend to be shop context, and the cached prefix stays the
  same.
- **History:** the last 12 messages as alternating turns; old pictures are summarised as
  "[sent a photo, matched product HS-FN04]", and only the current picture is sent as an image.
- **Tools** (`llm/tools.py`, strict JSON schemas): `search_knowledge`, `quote_order`,
  `create_order`, `get_my_orders`, `cancel_order`, `save_customer_info`, `handover_to_human`.
  Delivery zones, charges, free-delivery threshold and the advance rule come from the Delivery and
  Payment sections, so a policy change in the dashboard changes the bot's quotes at once.
  Tools validate everything (variant SKU, stock, Bangladeshi phone format with +880 and Bangla
  digits, address length) and return errors that Claude can fix by asking the customer again.
  Tools act only on the current customer's data.

### 3.3 Why the model never computes money

Language models can add up wrongly or "agree" to a discount when pushed. Prices, delivery charges,
free-delivery rules, totals, stock and order codes are all computed by Python in `quote_order` and
`create_order`. Claude only decides *when* to call them and turns the result into a friendly
message. Unit tests cover the arithmetic (`tests/test_tools.py`).

## 4. Running on 1 GB RAM

The production server (Alibaba Cloud ECS) has 1 GB RAM for PostgreSQL, nginx and the backend.

| Step | Backend memory (RSS, after a text + image query) |
|---|---|
| PyTorch fp32 models (open_clip + sentence-transformers) | ~1,263 MB |
| int8 ONNX models (onnxruntime), HF fast tokenizer | 669 MB |
| int8 ONNX models, **SentencePiece tokenizer** | **436 MB** |

1. **ONNX export + dynamic int8 quantisation** (`scripts/export_onnx.py`): only the CLIP image tower
   is needed at runtime; the text model is exported with mean pooling and normalisation inside the
   graph. File sizes: 89 MB (CLIP visual) and 118 MB (text). PyTorch is not installed in the
   production image at all.
2. **Tokenizer:** measuring memory by stage showed the Hugging Face fast tokenizer for the
   250k-word multilingual vocabulary alone used **264 MB**. The same tokenisation with the original
   SentencePiece model uses **40 MB**. XLM-R ids are SentencePiece ids + 1 with `<s>=0, <pad>=1,
   </s>=2, <unk>=3`; this was verified to give **identical token ids on all 63 test texts and
   knowledge chunks**.

Quality cost of quantisation (same test set):

| Backend | Text Hit@1 | Text Hit@4 | MRR | Context recall | Image Top-1 | Text query (median) | Image query (median) |
|---|---|---|---|---|---|---|---|
| PyTorch fp32 | 0.667 | 0.800 | 0.725 | 1.000 | 1.00 | 15 ms | 63 ms |
| ONNX int8 | 0.667 | 0.767 | 0.717 | 1.000 | 1.00 | 5 ms | 85 ms |

int8 loses one Hit@4 on the same test set; context recall (what reaches the LLM) is the same.
Text search is about 3× faster.

## 5. Knowledge base builder and advisor

**Why.** A RAG bot is only as good as what the shop owner writes. Owners forget the details that
cause real disputes in Bangladeshi f-commerce: who pays delivery when a parcel is refused, whether a
bKash advance is refunded, pre-orders for out-of-stock items, return conditions. The builder turns
this into a checklist and asks about it.

**Three layers of checking.**
1. *Deterministic checklist* (`kb/schema.py`): required and recommended fields, rules such as
   "bKash accepted but no bKash number", "percentage advance without a percentage", at least 3
   photos per variant. Gives the completeness score.
2. *Built-in question bank* (`kb/questions.py`): about 50 questions an experienced seller would
   ask, chosen by the data (e.g. the pre-order question appears until it is answered; a COD limit
   question appears only when COD is accepted). Instant, no AI call. Answers become knowledge.
3. *AI advisor* (`kb/advisor.py`): Claude Opus 5.5 (medium effort) prompted as a Bangladeshi
   online seller with ten years of experience. It gets the section or product, the rest of the
   shop (for contradictions), the checklist, the questions already shown, the owner's answers
   and dismissed findings, and must return findings through a strict `submit_review` tool. It may
   use web search (at most 3 searches) and must cite a page before naming another company or a
   number; otherwise it describes common practice without names.

**Observed result (live run, Refunds section of the demo shop, $0.12):** 12 findings, all
specific to this shop, e.g. "Set advance refund to match free cancellation" (the Cancellation
section says free, but the refund rule for the advance was empty), "Free-delivery orders returned
for change of mind" (the 3000 Tk free-delivery rule breaks when part of an order is returned), and
"Advance paid, then parcel refused at the door". It chose not to search the web and named no
company.

**Live media test.** A test video saying "the price is only 750 taka" was uploaded for the
990 Tk fan: frames were extracted, Whisper transcribed the audio, and Claude flagged
*Says "Price 750 Taka" but the catalogue says "Price 990 Taka"*. A test photo of the pink fan was
labelled "front", matched to the Pink variant and moved to `…/pink/images/front-031.jpg`.

## 6. Evaluation

### 6.1 Retrieval (done)

Run: `python -m eval.evaluate_retrieval` → `docs/results/retrieval_eval.json`.

**Metrics.** Hit@1 (the first result is correct), Hit@4 (a correct chunk is in the top 4), MRR
(mean reciprocal rank of the first correct chunk), and context recall (the final context sent to
Claude, after the keyword boost, contains a correct chunk).

**Results by language (PyTorch fp32, knowledge base built in the dashboard)**

| Language | n | Hit@1 | Hit@4 | MRR | Context recall |
|---|---|---|---|---|---|
| English | 9 | 1.000 | 1.000 | 1.000 | 1.000 |
| Banglish | 12 | 0.667 | 0.750 | 0.708 | 1.000 |
| Bangla | 9 | 0.333 | 0.667 | 0.472 | 1.000 |
| **All** | 30 | 0.667 | 0.800 | 0.725 | 1.000 |

**What changed when the knowledge moved from Markdown files to the form-based knowledge base.**
With the old hand-written Markdown (policies as natural sentences) the same test set gave Hit@1
0.633, Hit@4 0.900, context recall 0.900. The first build from the structured forms dropped to
Hit@4 0.767: product and section chunks had become longer than the text model's 128-token window,
and short generic sections ("Offers", "Support") matched many questions. Three changes were
measured one by one:

| Change | Hit@1 | Hit@4 | Context recall |
|---|---|---|---|
| First build from the forms | 0.600 | 0.767 | 0.833 |
| + split chunks into ~280-character passages, product name, aliases and price first | 0.700 | 0.767 | 0.833 |
| + remove the generic section description from section text | 0.667 | 0.800 | 0.833 |
| + policy keyword boost (customer words → section) | 0.667 | 0.800 | **1.000** |

The keyword lists were written after looking at the misses in this test set, so the 1.000 is
optimistic; it must be checked on new questions (planned: 30 more questions collected from real
Messenger chats, kept apart from tuning).

**Remaining misses (vector search only).** "ঘড়ি দিয়ে কি কথা বলা যায়?" (can I talk with the watch),
"delivery charge koto dhakar baire?", "ক্যাশ অন ডেলিভারি আছে?", "product kharap hole ki ferot dite
parbo?", "অর্ডার করব কিভাবে?", "product haate niye dekhe taka dite parbo?". All six are rescued by
the keyword boost, but they show that **Bangla script and form-style text are the weakest
combination** for this small model. Planned: hybrid BM25 + vector search; a stronger multilingual
model (multilingual-E5 or BGE-M3) if it fits in memory; letting the advisor write Bangla and
Banglish paraphrases of each policy into the chunk.

**Images.** On the placeholder pictures: Top-1 = Top-3 = 1.00, mean similarity of correct matches
0.93 (fp32) / 0.91 (int8); suggested threshold 0.90 / 0.86. Drawn placeholders are easy to tell
apart, so **these numbers do not represent real-world accuracy**. They will be re-measured with
real product photos and phone screenshots, including similar-looking products and non-shop
pictures (to test the "not our product" case).

### 6.2 Response quality (planned, needs the Claude API key)

A test set of 40 conversations (single questions, screenshots, full order flows, handover
triggers, prompt-injection attempts, out-of-catalogue products), each with a reference answer or
expected action. Each reply is scored on:

| Criterion | Scale |
|---|---|
| Factual correctness (price, policy, product) | 0 / 1 per fact |
| Grounding: no invented information | 0 / 1 |
| Language match (Bangla / English / Banglish as written by the customer) | 0 / 1 |
| Task success (order created with correct fields / correct handover / correct refusal) | 0 / 1 |
| Tone and length suitable for Messenger | 1–5 |

Scoring: automatic checks for tool calls and order fields, a Claude judge with a rubric for
correctness and grounding, and manual review of a sample to check the judge. Results go in
`docs/results/response_eval.json`.

### 6.3 System tests

28 automated tests (`pytest`): order arithmetic, free delivery, variant SKU and stock validation, knowledge-base builder (schema, section checklist, variant generation, upload type / duplicate checks, files sorted into variant folders with sidecars, answering the pre-order question, applying an advisor suggestion, vector database build), phone
normalisation (+880, spaces, Bangla digits), stock reduction and restoration, customers can't
cancel others' orders, handover, web chat with image recognition, Messenger and WhatsApp webhook
processing, duplicate delivery, Business Suite take-over, signature verification, dashboard auth,
agent reply and mode switching. Load test: [LOAD_TEST.md](LOAD_TEST.md).

## 7. Cost estimate (Claude)

Opus 5.5 list price: $4 per million input tokens, $20 per million output tokens; cached input
$0.20 per million. A typical reply: ~3k cached tokens (system prompt + tools), ~2k uncached
(history + context + message), ~300–500 output tokens including thinking at low effort; an order
turn may use 2–3 tool rounds.

Rough estimate: **$0.02–0.05 per reply** (≈ ৳2.5–6). A shop with 300 AI replies a day would pay
about $6–15/day. This is an estimate; the dashboard records real token use for every reply, which
will replace it with measured numbers. Cost levers: a cheaper model via `CLAUDE_MODEL`
(e.g. `claude-haiku-5-5` costs a small fraction of Opus) after checking it on the response-quality
test set, keeping replies short, and the prompt cache.

## 8. Limitations

- Placeholder product pictures: image accuracy on real photos is not measured yet.
- Bangla-script retrieval is the weakest part (Section 6.1).
- Single shared admin password; no per-agent accounts or audit log.
- Customer voice notes are not understood yet (uploaded product videos and voice notes are);
  no automatic bKash payment verification.
- Speech-to-text runs only on the local PC (GPU Whisper); on the 1 GB server transcripts are typed.
- The advisor's advice is a suggestion: the owner decides; it can be wrong about market practice.
- Messenger in Meta development mode serves only users with a role on the app until App Review.
- One server and one worker: no high availability.
- The LLM can still word things badly or miss a handover; human review is part of the design.

## 9. Future work

Hybrid BM25 + vector retrieval; a held-out question set for the keyword boost; real product media and screenshot test set; response-quality
evaluation; Messenger App Review; WhatsApp production number; per-agent accounts and roles;
Bengali voice notes (speech-to-text); an order-status SMS / Messenger notification when staff ship
an order; a job queue for AI replies.
