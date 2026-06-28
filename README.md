# Voice Orchestration — Stateless, Regex-Routed System Prompts

A low-latency voice assistant where **every turn is grounded by exactly one
system prompt**, chosen from a regex → prompt map. **No conversation history**
is ever sent to the LLM. Built for a Hospital Reception use case (~60 intents).

## Why 3-tier (STT → LLM → TTS), not pure STS

The core requirement — *"map the user's words to a system prompt and use only
that prompt, no history"* — is a **text routing** problem:

* You need the user's words **as text** to run the regex → STT gives you that.
* You must send **only** `[system]` / `[system, user]` → you fully control the
  `messages` array in a 3-tier pipeline. A speech-to-speech model carries audio
  + dialogue state internally and fights both "no history" and per-turn prompt
  swapping.

So we use **LiveKit Agents in `VoicePipelineAgent` (3-tier) mode**. LiveKit is
*not* an STS model — it's a WebRTC transport + orchestration framework. It
handles audio, endpointing, turn-taking and barge-in; we inject a **custom LLM
node** (`RoutedLLM`) that enforces the regex-routing + statelessness rule.

| Stage | Tool / Model | Latency |
|-------|--------------|---------|
| Transport/orchestration | LiveKit Agents | — |
| STT | Deepgram Nova-3 (streaming) | ~100–200 ms |
| Router | in-process compiled regex | <1 ms |
| LLM | Groq Llama-3.1-8B (OpenAI-compatible) | TTFT ~200–400 ms |
| TTS | Cartesia Sonic (streaming) | ~150–250 ms |

End-to-end perceived latency ≈ **600–900 ms** with streaming throughout.

## Architecture

```
 Caller ──WebRTC──> LiveKit ──> STT ──text──> TurnProcessor
                                                  │
                                          IntentRouter (regex map, priority)
                                                  │  picks Intent
                                          PromptComposer (persona + task)
                                                  │
                              StatelessLLM  messages = [system, utterance]  ← NO history
                                                  │ token stream
                                                 TTS ──audio──> LiveKit ──> Caller
```

## Layout

```
app/
  models.py         # immutable domain types
  config_loader.py  # YAML -> validated config (fail fast)
  matchers.py       # Matcher strategy (RegexMatcher) + regex compilation
  router.py         # IntentRouter: utterance -> system prompt (pure, stateless)
  llm.py            # LLMClient abstraction + OpenAI-compatible streaming client
  pipeline.py       # TurnProcessor: route -> stream reply
  factory.py        # composition root (env-driven wiring)
  server.py         # FastAPI: /health, /route, /chat (test without audio)
  livekit_agent.py  # LiveKit voice worker (RoutedLLM adapter)
config/
  regex_prompts.yaml  # ~60 hospital-reception intents (edit this, not code)
tests/                # router, pipeline (statelessness), config validation
web/                  # React voice client ("Talk to Sara")
  src/App.tsx         # LiveKitRoom + voice assistant UI
```

## Design principles applied

* **SRP** — each module has one job (load / match / route / call LLM / serve).
* **OCP** — add or change behaviour by editing `regex_prompts.yaml`; add new
  matching algorithms by adding a `Matcher` implementation. No core edits.
* **LSP** — any `Matcher` / `LLMClient` is substitutable; tests use fakes.
* **ISP** — `Matcher` and `LLMClient` are tiny single-method protocols.
* **DIP** — `IntentRouter` and `TurnProcessor` depend on abstractions; the
  concrete provider is chosen only in `factory.py`.
* **Patterns** — Strategy (matchers), Factory/Composition-root (`factory.py`),
  Adapter (`RoutedLLM` bridges our core to LiveKit), DTOs (frozen dataclasses).

## Run it

### 1. Local — text only (no audio, fastest to try)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # add your LLM_API_KEY (Groq)

uvicorn app.server:app --reload

# inspect routing (no LLM call):
curl -s localhost:8000/route -H 'content-type: application/json' \
  -d '{"utterance":"I want to book an appointment"}' | jq

# stream a real reply:
curl -N localhost:8000/chat -H 'content-type: application/json' \
  -d '{"utterance":"booking"}'
```

### 2. Voice — full pipeline (talk to Sara in the browser)

Fill in `LIVEKIT_*`, `DEEPGRAM_API_KEY`, `CARTESIA_API_KEY` in `.env` (the
`LIVEKIT_*` placeholders MUST be replaced with real values from
cloud.livekit.com). Then start **three** processes:

```bash
# Terminal 1 — LiveKit agent worker (Sara's brain: STT -> routed LLM -> TTS)
python -m app.livekit_agent dev

# Terminal 2 — FastAPI token server (mints room-join tokens for the browser)
uvicorn app.server:app --reload

# Terminal 3 — React voice client
cd web
npm install
npm run dev            # open http://localhost:5173 and click "Talk to Sara"
```

How it fits together:

```
Browser (web/)  --POST /token-->  FastAPI (app/server.py)   # gets a join JWT
      |                                                       
      +--WebRTC audio-->  LiveKit Cloud  <--audio-->  Agent worker (livekit_agent.py)
                                                        STT -> IntentRouter -> stateless LLM -> TTS
```

The agent worker auto-joins the room when the browser connects (LiveKit
automatic dispatch). Allow microphone access when the browser prompts.

### 3. Docker

```bash
docker compose up --build            # api on :8000 + voice-agent worker
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Covers: intent matching across many phrasings, **priority** (emergency beats
booking), fallback, determinism, persona+task composition, config validation,
and **end-to-end statelessness** (turn N never sees turn N-1).

## Swapping the LLM provider

Change env only — no code:

| Provider | `LLM_BASE_URL` | `LLM_MODEL` | `LLM_API_KEY` |
|----------|----------------|-------------|----------------|
| Local Ollama | `http://localhost:11434/v1` | `llama3.2:1b` | `ollama` (any value) |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.1-8b-instant` | Groq key |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | OpenAI key |
| Local vLLM | `http://vllm:8000/v1` | your served model | any value |

> **Ollama in Docker:** containers can't reach the host's `localhost`. Use
> `LLM_BASE_URL=http://host.docker.internal:11434/v1` instead.

For Anthropic Claude (e.g. `claude-haiku-4-5` for speed), add a small
`AnthropicClient` implementing the `LLMClient` protocol — the rest is unchanged.
```
