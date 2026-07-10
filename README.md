# Gnani Assist — Gnani.ai Knowledge Chatbot

A three-phase, system-grade Python application:

| Phase | What it does | Module |
|-------|--------------|--------|
| 1 | Depth-0 capture of `gnani.ai` (home + about-us) into an LLM-ready knowledge base | `gnani_bot/scraper.py` |
| 2 | Chatbot that answers Gnani questions via OpenAI / Azure OpenAI, with the knowledge base in a cache-friendly system prompt | `gnani_bot/chatbot.py` |
| 3 | Greeting-aware persona with hard guardrails (on-topic only, no persona hijack, no prompt disclosure) | `gnani_bot/prompts.py` |

Written for modern PEP 8 style and runs on Python 3.13+ (3.14-ready; no
version-specific syntax below 3.13 is used).

## Project layout

```
gnani_bot/            # the application package
├── config.py         #   immutable Settings from .env (OpenAI or Azure)
├── scraper.py        #   Phase 1: fetch → extract → atomic persist
├── prompts.py        #   Phase 3: persona + guardrails + knowledge base
├── chatbot.py        #   Phase 2: chat client with prompt caching
└── __main__.py       #   CLI entry point (scrape / chat)
app.py                # Streamlit web chat UI
data/                 # generated knowledge base + provenance manifest
```

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then fill in your OpenAI or Azure OpenAI key
```

## Usage

```bash
# Phase 1 — run ONCE; captures the site into data/ (already committed here,
# so you only re-run this if the website changes)
.venv/bin/python -m gnani_bot scrape

# Phases 2+3 — terminal chat
.venv/bin/python -m gnani_bot chat

# Or the web UI
.venv/bin/streamlit run app.py
```

CLI chat commands: `/reset` clears history, `/exit` quits (Ctrl-C/Ctrl-D also
exit cleanly). Each reply prints latency plus prompt/cached/completion token
counts so you can watch the cache working; the Streamlit UI shows the same
stats under every answer.

To share the web UI publicly for testing:

```bash
ngrok http 8501     # after starting the Streamlit app
```

## Security

- Real keys live only in `.env`, which is **gitignored** — never commit it.
  `.env.example` is the committed template.
- Anyone with your ngrok URL can chat against your API quota; share it only
  with testers and stop the tunnel when done.

## Generated data

- `data/gnani_knowledge.md` — curated markdown knowledge base (the ground
  truth fed to the model).
- `data/scrape_manifest.json` — provenance: URLs, titles, SHA-256 of the raw
  HTML, capture timestamps.
- `data/raw/*.html` — pristine HTML snapshots for auditability (gitignored).

## How the prompt caching works

OpenAI automatically caches the longest static **prefix** of any prompt that
is ≥ 1024 tokens. The system prompt here (persona + guardrails + full
knowledge base, ~4.5k tokens) is built once per process and sent byte-identical
on every request, so from the second message onward most of the prompt is
served from cache — lower latency and ~50% off cached input tokens. History
trimming removes the *oldest* turns only, which never disturbs the cached
prefix. The `cached` figure in the chat footer confirms hits.

## Reliability notes

- **Scraper**: bounded retries with exponential backoff + jitter on
  transient failures (timeouts, 429, 5xx); hard failure on client errors;
  content-sanity checks; all writes are atomic (temp file + rename), and the
  knowledge base is only replaced after *all* pages fetch successfully.
- **Chatbot**: the OpenAI client is configured with request timeouts and
  SDK-level retries; API errors surface as a friendly message without
  killing the session; a turn is committed to history only after a valid
  reply arrives.
- **Config**: everything comes from `.env`/environment via one immutable
  `Settings` object; missing/invalid config fails fast with a clear remedy.

## Configuration (optional overrides in `.env`)

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPENAI_API_KEY` | — | OpenAI key (required unless using Azure) |
| `AZURE_OPENAI_ENDPOINT` | — | Set to use Azure OpenAI instead of OpenAI |
| `AZURE_OPENAI_API_KEY` | — | Azure key (required when endpoint is set) |
| `AZURE_OPENAI_API_VERSION` | `2025-01-01-preview` | Azure API version |
| `OPENAI_MODEL` | `gpt-4o-mini` | Chat model (for Azure: the deployment name) |
| `OPENAI_TIMEOUT_SECONDS` | `30` | Per-request timeout |
| `MAX_HISTORY_TURNS` | `8` | User/assistant pairs kept in context |

Both providers cache identically: Azure OpenAI applies the same automatic
prefix caching on supported models (including `gpt-4.1-mini`).
