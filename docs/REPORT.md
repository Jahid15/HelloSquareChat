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

| Item | Content | Location |
|---|---|---|
| Products | 5 products: name (English + Bangla), price, regular price, stock, colours, warranty, specs, description, visual description, aliases (English, Banglish, Bangla) | `data/shop/products.json` |
| Policies | Delivery charge by zone, delivery time, payment (COD / bKash / Nagad advance rule), returns, warranty, order process, shop info, wholesale | `data/shop/policies.md` |
| FAQ | 20 typical questions in the shop's style | `data/shop/faq.md` |
| Product media | Reference photos and videos per SKU (currently 6 generated placeholder pictures each) | `data/shop/media/<SKU>/` |
| Video frames | Key frames extracted from product videos | `data/shop/frames/<SKU>/` |
| Text test set | 30 questions: 9 Bangla, 12 Banglish, 9 English, each with the expected knowledge chunk(s) | `data/eval/text_queries.json` |
| Image test set | 4 held-out pictures per product, different angles and backgrounds from the references | `data/eval/images/<SKU>/` |

**Chunking.** One chunk per product (all facts in one place, so the LLM never sees half a
product), one per policy section, one per FAQ entry, one for shop info: 33 chunks in total. The
knowledge base is small, so structure-aware chunking beats fixed-size windows.

**Video frames** (`scripts/extract_frames.py`). Customers often screenshot a product *video* from
the page, so frames from those videos go into the image index. OpenCV samples one frame per second,
discards blurry frames (Laplacian variance < 30) and near-duplicates (HSV histogram correlation
> 0.97), up to 12 frames per video. With `--ffmpeg`, FFmpeg's scene-change filter is used instead.

## 3. Method

### 3.1 Retrieval

| Part | Choice | Reason |
|---|---|---|
| Image embedding | OpenCLIP ViT-B-32, `laion2b_s34b_b79k` | Strong zero-shot visual similarity, small enough for CPU (88M parameters) |
| Text embedding | `paraphrase-multilingual-MiniLM-L12-v2` (384-dim) | Supports Bangla and 50+ languages; small (118M) and fast on CPU |
| Vector search | FAISS `IndexFlatIP` on L2-normalised vectors (= cosine) | Exact search is instant at this size; no tuning needed |
| Image scoring | Best similarity per product among its reference images and frames; confident if ≥ threshold | Many references per product cover angles; per-product max is robust |
| Keyword boost | Product chunk always added when a name or alias appears ("ঘড়ি", "charger fan", "airpods") | Fixes the multilingual model's weakness on short Banglish and Bangla queries |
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
  "[sent a photo, matched product GG-FN04]", and only the current picture is sent as an image.
- **Tools** (`llm/tools.py`, strict JSON schemas): `search_knowledge`, `quote_order`,
  `create_order`, `get_my_orders`, `cancel_order`, `save_customer_info`, `handover_to_human`.
  Tools validate everything (SKU, colour, stock, Bangladeshi phone format with +880 and Bangla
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
| PyTorch fp32 | 0.633 | 0.900 | 0.750 | 0.900 | 1.00 | 13.5 ms | 57 ms |
| ONNX int8 | 0.533 | 0.867 | 0.683 | 0.900 | 1.00 | 4.3 ms | 66 ms |

Context recall (what actually reaches the LLM) is unchanged at 0.90; int8 loses mostly on Hit@1
for Banglish, which the keyword boost compensates for. Text search is 3× faster.

## 5. Evaluation

### 5.1 Retrieval (done)

Run: `python -m eval.evaluate_retrieval` → `docs/results/retrieval_eval.json`.

**Metrics.** Hit@1 (the first result is correct), Hit@4 (a correct chunk is in the top 4), MRR
(mean reciprocal rank of the first correct chunk), and context recall (the final context sent to
Claude, after the keyword boost, contains a correct chunk).

**Results by language (PyTorch fp32)**

| Language | n | Hit@1 | Hit@4 | MRR | Context recall |
|---|---|---|---|---|---|
| English | 9 | 0.889 | 1.000 | 0.944 | 1.000 |
| Banglish | 12 | 0.583 | 0.917 | 0.708 | 0.917 |
| Bangla | 9 | 0.444 | 0.778 | 0.611 | 0.778 |
| **All** | 30 | 0.633 | 0.900 | 0.750 | 0.900 |

**Misses (fp32)**
- "delivery charge koto dhakar baire?" (Banglish) → payment chunks instead of the delivery chunk.
- "ক্যাশ অন ডেলিভারি আছে?" (Bangla, "is COD available?") → district FAQ instead of payment policy.
- "অর্ডার করব কিভাবে?" (Bangla, "how do I order?") → missed even though this exact phrase is in the
  FAQ title.

**Finding.** English is near-perfect; **Bangla script is the weakest** even for exact phrases,
which points to the small multilingual model's limited Bangla capacity rather than to the data.
Planned improvements, in order: (1) hybrid search, adding BM25 keyword scores to vector scores;
(2) a stronger multilingual embedding model (e.g. multilingual-E5 or BGE-M3) if it fits in memory;
(3) adding Bangla paraphrases of FAQ questions to the chunks. Each will be measured on the same
test set.

**Images.** On the placeholder pictures: Top-1 = Top-3 = 1.00, mean similarity of correct matches
0.93 (fp32) / 0.91 (int8); suggested threshold 0.90 / 0.86. Drawn placeholders are easy to tell
apart, so **these numbers do not represent real-world accuracy**. They will be re-measured with
real product photos and phone screenshots, including similar-looking products and non-shop
pictures (to test the "not our product" case).

### 5.2 Response quality (planned, needs the Claude API key)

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

### 5.3 System tests

23 automated tests (`pytest`): order arithmetic, free delivery, colour and SKU validation, phone
normalisation (+880, spaces, Bangla digits), stock reduction and restoration, customers can't
cancel others' orders, handover, web chat with image recognition, Messenger and WhatsApp webhook
processing, duplicate delivery, Business Suite take-over, signature verification, dashboard auth,
agent reply and mode switching. Load test: [LOAD_TEST.md](LOAD_TEST.md).

## 6. Cost estimate (Claude)

Opus 5.5 list price: $4 per million input tokens, $20 per million output tokens; cached input
$0.20 per million. A typical reply: ~3k cached tokens (system prompt + tools), ~2k uncached
(history + context + message), ~300–500 output tokens including thinking at low effort; an order
turn may use 2–3 tool rounds.

Rough estimate: **$0.02–0.05 per reply** (≈ ৳2.5–6). A shop with 300 AI replies a day would pay
about $6–15/day. This is an estimate; the dashboard records real token use for every reply, which
will replace it with measured numbers. Cost levers: a cheaper model via `CLAUDE_MODEL`
(e.g. `claude-haiku-5-5` costs a small fraction of Opus) after checking it on the response-quality
test set, keeping replies short, and the prompt cache.

## 7. Limitations

- Placeholder product pictures: image accuracy on real photos is not measured yet.
- Bangla-script retrieval is the weakest part (Section 5.1).
- Single shared admin password; no per-agent accounts or audit log.
- No voice-note understanding; no automatic bKash payment verification.
- Messenger in Meta development mode serves only users with a role on the app until App Review.
- One server and one worker: no high availability.
- The LLM can still word things badly or miss a handover; human review is part of the design.

## 8. Future work

Hybrid BM25 + vector retrieval; real product media and screenshot test set; response-quality
evaluation; Messenger App Review; WhatsApp production number; per-agent accounts and roles;
Bengali voice notes (speech-to-text); an order-status SMS / Messenger notification when staff ship
an order; a job queue for AI replies.
