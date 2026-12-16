# Account Brief Chat: Progress and Performance Improvements

**Status:** Recommendations only; not implemented or benchmarked.

## What happens today

- `account-brief-chat` sends each message to `ChatService`, which calls `DeepAgentChatAgent.send`. The agent streams root-graph `updates` and `_describe_step` prints tool-call names and selected arguments to stderr. The final assistant reply is printed only after the stream ends.
- The prompt asks the orchestrator to confirm the domain, delegate news, hiring and technology research in parallel, save findings and synthesize the brief. Parallel calls are requested, not guaranteed: the model must issue the calls together and provider/runtime limits may affect execution.
- The current stream does not request subgraph events, so the console can show a `task` call and then appear idle while a researcher searches or reads pages. A slow model call can also produce no status update. Raw tool arguments can expose search queries or paths in the terminal.
- Each `web_search` makes a Gemini request with Google Search grounding. It then attempts to resolve grounding redirects sequentially before applying `MAX_SEARCH_RESULTS`; individual page fetches and model turns add more network round trips. These are plausible latency contributors, **not measured bottlenecks**.
- `RECURSION_LIMIT` is a step cap, not a time limit. `HTTP_TIMEOUT` configures the HTTP client, not a total run deadline or necessarily the Gemini calls. Page and tool character limits trim returned content; they do not bound the time or bytes needed to download a page.
- `AccountBriefService` checks the one-shot brief structure, but `ChatService` currently checks only that the response is nonempty. Neither a schema nor a citation marker proves that a source supports a claim.

## 1. Show useful progress without exposing hidden reasoning

Show **observable actions and results**, not a model's private chain of thought, raw prompts, tool payloads or unverified interim claims. Example terminal output:

```text
Research started.
Confirming the company and domain...
Researching news, hiring and technology...
  News: searching public sources
  Hiring: reading relevant pages
  Technology: finished
Writing the brief...
Finished with 1 research gap. Files: ...
```

These are illustrative: show a step as started or completed only when supported by an actual event. Do not invent percentages, ETAs, completed work or source counts. Display failures, timeouts, ambiguity and gaps explicitly; do not silently relabel a failed researcher as completed. Keep ordinary conversation and follow-up answers concise rather than showing a research pipeline that did not run.

### Proposed implementation

1. Emit a short acknowledgement from the console when a user submits a message. If the workflow is not yet known, say “Working…” rather than asserting that research has started. Continue sending progress to stderr and the final reply to stdout.
2. In the infrastructure adapter, consume `agent.stream(..., stream_mode="updates", subgraphs=True, version="v2")`. The installed LangGraph 1.3.3 supports these options. V2 events use `type`, `ns` and `data`; do not pass them unchanged to `_describe_step`, which expects the current root update dictionary.
3. Translate observed coordinator tool calls, subagent updates and matching tool results into a small typed progress event at the core port: for example `phase`, `topic`, `state` (`started`, `completed`, `failed`) and elapsed time. The CLI renders messages, not raw query text, page contents, credentials or filesystem paths. Correlate concurrent calls by tool-call ID and namespace; do not infer a researcher name from namespace alone. Where a child cannot be mapped confidently, show a generic research update. Deduplicate repeated events and avoid claiming completion merely because a call was requested.
4. For long-running tool operations, consider `stream_mode=["updates", "custom"]` and targeted lifecycle events from tool wrappers using `langgraph.config.get_stream_writer`. Test propagation through the actual delegated path before relying on them; include failure events and do not send page text. Use `messages` streaming only for explicitly user-facing final-answer text, not intermediate model messages or reasoning. Do not print an answer twice; if the final stream cannot be reliably distinguished, keep the current buffered answer.
5. Add a low-frequency elapsed-time heartbeat only if needed. A synchronous blocked stream cannot emit its own heartbeat while waiting: use a managed timer or worker, serialize console writes, and stop/join it on completion, failure, `/new`, interruption and exit. A heartbeat says only that the request is still in progress; it does not imply work is advancing. Ctrl-C should stop the indicator promptly; do not promise that it cancels an already-running provider request unless cancellation is verified.

Preserve the existing `ChatService`/`ChatAgent` boundary, per-conversation thread and follow-up behavior. Map structured events to a string callback first if that is the smallest compatible change, or introduce a typed callback while keeping dependent one-shot CLI call sites consistent. Keep all observed timings monotonic and avoid storing query contents in metrics.

## 2. Measure before optimizing

Instrument locally, by default without sending traces to a third party. Record a run ID and timings for message submission, first visible progress, account resolution, each researcher, search calls, page fetches, synthesis and final output, plus counts of model/tool calls, timeouts, retries and token/cost usage when available. Capture parent/child call IDs to measure whether researchers overlap and identify the critical path. Do not log prompts, seller context, search queries, page bodies, API keys or personal information. If external tracing is later desired, require explicit opt-in and review redaction and retention first.

Create a representative set of public accounts across company sizes and information availability, including ambiguous names, slow/unavailable sites and follow-up questions. Obtain approval before live runs that incur provider costs. Run baseline and candidate configurations on the same inputs in interleaved order, repeat runs, record model/configuration versions and provider errors, and report sample size plus p50/p90 wall time, time to first progress, failure rate and cost. Distinguish cold runs from cache hits. Treat differences as directional until the sample is large enough; no baseline or speedup has been established yet.

Review a sample of final briefs for correct account/domain, required sections and gaps, source-to-claim support, news recency and clearly labeled hypotheses. Report citation support and completeness separately from structural validation. Do not accept faster results that hide missing evidence or turn failures into success.

## 3. Prioritized latency experiments

| Priority | Experiment | Expected benefit and trade-off | Validation / guardrail |
|---|---|---|---|
| P0 | Add timings and nested progress first. | Makes waits understandable and identifies the actual critical path; does not itself make research faster. | First acknowledgement within 1 second of submission in an offline CLI test; events reflect real operations and do not leak raw content. |
| P1 | Verify that the three `task` calls actually overlap after domain resolution. If not, investigate model tool-call behavior and concurrency limits; consider explicit workflow fan-out only if the measurements justify it. | Can reduce serialized researcher time without removing research. | Compare start/end intervals and quality; preserve disambiguation, citation and per-topic findings. Concurrent tools must be safe and rate-limited. |
| P1 | Limit grounded redirect resolution to the selected results **before** resolving them; avoid repeated redirects and duplicated page fetches within a run. | Avoids potentially unnecessary sequential HTTP calls. Result ordering or inaccessible redirects can affect citations. | Compare the cited URLs, accessibility and claim support; retain direct URLs when available and surface resolution failures. Respect existing public-address/network safety checks. |
| P1 | Bound search/page work per researcher and add explicit per-operation and total time budgets. | Prevents long tails and repeated searches, but may leave evidence gaps. | Trial limits against the baseline. A timeout must produce a visible partial result/gap or failure, never a fabricated complete brief. Configure actual Google calls separately from `HTTP_TIMEOUT`; ensure cancellation and cleanup behavior is tested. |
| P2 | Reuse already retrieved pages and findings for follow-ups; optionally cache successful public research by account/domain and topic. | Avoids repeating research. Cached findings can be stale or inappropriate for another seller. | Start with per-conversation deduplication. For broader caching, use explicit TTLs and refresh/bypass, isolate users and seller context, include model/query/recency in relevant keys, retain dates and citations, never cache failures as successes, and report cache age. |
| P2 | Benchmark a faster orchestrator or a smaller research scope behind an explicit option. | May lower model latency/cost but can reduce reasoning or coverage. | Preserve the current model and full brief as defaults until evaluated; compare support, gaps, recency and seller usefulness as well as latency. |

Avoid implementing all experiments at once: establish a baseline, change one factor, then measure again. Prompting parallel calls alone is not proof of parallel execution, and lowering result counts or timeouts is not a free performance win.

## 4. Proposed acceptance tests and rollout

- **Offline:** fake-agent tests for coordinator and nested events, overlapping researchers, event correlation and redaction, no false completion on errors, heartbeat cleanup, Ctrl-C, and `/new`; verify final reply and multi-turn checkpoint behavior remain unchanged. Test one-shot CLI compatibility if the shared callback changes.
- **Research behavior:** deterministic fixtures for slow/failing search, timeout, partial findings, duplicate requests and cached data freshness. Check that citations, gaps and output files remain available and no failed result is reported as successful. Validate the chat-generated brief separately when adding any quality gate; do not assume the one-shot validator already runs in chat.
- **Live evaluation:** compare baseline and each change using the measurement plan above. Initial targets for discussion: first acknowledgement under 1 second, and at least 25% lower median end-to-end time for an optimization without worsening p90 by more than 10% or reducing reviewed citation support/completeness. The existing account-brief spec's approximately five-minute objective is a useful broader goal, not a measured guarantee. Revisit targets after observing the baseline.
- **Rollout:** ship progress and metrics first, then the best-supported optimization behind a flag or conservative default. Keep the existing path available until the quality and latency comparison is acceptable.

## References

- Existing implementation: [chat console](../src/account_brief/chat_cli.py), [agent adapter](../src/account_brief/infra/agent.py), [tools](../src/account_brief/infra/tools.py), [prompts](../src/account_brief/infra/prompts.py), and [account research spec](accountResearch.md).
- [Deep Agents streaming](https://docs.langchain.com/oss/python/deepagents/streaming) and [subagent streaming](https://docs.langchain.com/oss/python/deepagents/subagents#streaming).
