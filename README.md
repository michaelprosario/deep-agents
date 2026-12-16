# deep-agents

## Account Research Brief Agent

A [Deep Agents](https://github.com/langchain-ai/deepagents) app that produces a researched, cited brief on an
account before a seller reaches out (spec: [docs/accountResearch.md](docs/accountResearch.md)).

An orchestrator agent (Gemini Pro) plans the work, confirms the company's domain, and delegates in parallel to three
Gemini Flash subagents (`news-researcher`, `hiring-researcher`, `tech-stack-researcher`) that return structured
`ResearchFindings`. The orchestrator then writes the brief.

### Setup

```bash
uv sync
cp .env.example .env   # set GOOGLE_API_KEY
```

### Usage

```bash
uv run account-brief "Acme Corp" --domain acme.com \
  --seller-context "We sell a fraud analytics platform for payments companies"
```

Or with Docker: `docker compose run --rm account-brief "Acme Corp" --domain acme.com`

### Interactive console chat

```bash
uv run account-brief-chat
```

Opens a text console where you converse with the same deep agent (multi-turn, remembers context), e.g.
`Research Acme Corp (acme.com). We sell a fraud analytics platform.` then follow up with `What hiring signals did you find?`.
Observable tool activity streams safely to stderr; raw queries and page contents are not displayed. Console commands:
`/help`, `/new` (fresh conversation), `/quit` (or `/exit`, Ctrl-D).
Each conversation writes to `runs/chat-<timestamp>/<company-slug>/` (`brief.md`, `findings/*.json`).
Proposed progress and latency improvements are in [docs/accountBriefAgentImprovements.md](docs/accountBriefAgentImprovements.md).

With Docker: `docker compose run --rm account-brief-chat`

Each run writes to `runs/<company>-<timestamp>/`:

- `brief.md` – Snapshot, Recent News (90 days), Hiring Signals, Tech Stack, Likely Pains, Suggested Opening Angles,
  Suggested Roles to Reach Out To, Gaps, Sources. Role recommendations include evidence-backed rationale and
  low-pressure conversation starters for building relationships. Every claim cites `[n]` → URL; pains, angles, and
  suggested roles are labelled hypotheses, not confirmed positions.
- `findings/news.json`, `hiring.json`, `tech_stack.json` – structured findings (claim, evidence, `source_url`, date,
  confidence) for downstream tools such as CRM sync or an email drafter.

The CLI streams progress to stderr and validates the output (required sections, `[n]` markers, Sources list, Gaps,
findings schema). Exit codes: `0` ok, `1` failed, `2` configuration error, `3` brief produced with validation warnings.

### Configuration (environment / `.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | – (required) | Gemini API key |
| `ORCHESTRATOR_MODEL` | `gemini-3.1-pro-preview` | Planning and synthesis |
| `RESEARCHER_MODEL` | `gemini-2.5-flash` | Subagents |
| `SEARCH_MODEL` | `gemini-2.5-flash` | Model behind `web_search` (Google Search grounding) |
| `RUNS_DIR` | `runs` | Output directory |
| `RECURSION_LIMIT` | `150` | Agent step cap |
| `MAX_SEARCH_RESULTS`, `MAX_PAGE_CHARS`, `MAX_TOOL_CHARS`, `HTTP_TIMEOUT` | 8 / 8000 / 6000 / 15 | Keep context and latency small |

### Layout (Clean Architecture)

```
src/account_brief/
  core/    schemas (Finding, ResearchFindings), commands, AppResult, BriefGenerator port,
           AccountBriefService use case, citation/structure validation   (no external services)
  infra/   config, tools (web_search, fetch_page, detect_tech_stack), prompts, deep agent adapter
  cli.py   `account-brief` entry point
  chat_cli.py  `account-brief-chat` interactive console (ChatService + DeepAgentChatAgent)
tests/     offline unit tests for core and deterministic tools
```

`fetch_page` and `detect_tech_stack` refuse non-public addresses. The brief covers the company, not private individuals.

### Tests

```bash
uv run pytest
```

### Not yet implemented (spec milestones M3/M4)

CRM integration, per-domain caching, and a served/async API are out of scope for this MVP. Live-run quality evals are
not included; the unit tests run offline.
