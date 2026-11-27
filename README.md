# VAF Unified LLM Gateway

One REST API for Google Gemini, OpenAI, Claude and Ollama. Switch providers, measure response latency and inspect reported token usage without rewriting your application.

Developed by [VAF](https://vaf.ai/).

## Features

- Unified text generation API and browser playground.
- Key-free deterministic demo mode.
- Configurable model and per-provider HTTP timeout.
- Explicit opt-in fallback on transient upstream failures.
- In-memory latency, status and provider-reported token metrics.
- Safe error categories without raw upstream error bodies.
- Docker configuration and offline automated tests.

## Quick start

Python 3.12 recommended. From the extracted project folder:

```bash
python -m venv .venv
source .venv/Scripts/activate   # Windows Git Bash
# Linux/macOS: source .venv/bin/activate
# PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [Playground](http://127.0.0.1:8000) or [Swagger](http://127.0.0.1:8000/docs). Select `demo` and submit a prompt. Demo echoes a limited portion of your prompt; it is not an LLM.

## Connect a provider

Stop the server before configuring the environment. `.env.example` is a reference, not automatically loaded. Bash commands:

```bash
export ENABLE_LLM=true
export PROVIDER_TIMEOUT_SECONDS=90
export GEMINI_MODEL=gemini-3.5-flash-lite
read -s -p 'Gemini API key: ' GEMINI_API_KEY
export GEMINI_API_KEY
echo
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Select `gemini` in the playground. The Gemini model was tested in VAF's previous starter kit; live execution of this gateway still needs verification. Use a model your account can access.

| Provider | Environment variables |
|---|---|
| Gemini | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| OpenAI | `OPENAI_API_KEY`, `OPENAI_MODEL` |
| Claude | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (required model ID) |
| Ollama | `OLLAMA_URL`, `OLLAMA_MODEL` (start Ollama and pull model first) |

All non-demo providers require `ENABLE_LLM=true`. Use server-side secrets; never commit keys. PowerShell users can set variables with `$env:NAME = 'value'`.

## API example

```bash
curl -X POST http://127.0.0.1:8000/v1/generate \
  -H 'Content-Type: application/json' \
  -d '{"provider":"demo","prompt":"Explain API gateways"}'
```

With Gemini configured, change `provider` to `gemini`. Optional `model` overrides the server default and `max_tokens` controls the upstream output budget. Responses include text, provider, model, latency, reported input/output tokens and attempts. Unknown token counts are null.

### Optional fallback

```json
{
  "provider": "gemini",
  "prompt": "Explain API gateways",
  "allow_fallback": true,
  "fallback": [{"provider": "ollama", "model": "llama3.2"}]
}
```

Configure both providers before using this example. The prompt is sent to the next target only on a transient error (timeout, network failure, selected upstream 5xx or 429). At most three fallback targets are allowed. Fallback requires explicit consent because prompts may be sent to another provider and additional charges may occur. No automatic retry of a target is performed unless it is explicitly listed again. The HTTP timeout is per phase, not an overall request deadline.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /` | Browser playground |
| `GET /health` | Process health |
| `GET /v1/providers` | Configured provider indicators (not live health) |
| `POST /v1/generate` | Unified generation |
| `GET /v1/metrics` | Last 500 attempts in this process; latest 20 shown |
| `GET /docs` | Swagger UI |

## Architecture

```mermaid
flowchart TD
    U[Browser or API client] --> A[FastAPI gateway]
    A --> R[Provider routing and fallback]
    R --> D[Demo]
    R --> G[Gemini]
    R --> O[OpenAI]
    R --> C[Claude]
    R --> L[Ollama]
    R --> M[In-memory metrics]
```

## Docker

```bash
docker compose up --build
```

The supplied Compose file runs demo mode on localhost. Docker build not tested here.

## Troubleshooting

| Result | Action |
|---|---|
| 403 | Enable LLM calls or select demo. |
| 400 | Check API key, model or fallback consent. |
| 429 | Check provider quota. |
| 504 | Check connectivity or increase `PROVIDER_TIMEOUT_SECONDS` (1–180). |
| 502 | Inspect sanitized error category, e.g. `upstream_http_404`; check model access. |

## Security and scope

This is a local-development text-generation gateway, not a production proxy. It does not provide authentication, tenant isolation, rate limiting, persistent metrics, streaming, cost estimates or an OpenAI-compatible endpoint. The API accepts user-selected model IDs, so only expose it to trusted local users. Cloud providers receive prompts; use non-sensitive data. Metrics do not store prompts or keys. Token counts are provider-reported and do not represent complete billing usage (e.g. hidden reasoning or failed requests). Keep the Ollama server URL trusted. The demo is not AI-generated. All four adapters have mock tests, not live gateway tests.

## Roadmap

- Configurable pricing and cost estimates
- Streaming and bounded retries
- Authentication and tenant quotas
- Persistent metrics and tracing

## Contributing and business enquiries

Issues and pull requests are welcome subject to the approved repository license. For enterprise AI gateways, integrations and custom development, visit [VAF](https://vaf.ai/).

## License

Add a company-approved license before publishing as open source. No additional reuse rights are granted by this README.
