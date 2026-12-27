# Python-Prompt-Puzzle

**English** | [日本語](README.ja.md)

A puzzle game: get an LLM to give the right answer with the shortest prompt you can. Among the prompts that pass, the fewer tokens, the higher the rank.

Every LLM call goes through a home-made, OpenAI-compatible gateway. It handles rate limits and token counting, so the game can keep running within free tiers.

![Choosing a puzzle, then passing it with shorter and shorter prompts](docs/demo/demo-en.gif)

Recorded locally with a fake LLM ([video](docs/demo/demo-en.webm)). The game is available in English and Japanese.

## Architecture

Designed to be hosted at no cost, using only free tiers. It ran on Azure and Neon in December 2026 and is now closed; everything below still runs locally.

```mermaid
flowchart LR
    player["Player"] --> web["Game<br/>Next.js"]
    operator["Operator"] --> admin["Admin console<br/>Chainlit, Entra ID sign-in"]
    web --> api["Game API + LLM gateway<br/>FastAPI, internal only"]
    admin --> api
    api --> gemini["Gemini API<br/>free tier"]
    api --> ollama["Ollama<br/>local development"]
    api --> mock["Mock<br/>CI and demo mode"]
    api --> db["PostgreSQL<br/>Neon in production"]
```

When the Gemini free tier is close to its limit, the game switches to a demo mode answered by the mock model.

| Directory | Contents |
| --- | --- |
| `apps/api` | Game API and LLM gateway (Python 3.15, FastAPI) |
| `apps/web` | Game (Next.js, TypeScript) |
| `apps/admin` | Admin console (a separate Python 3.13 project) |
| `evals` | LLM evaluation |
| `infra` | Bicep |
| `loadtest` | Load test |
| `docs/adr` | Design decisions |
| `docs/test` | Test specifications |
| `docs/ops` | Operations |

The documents in these directories are written in Japanese.

## Running locally

You need [uv](https://docs.astral.sh/uv/) and Docker.

```sh
cp .env.example .env
uv sync
docker compose up -d --wait postgres
uv run alembic -c apps/api/alembic.ini upgrade head
uv run --env-file .env prompt-puzzle setup-game   # adds the game's tenant and any missing puzzles
uv run uvicorn --factory prompt_puzzle.main:create_app --no-access-log
```

Check it from another terminal.

```sh
curl localhost:8000/healthz   # is the process up?
curl localhost:8000/readyz    # can it reach the database?
```

The API reference is at <http://localhost:8000/docs>.

Start the game in another terminal (needs Node.js 26), then open <http://localhost:3000>. Without a Gemini key, `PP_GAME_MODEL=mock` in `.env` puts every attempt in demo mode, which is not scored.

```sh
cd apps/web
npm ci
npm run dev
```

## Trying the LLM gateway

The gateway is OpenAI-compatible, so the OpenAI SDK and curl work as they are. Create tenants and API keys with the CLI. A key is shown only once.

```sh
uv run --env-file .env prompt-puzzle create-tenant demo
uv run --env-file .env prompt-puzzle create-key demo     # prints pp_...

curl localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer pp_..." -H "Content-Type: application/json" \
  -d '{"model": "mock", "messages": [{"role": "user", "content": "hi"}]}'
```

| Model | Goes to | Available when |
| --- | --- | --- |
| `mock` | A mock that returns a fixed answer | Always |
| `default` | Gemini 3.5 Flash-Lite | `PP_GEMINI_API_KEY` is set in `.env` |

`PP_MODEL_ROUTES` changes which model each name goes to. Ollama is available once `PP_OLLAMA_BASE_URL` is set. To stay within the Gemini free tier, the gateway has its own per-minute and per-day limits, set below Gemini's. Near those limits, or when Gemini stops responding, it switches to demo mode. An answer whose `X-PP-Provider` header is `mock` came from demo mode.

## Trying the game API

Set `PP_SESSION_SECRET` in `.env` before starting. Without a Gemini key, set `PP_GAME_MODEL=mock` to put every submission in demo mode, which is not scored.

```sh
# Join. Players must be 18 or over and agree that their input is sent to the Gemini API.
curl -c jar -X POST localhost:8000/game/session \
  -H "Content-Type: application/json" -d '{"nickname": "alice", "accept_terms": true}'

curl -b jar "localhost:8000/game/puzzles?lang=en"
curl -b jar -X POST localhost:8000/game/puzzles/uppercase/submissions \
  -H "Content-Type: application/json" -d '{"prompt": "Uppercase:"}'
curl localhost:8000/game/puzzles/uppercase/ranking
```

The score is the number of tokens in the prompt (tiktoken's `o200k_base`). A prompt that contains the model answer is disqualified. Puzzles start in [puzzles.toml](apps/api/src/prompt_puzzle/game/puzzles.toml); once loaded, the database is the source of truth. Edit them through the admin API (the admin console), and write them back to TOML with `prompt-puzzle export-puzzles`. `setup-game --overwrite` replaces them with the contents of puzzles.toml.

## Tests

```sh
uv run ruff check .
uv run mypy
uv run --env-file .env pytest --cov

# Admin console (Python 3.13)
(cd apps/admin && uv run ruff check . && uv run mypy && uv run pytest --cov)

cd apps/web
npm run lint && npm run typecheck && npm run test:coverage
npm run test:e2e    # starts a fake LLM, the API and the game, and plays through
```

Tests that need a database create a temporary one, so development data is never touched. The E2E tests recreate a database whose name ends in `_e2e` on every run (setup: [apps/web/README.md](apps/web/README.md)). CI also checks dependencies (pip-audit, npm audit), leaked secrets (gitleaks) and container images (Trivy), and Dependabot proposes updates.

## Administration

The admin API (`/admin`) accepts only admin API keys, issued with the CLI (`prompt-puzzle create-key <tenant> --admin`). It edits and publishes puzzles, versions and rolls back the system and grading prompts, hides inappropriate records, and manages tenants, keys and usage. Every change is kept in an audit log.

The admin console ([apps/admin](apps/admin/README.md)) is a Chainlit app that calls the admin API. Its Prompt Lab runs one prompt against several models and prompt versions and lines up the results. Chainlit 2.12.0 has unpatched vulnerabilities, so the console runs only behind Microsoft Entra ID sign-in, with unused features turned off. What happens if no fix is released is recorded in [ADR 0015](docs/adr/0015-admin-console.md).

## Evaluation

Golden datasets for each puzzle ([evals/golden/](evals/golden/)) check on every pull request that the graders pass and fail the right answers. The `prompt-puzzle-eval` script runs reference prompts through the gateway and reports the pass rate, latency and token count of each model as HTML. CI runs it against a fake LLM; evaluations of real models are started by hand (see [evals/README.md](evals/README.md)).

## Deploying to Azure

The steps, including how to take it down, are in [docs/ops/deploy.md](docs/ops/deploy.md). These are the resources it creates; the free-tier conditions and definitions are in [infra/README.md](infra/README.md).

- A Container Apps environment with three apps (game, API, admin console)
- Log Analytics and Application Insights
- A managed identity for GitHub Actions, and a budget alert

Only the game is open to the internet. The API can be reached only from inside the environment, and the admin console only by one named Entra ID user.

## Operations

The targets are 99.5% monthly availability for the game API, a p95 of 8 seconds or less from submission to verdict, and a p95 of 100 ms or less added by the gateway. A local [load test](loadtest/README.md) met both latency targets with 50 simultaneous players (database in the same region, 0.5 vCPU for the API).

While the game is deployed, GitHub Actions compares the production logs with the alert thresholds every six hours. Once a day it deletes records older than 30 days (passed attempts stay, for the rankings) and opens the game from outside. Failures are reported by email. The runbook and the release and backup procedures are in [docs/ops](docs/ops/README.md).

## Security

Measures follow the [OWASP Top 10 for LLM Applications 2025](https://genai.owasp.org/llm-top-10/).

| Item | Measures |
| --- | --- |
| LLM01 Prompt injection | LLM answers carry no authority. Rules decide the score first; the LLM grader receives the answer as data and replies with structured output |
| LLM02 Sensitive information disclosure | Logs and audit logs leave out prompt text, and traces send only allowed fields. The game asks players not to enter personal information |
| LLM03 Supply chain | Dependencies, images and Actions are pinned by hash and checked with pip-audit, npm audit, Trivy and Dependabot |
| LLM04 Data and model poisoning | Nothing is trained. Only administrators can change puzzles and prompts, with versions and an audit log |
| LLM05 Improper output handling | Output is never executed and is shown as plain text, under a CSP |
| LLM06 Excessive agency | The LLM is given no tools |
| LLM07 System prompt leakage | System prompts contain no secrets |
| LLM08 Vector and embedding weaknesses | Not used |
| LLM09 Misinformation | Answers are used only to judge puzzles, and the graders are checked against golden datasets |
| LLM10 Unbounded consumption | Input and output lengths are capped, with limits per player, key, tenant and overall; near the limit, the game switches to demo mode |

## Design decisions

Written in Japanese.

- [0001 Versions and free-tier conditions](docs/adr/0001-tech-versions.md)
- [0002 Chainlit as a separate Python 3.13 project](docs/adr/0002-chainlit-standalone-project.md)
- [0003 LLM provider abstraction and demo mode](docs/adr/0003-provider-interface-and-demo-mode.md)
- [0004 Switching between Neon and local with only the connection string](docs/adr/0004-database-connection.md)
- [0005 No prompt text or secrets in logs](docs/adr/0005-logging-without-prompts.md)
- [0006 Gateway authentication, limits and audit](docs/adr/0006-gateway-limits-and-audit.md)
- [0007 Managing tenants and keys by CLI before the admin API](docs/adr/0007-admin-cli-before-admin-api.md)
- [0008 Scoring, cheating prevention and rankings](docs/adr/0008-game-scoring-and-ranking.md)
- [0009 Counting tokens with tiktoken's o200k_base, bundled in the image](docs/adr/0009-tokenizer-in-the-image.md)
- [0010 Calling the API from the Next.js server](docs/adr/0010-game-screen-architecture.md)
- [0011 Frontend tools and versions](docs/adr/0011-frontend-toolchain.md)
- [0012 Evaluation: golden datasets and script](docs/adr/0012-evaluation.md)
- [0013 Admin API authentication and audit](docs/adr/0013-admin-api.md)
- [0014 The database as the source of puzzles, and versioned prompts](docs/adr/0014-puzzle-source-and-prompt-versions.md)
- [0015 Structure and protection of the admin console (Chainlit)](docs/adr/0015-admin-console.md)
- [0016 Azure deployment](docs/adr/0016-azure-deployment.md)
- [0017 Sending only allowed fields to Application Insights](docs/adr/0017-telemetry-allowlist.md)
- [0018 Making the admin console container immutable](docs/adr/0018-admin-container-filesystem.md)
- [0019 Data deletion and monitoring with GitHub Actions](docs/adr/0019-retention-and-monitoring.md)
- [0020 Placing the apps near the database and cutting round trips](docs/adr/0020-database-distance.md)
