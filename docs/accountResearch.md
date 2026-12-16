

# Technical Plan: Account Research Brief Agent

**User story:** As a seller, I want a researched brief on an account (recent news, hiring, tech stack, likely pain) before I reach out, so my first touch doesn't sound generic.

## 1. What "done" means (acceptance criteria)

1. Given a company name (and optionally its domain), the agent produces a brief in under ~5 minutes.
2. The brief has these sections: **Snapshot**, **Recent News (last 90 days)**, **Hiring Signals**, **Tech Stack**, **Likely Pains**, **Suggested Opening Angles**, **Suggested Roles to Reach Out To**, **Gaps**, and **Sources**.
3. **Every factual claim cites a source** (`[n]` → URL). Pains, angles, and suggested roles are clearly labeled as *hypotheses* and point to the evidence behind them.
4. If the seller provides their own product context, pains, angles, and roles are tied to it. Without it, they stay generic to the account.
5. The agent says when it couldn't find something (a "Gaps" list) instead of making it up.
6. Output: `brief.md` (for people) and `findings/*.json` (for downstream tools such as CRM sync or an email drafter).

## 2. Architecture

```
                ┌──────────────────────────────────────────┐
  CLI / API ──▶ │ Orchestrator deep agent (Gemini Pro)     │
                │  • write_todos (planning)                │
                │  • filesystem: /findings, /brief.md      │
                │  • task(): delegates to subagents        │
                └───────┬───────────┬───────────┬──────────┘
                        │           │           │   (parallel task calls)
              ┌─────────▼──┐ ┌──────▼─────┐ ┌───▼──────────┐
              │ news-      │ │ hiring-    │ │ tech-stack-  │  Gemini Flash
              │ researcher │ │ researcher │ │ researcher   │  structured output
              └─────┬──────┘ └─────┬──────┘ └────┬─────────┘  (ResearchFindings)
                    │              │             │
              web_search      web_search     detect_tech_stack
              fetch_page      fetch_page     web_search, fetch_page
```

**Why a deep agent rather than a single chain:**
- The research is open-ended and multi-hop (company → domain → careers page → job posts → tools named in the posts). Planning (`write_todos`) keeps it on track.
- **Subagents isolate context.** Each researcher reads many noisy pages but returns a compact, structured summary, so the orchestrator's context stays clean for the synthesis step.
- **The filesystem** gives a place to keep intermediate findings that can be inspected, which helps with debugging and evals.

**Model split:**
- Orchestrator: `gemini-3.1-pro-preview`, for planning and the reasoning-heavy pain synthesis.
- Researchers: a Flash model (configurable), which is cheaper and faster for search-and-extract loops.
- Both are set by environment variables so you can try other models without code changes.

## 3. Components

| Module | Responsibility |
|---|---|
| `config.py` | Settings from env (model IDs, API keys, limits). |
| `tools.py` | `web_search` (try to use gemini and google search), `fetch_page`, `detect_tech_stack` (homepage HTML/header fingerprinting). Outputs are trimmed to keep the context small. |
| `schemas.py` | Pydantic `Finding` / `ResearchFindings`: claim, evidence, source_url, date, confidence. These force citations at the subagent boundary. |
| `prompts.py` | Orchestrator and subagent system prompts, plus the brief template. |
| `agent.py` | `build_agent()`: builds the Gemini models, subagents and `FilesystemBackend` (one run directory per account). |
| `cli.py` | `account-brief "Acme Corp" --domain acme.com --seller-context "..."`. Streams progress, then validates the output. |

## 4. Key design decisions

- **Citations are enforced in two places:** the subagents' structured schema needs `source_url` on every finding, and a post-run check flags a brief that has no `[n]` markers or no Sources section.
- **Pains are inferred, not stated as fact.** The prompt asks for 2–4 pain hypotheses, each with a "because" that points to findings, and a confidence level.
- **Roles are suggestions, not verified positions.** Each recommendation explains its relevance using cited findings and offers a low-pressure conversation starter to build an early relationship. Do not invent names or assert that a suggested role exists; note insufficient evidence in Gaps.

- **Recency:** news searches use `topic="news"` with `time_range="month"`/`"year"`. The orchestrator is told today's date.
- **Disambiguation first:** the orchestrator confirms the company's domain before it delegates. This avoids "researched the wrong Acme" failures.
- **Deterministic tech detection is preferred over LLM guessing:** `detect_tech_stack` matches known signatures in the HTML and headers, and job posts add to it. Each technology is tagged with where it was seen.

## 5. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Hallucinated facts | Schema needs a source; prompt says "no source, no claim"; post-run check; evals (below). |
| Wrong company | Domain resolution step; seller can pass `--domain`. |
| Cost/latency blowup | Flash for subagents, `max_results` caps, trimmed page content, recursion limit. |
| Stale info | News time filters; dates shown in the brief. |
| PII | The brief covers the company, not private individuals. Prompts say not to profile individual employees beyond public leadership roles. |



## 7. Milestones

1. **M1 – MVP (this repo):** CLI, three researchers, brief.md + findings JSON, offline tests.
3. **M3 – Integrations:** CRM context in (existing notes, open opps) via MCP or tools, brief pushed back to the CRM account record, Slack delivery. Caching per domain (24h).
4. **M4 – Serve:** LangGraph server deployment, async job API, checkpointer for resume, human-in-the-loop review before CRM write-back.
