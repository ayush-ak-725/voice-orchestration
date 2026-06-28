# Voice Orchestration — Stateless, Regex-Routed Voice Assistant

A low-latency voice AI receptionist ("Sara") where **every turn is grounded by
exactly one system prompt**, chosen from a regex → prompt map. **No conversation
history** is ever sent to the LLM — so every response is controllable and
deterministic. Built for a Hospital Reception use case (~66 intents).

- 🎙️ **Talk to Sara** in the browser (React + LiveKit) with a live transcript
- 🧠 **Stateless, regex-routed** system prompts (no history, by construction)
- 🔌 **Provider-agnostic LLM** — Ollama (local or cloud), Groq, OpenAI, vLLM — swap via env
- 📊 **Observability** — full-flow logging + aggregated latency/success metrics
- ☁️ **Deployable** — Docker, Render (API + web), LiveKit Cloud (agent worker)

---

## Why 3-tier (STT → LLM → TTS), not pure speech-to-speech

The core requirement — *"map the user's words to a system prompt and use only
that prompt, no history"* — is a **text routing** problem:

* You need the user's words **as text** to run the regex → STT gives you that.
* You must send **only** `[system]` / `[system, user]` → you fully control the
  `messages` array in a 3-tier pipeline. A speech-to-speech model carries audio
  + dialogue state internally and fights both "no history" and per-turn prompt
  swapping.

So we use **LiveKit Agents** in 3-tier mode. LiveKit is *not* an STS model — it's
a WebRTC transport + orchestration framework. It handles audio, endpointing,
turn-taking and barge-in; we inject a **custom LLM node** (`RoutedLLM`) that
enforces the regex-routing + statelessness rule.

| Stage | Tool / Model | Latency |
|-------|--------------|---------|
| Transport / orchestration | LiveKit Agents | — |
| STT | Deepgram Nova-3 (streaming) | ~100–200 ms |
| Router | in-process compiled regex | <1 ms |
| LLM | Ollama / Groq / OpenAI (OpenAI-compatible) | TTFT ~200–400 ms |
| TTS | Cartesia Sonic (streaming) | ~150–250 ms |

End-to-end perceived latency ≈ **600–900 ms** with streaming throughout.

## Architecture

```
 Browser (web/) ──POST /token──► FastAPI (token API)
     │                                  │ mints JWT for the LiveKit project
     │ WebRTC audio                     │
     ▼                                  ▼
 LiveKit  ──► STT ──text──► TurnProcessor ──► IntentRouter (regex map, priority)
                                  │                 │ picks Intent
                                  │         PromptComposer (persona + task)
                                  │                 │
                      StatelessLLM  messages = [system, utterance]   ← NO history
                                  │ token stream (sanitized)
                                 TTS ──audio──► LiveKit ──► Browser (+ live transcript)
```

The token API and the agent worker never talk directly — they rendezvous inside
the **shared LiveKit project**. When the browser joins a room, LiveKit
auto-dispatches the job to the registered agent.

## Project layout

```
app/
  models.py          # immutable domain types (frozen dataclasses)
  config_loader.py   # YAML -> validated config (fail fast)
  matchers.py        # Matcher strategy (RegexMatcher) + regex compilation
  router.py          # IntentRouter: utterance -> system prompt (pure, stateless)
  llm.py             # LLMClient abstraction + OpenAI-compatible streaming client
  sanitize.py        # strip leaked chat-template tokens / quotes (streaming-safe)
  pipeline.py        # TurnProcessor: route -> stream reply (+ timing/metrics)
  metrics.py         # in-process aggregator (counts, rates, latency percentiles)
  logging_config.py  # central "sara.*" logging, one LOG_LEVEL knob
  factory.py         # composition root (env-driven wiring, loads .env)
  server.py          # FastAPI: /health, /route, /chat, /token, /metrics
  livekit_agent.py   # LiveKit voice worker (RoutedLLM adapter + greeting + metrics)
config/
  regex_prompts.yaml # ~66 hospital-reception intents (edit this, not code)
web/                 # React voice client ("Talk to Sara")
  src/App.tsx        # LiveKitRoom + transcript + session persistence
  Dockerfile         # nginx static serve (build arg: VITE_TOKEN_ENDPOINT)
tests/               # router, pipeline, sanitize, config, server, metrics
Dockerfile           # LiveKit AGENT worker image (lk auto-detects this name)
Dockerfile.api       # FastAPI token/chat API image
docker-compose.yml   # api + voice-agent + web, local one-command run
render.yaml          # Render blueprint (API web service + static web)
.env.example         # local env template
.env.cloud.example   # secrets to upload to LiveKit Cloud Agents
```

## Design principles

* **SRP** — each module has one job (load / match / route / call LLM / serve / measure).
* **OCP** — change behaviour by editing `regex_prompts.yaml`; add a new matching
  algorithm by adding a `Matcher`. No core edits.
* **LSP / ISP** — `Matcher` and `LLMClient` are tiny, substitutable protocols (tests use fakes).
* **DIP** — `IntentRouter` / `TurnProcessor` depend on abstractions; concretes are chosen only in `factory.py`.
* **Patterns** — Strategy (matchers), Factory / composition-root, Adapter (`RoutedLLM` bridges core ↔ LiveKit), DTOs.

---

# Local setup

> **Use a virtualenv and run everything from it.** A common pitfall is running
> `uvicorn`/the worker from a different Python (e.g. anaconda) that lacks the
> deps. Use `python -m uvicorn ...` to be sure you're on the venv.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # fill in keys (see "Configuration")
```

### 1. Text only (no audio — fastest to try)

```bash
python -m uvicorn app.server:app --reload

# inspect routing (no LLM call, no creds needed):
curl -s localhost:8000/route -H 'content-type: application/json' \
  -d '{"utterance":"I want to book an appointment"}'

# stream a real reply (uses your LLM):
curl -N localhost:8000/chat -H 'content-type: application/json' \
  -d '{"utterance":"booking"}'

# aggregated metrics for this process:
curl -s localhost:8000/metrics
```

With `LLM_BASE_URL=http://localhost:11434/v1` you can run fully offline on Ollama.

### 2. Full voice — talk to Sara in the browser (3 processes)

Fill in `LIVEKIT_*`, `DEEPGRAM_API_KEY`, `CARTESIA_API_KEY` in `.env`, then:

```bash
# Terminal 1 — agent worker (Sara's brain). Wait for "registered worker".
python -m app.livekit_agent dev

# Terminal 2 — token API
python -m uvicorn app.server:app --reload

# Terminal 3 — web client
cd web && npm install && npm run dev      # http://localhost:5173
```

Open http://localhost:5173, click **Talk to Sara**, allow the mic. Sara greets
first, and the conversation transcript appears live. Refresh-safe: the session
persists, so a reload keeps you on the conversation page with a **Reconnect**.

### 3. Docker (all three locally)

```bash
docker compose up --build      # api :8000 + voice-agent + web :8080
```
Open http://localhost:8080. The compose file maps `host.docker.internal` so the
containers can reach an **Ollama running on your host** (`LLM_BASE_URL=http://host.docker.internal:11434/v1`).

---

# Configuration (env vars)

| Variable | Purpose | Example |
|----------|---------|---------|
| `LLM_BASE_URL` | OpenAI-compatible base URL (**must end in `/v1`**) | `https://ollama.com/v1` |
| `LLM_API_KEY` | LLM key (any non-empty for local Ollama) | `ollama` / `gsk_...` |
| `LLM_MODEL` | Model id | `gpt-oss:120b` |
| `LLM_TEMPERATURE` / `LLM_MAX_TOKENS` | Generation params | `0.3` / `256` |
| `INCLUDE_USER_UTTERANCE` | Send the user turn (`true`) or system-prompt only (`false`) | `true` |
| `PROMPTS_CONFIG` | Path to the regex→prompt YAML | `config/regex_prompts.yaml` |
| `LOG_LEVEL` | `INFO` (decisions+timings) or `DEBUG` (prompts+per-token) | `INFO` |
| `LIVEKIT_URL/API_KEY/API_SECRET` | LiveKit project creds (token API + local worker) | `wss://...livekit.cloud` |
| `DEEPGRAM_API_KEY` / `CARTESIA_API_KEY` | STT / TTS keys | — |
| `STT_MODEL` / `TTS_MODEL` | STT / TTS models | `nova-3` / `sonic-2` |
| `CORS_ORIGINS` | Origins allowed to call the API (comma-sep, or `*`) | `https://your-web.onrender.com` |
| `VITE_TOKEN_ENDPOINT` | **Build-time** web → API token URL | `https://your-api.onrender.com/token` |

### Swapping the LLM provider (no code change)

| Provider | `LLM_BASE_URL` | `LLM_MODEL` | `LLM_API_KEY` |
|----------|----------------|-------------|----------------|
| Ollama (local) | `http://localhost:11434/v1` | `llama3.2:1b` | `ollama` (any) |
| **Ollama Cloud** | `https://ollama.com/v1` | `gpt-oss:120b` | your Ollama key |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.1-8b-instant` | Groq key |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | OpenAI key |
| Local vLLM | `http://vllm:8000/v1` | your served model | any |

> ⚠️ The base URL **must include `/v1`**. The client calls `{base}/chat/completions`;
> without `/v1`, Ollama Cloud returns its website 404 HTML.

---

# Observability

### Logging (`LOG_LEVEL`)
All app logs live under the `sara.*` namespace.

- **INFO** — routing decisions, per-stage timing, greeting, token minting:
  ```
  sara.router   | ROUTE matched ┐ id=dept_cardiology priority=605 patterns=[...] prompt=...
  sara.pipeline | REPLY[dept_cardiology] done: ttft=0.131s total=0.347s chars=173
  sara.livekit_agent | ⏱ STT / ⏱ EOU / ⏱ LLM / ⏱ TTS / ⏱ TURN total response latency
  ```
- **DEBUG** — adds the matched regex, full LLM request, per-token TTFT, full reply text.

### Metrics
Aggregated counts + success/failure rate + latency (avg/min/max/p50/p95):

- **API / text turns:** `GET /metrics` → JSON.
  ```bash
  curl -s https://your-api.onrender.com/metrics
  ```
- **Voice turns (worker):** logged after each turn — watch `lk agent logs`:
  ```
  📊 AGG turns=8 ok=7 fail=1 success_rate=0.875 | avg total=1.10s llm_ttft=0.31s tts_ttfb=0.19s eou=0.50s (n=7)
  ```

Metrics are **per-process** (in-memory). The worker (LiveKit Cloud) and API
(Render) are separate processes, so each has its own collector — read voice
metrics from the worker's `AGG` logs, text metrics from the API's `/metrics`.

---

# Cloud deployment

Recommended split (removes the always-on worker cost from Render):

| Component | Where | Why |
|-----------|-------|-----|
| **Agent worker** | **LiveKit Cloud Agents** | Managed, autoscaled, LiveKit creds auto-injected |
| **Token / chat API** | **Render Web Service** | Public HTTP, binds `$PORT` |
| **Web client** | **Render Static Site** | Build once, serve `dist/` |

All three share the **same LiveKit project** — that's what ties them together.

## A. Deploy the agent worker to LiveKit Cloud

The repo's root `Dockerfile` **is** the worker image (LiveKit's CLI auto-detects
a file named `Dockerfile`); the API uses `Dockerfile.api`.

```bash
# 1. Install + authenticate the CLI
brew install livekit-cli
lk cloud auth                       # browser login → pick your project

# 2. Cloud secrets (Groq or Ollama Cloud + Deepgram + Cartesia).
#    Do NOT include LIVEKIT_* — LiveKit injects those automatically.
cp .env.cloud.example .env.cloud    # then edit it

# 3. Create + deploy (no --dockerfile flag; it uses ./Dockerfile)
lk agent create
lk agent deploy

# 4. Verify
lk agent logs                       # look for: "registered worker"
```

Notes:
- `requirements.txt` pins `livekit-agents>=1.2.0` (LiveKit Cloud's minimum).
- After deploy, **stop any local/Docker worker** for the same project — otherwise
  two agents race for the same call.
- `agent_name: ""` in the logs means **automatic dispatch** — the agent auto-joins
  every room created in the project (which is what the token API creates).

## B. Deploy the API + web to Render

Use the [`render.yaml`](render.yaml) blueprint (New → Blueprint), or create two services manually:

**Token API** (Web Service):
- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.server:app --host 0.0.0.0 --port $PORT`
- Env: the `LLM_*`, `DEEPGRAM_API_KEY`, `CARTESIA_API_KEY`, **`LIVEKIT_*` for the same project**, and `CORS_ORIGINS=https://<your-web>.onrender.com`

**Web client** (Static Site):
- Build: `cd web && npm install && npm run build`, publish `web/dist`
- Env: `VITE_TOKEN_ENDPOINT=https://<your-api>.onrender.com/token`
  > ⚠️ Vite inlines this at **build time** — set it, then **rebuild with cache cleared**.

## C. Wiring checklist
- [ ] Worker deployed on LiveKit Cloud → `registered worker` in `lk agent logs`
- [ ] Render API `LIVEKIT_*` = the **same project** as the worker
- [ ] Render API `CORS_ORIGINS` = the web origin (exact, `https://`, no trailing slash)
- [ ] Web `VITE_TOKEN_ENDPOINT` = the API URL + `/token` (rebuilt after setting)
- [ ] Only **one** worker running for the project

Test: open the web URL → "Talk to Sara". `lk agent logs` should show
`JOB received` → `Speaking greeting`.

---

# Tests

```bash
pip install -r requirements-dev.txt
pytest        # 63 tests
```

Covers: intent matching across phrasings, **priority disambiguation** (emergency
> booking; department > generic booking; results-query > test-booking),
American/British spellings, fallback, determinism, persona+task composition,
config validation, the HTTP layer, output sanitization, **end-to-end
statelessness** (turn N never sees turn N-1), greeting, and the metrics aggregator.

---

# Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `No module named 'livekit'` | running from the wrong Python | activate `.venv`; use `python -m uvicorn ...` |
| LLM 401 / hits Groq unexpectedly | `.env` not loaded | `python-dotenv` auto-loads it from the project root; restart the process |
| Ollama returns **404 HTML** | base URL missing `/v1` | `LLM_BASE_URL=https://ollama.com/v1` |
| Web "Failed to fetch", token is 200 | **CORS** — no `Access-Control-Allow-Origin` | set API `CORS_ORIGINS` to the web origin |
| Web calls `localhost` in prod | `VITE_TOKEN_ENDPOINT` baked at build | set it, **rebuild with cache cleared** |
| Browser blocks the mic | non-localhost `http://` | mic needs **HTTPS** (or localhost) |
| Stuck on "Connecting…" | no worker joined | ensure exactly one worker is running for the project |

For Anthropic Claude (e.g. `claude-haiku-4-5`), add a small `AnthropicClient`
implementing the `LLMClient` protocol — the rest is unchanged.
```
