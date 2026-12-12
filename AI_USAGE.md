# AI Usage Statement

This project uses AI in two different ways: **AI as a development tool** (to help build the
project) and **AI as part of the product** (the models that answer customers). Both are described
here.

## 1. AI used to build the project

### Tool

| Tool | Model | Used for |
|---|---|---|
| Claude Code (Anthropic's coding agent, VS Code extension) | Claude Opus 5.5 | Writing code, configuration and documentation; running and testing the code on my PC |

### What I decided (human decisions)

The project idea, scope and technology choices come from my project proposal. During development
I made these decisions when the AI asked:

- Use an **invented demo shop** instead of a real business's data.
- Use the **Claude API** as the LLM (instead of the Gemini free tier written in the proposal).
- Connect **Messenger first** (I have a Facebook Page and a Meta developer app), then WhatsApp.
- Run **everything locally first, then on my Alibaba Cloud server**, instead of Render.

I reviewed the results, ran the app, and checked the behaviour. *(Add here anything you changed
or decided yourself after this first version.)*

### What the AI did

The AI agent generated most of the first version, working step by step in my project folder
and running commands on my PC:

- Backend: FastAPI application, database models, the multimodal retrieval pipeline (OpenCLIP,
  Sentence Transformers, FAISS), the Claude agent with order and handover tools, Messenger and
  WhatsApp webhooks, the dashboard API.
- Frontend: the React dashboard and the customer test chat, with the responsive layout.
- Demo data: the fictional shop, products, policies, FAQ, placeholder product pictures, and the
  30-question evaluation set.
- Scripts: video frame extraction, index building, ONNX export.
- Tests, evaluation script, load-test script, Docker and deployment files, CI workflows.
- Documentation: README, requirements analysis, report, load-test report, deployment and Meta
  guides, and the first draft of this statement.

### How the AI's work was checked

The AI did not only write code; it ran it and measured it. Problems found this way:

| Check | Result |
|---|---|
| 28 automated tests (pytest) | All pass |
| Retrieval evaluation on the custom test set | Exposed weak Bangla-script retrieval (Hit@4 0.78) → documented, keyword boost added, improvements planned |
| Memory measurement for the 1 GB server | PyTorch version used 1.26 GB → switched to int8 ONNX (669 MB) → found the tokenizer alone used 264 MB → replaced with SentencePiece (436 MB total), with token ids verified identical |
| Screenshots of every page at desktop and phone size | Found a blank customer-chat page (a React effect returned a Promise in new browsers) and a stray "0" in chat bubbles → both fixed |
| Load test with 20 / 50 / 100 users | Found an N+1 query in the inbox list → fixed, 13× faster |
| End-to-end webhook simulation | Verified Messenger replies, duplicate filtering, and Business Suite take-over |

### Limits of the AI's work and my responsibility

- AI-generated code can contain mistakes that tests don't catch. I am responsible for the
  submitted project and should be able to explain every part of it.
- The CI and Docker workflows, Meta connection, and server deployment were written before they
  could be run (no Docker on the PC yet, no API keys yet); they need to be verified when deployed.
- Shop data, prices and contacts are invented; nothing describes a real business.

## 2. AI inside the product

| Component | Model | What it does | Where it runs |
|---|---|---|---|
| Answer generation | Claude Opus 5.5 (Anthropic API) | Writes replies in Bangla / English / Banglish, decides when to quote, order or hand over | Anthropic's API |
| Product recognition | OpenCLIP ViT-B-32 (LAION-2B) | Turns customer pictures and product photos into vectors for similarity search | Our server (int8 ONNX) |
| Text retrieval | paraphrase-multilingual-MiniLM-L12-v2 | Finds the right product, policy and FAQ chunks for a question | Our server (int8 ONNX) |
| Knowledge-base advisor | Claude Opus 5.5 (optional web search) | Reviews what the owner typed as an experienced Bangladeshi online seller: gaps, loopholes, contradictions, questions, suggested wording | Anthropic's API; only when the owner presses *Ask the advisor* |
| Upload checks | Claude (chat model, Haiku 5.5 in this setup) | Labels product photos, checks colour vs variant, cleans transcripts, flags claims that contradict the catalogue | Anthropic's API, in a background worker |
| Speech-to-text | Whisper large-v3 (faster-whisper, int8) | Transcribes Bangla speech in uploaded product videos and voice notes | Local PC GPU only |

### Safeguards

- **Grounding:** the model answers from the shop catalogue and retrieved context only, and says
  so when it doesn't know.
- **No money from the model:** prices, delivery charges, totals and stock are computed in code
  (`backend/app/llm/tools.py`); the model cannot invent a discount.
- **Human in control:** automatic handover for complaints, returns, wholesale and uncertainty;
  staff can take over any chat at any time; every AI reply shows its sources and tool calls in the
  dashboard.
- **Prompt-injection resistance:** customer text is kept separate from shop context; tools only
  act on the current customer's own data.
- **Failure handling:** if the AI is unavailable or declines, the customer gets a polite message
  and the chat is flagged for a human.
- **Advisor is advisory:** its findings are suggestions the owner can apply, edit or dismiss;
  nothing it says reaches customers until the owner saves it into the knowledge base. It must cite
  a web page before naming another company's policy or a statistic.
- **Transparency to customers:** the shop should state on its Page that replies may come from an
  AI assistant. *(Recommended before going live.)*

### Data sent to the AI provider

For each reply, the customer's message, recent conversation history, picture (if any), the
retrieved shop information and the known profile fields (name, phone, address) are sent to the
Anthropic API. No other customers' data is sent. For the knowledge-base advisor and upload
checks, the shop's own policies, product data, product photos / frames and transcripts are sent. API keys are kept in environment variables and
never committed to git.
