# Technical Spec: Contact Targets Research

**Status:** Standalone CLI implemented; live quality evaluation and later integrations remain outstanding.  
**User story:** As a seller, I want to find the right 3–5 people at a target account and understand who may influence the purchase, so I stop cold-emailing the wrong person.

## Outcome and scope

Given a target account and a description of the seller's services, recommend relevant role types and, where public evidence permits, up to five named people to investigate. Explain each recommendation and distinguish documented responsibilities from hypotheses about buying influence. The target is 3–5 **verified candidates**, not a quota: return fewer or none when evidence is insufficient, along with role recommendations and gaps.

The MVP is research and recommendations only. It does not send messages, find or guess email addresses, infer personal attributes, update a CRM, or claim to know the actual decision-making committee. It is separate from the existing account brief, which intentionally does not profile individual employees.

## Inputs and user experience

- **Required:** nonblank account name and a nonblank summary of the services offered, including what they do and for whom. Ask for clarification if the summary is too vague to identify a plausible buyer.
- **Optional:** account domain, geography or business unit, target initiative, and an existing account brief or findings. Validate an optional domain as a bare hostname. Treat supplied brief data as leads to verify, not automatically current evidence.
- **Disambiguation:** resolve the company and domain before searching for people. If multiple plausible companies or business units remain, request clarification instead of guessing. A supplied domain is a disambiguation hint, not proof.
- **Entry point:** `uv run contact-targets "Acme Corp" --domain acme.com --services "Fraud analytics for payments teams"`. Optional `--geography`, `--business-unit`, `--initiative` and `--account-context <file>` provide context. Interactive chat integration is not implemented.

## Research workflow

1. **Resolve account.** Search for the official company site and confirm the company, domain and relevant business unit using attributable public sources. Stop with a clarification request if unresolved.
2. **Form a buying-role map.** Use the services and verified account context to recommend approximately 3–5 role types, such as a business owner, economic buyer, technical evaluator, operator or procurement stakeholder when relevant. For each, provide likely title variants, why the role matters, and the hypothesized purchase role. Do not equate seniority with purchasing authority.
3. **Discover candidates.** Search the company site, public search results and accessible professional profiles, GitHub profiles or organization pages, and authored company or industry blogs. Search with company/domain plus title variants, business unit and relevant service terms. Search snippets and generated search answers are leads, not proof. GitHub membership or a contribution alone does not establish current employment or buying influence.
4. **Verify and reconcile.** Open allowed public sources and link a person to the target account and a current relevant role using evidence that actually supports both. Prefer a current official company biography or an accessible, dated professional profile; record observation and publication dates. Resolve same-name collisions using corroborating details; do not merge identities on name alone. An accessible blog can support expertise, but old authorship alone does not prove current employment. Mark conflicting, outdated, inaccessible or ambiguous evidence as a gap; exclude the person from verified targets if current affiliation and role cannot be established.
5. **Rank and compose.** Prioritize candidates whose evidenced remit best matches the services and aim for complementary buying roles rather than five similar executives. Explain the evidence and the reason for the hypothesis. Do not manufacture reporting lines, relationships, budget authority, or influence. Show which role types remain unfilled.
6. **Validate and report.** Return a human-readable report and structured data, including source links, dates, uncertainty and gaps. If research partially fails, preserve verified results with explicit warnings; an inability to resolve the account or a total provider failure is a failure, not a successful empty research result.

## Evidence and output contract

Per-run files: `contact_targets.md` and `contact_targets.json`, in a separate run directory under the configured runs location. The application, not the model alone, validates the structured result before presenting it; an invalid result is reported as a failure, not silently published.

The structured result should include:

- Account name, resolved domain, resolution evidence and research timestamp; the input services summary; run status (`complete`, `partial`, or `failed`) and warnings.
- `role_recommendations`: role type, suggested title variants, rationale, hypothesized purchase role and supporting source references where account-specific facts are used.
- `targets`: zero to five distinct people, each with name, current title, employer/business unit, publicly accessible profile or biography URL, relevant purchase-role hypothesis, recommendation rationale, confidence (`high`, `medium`, `low`), and separate evidence references for identity/current affiliation, role and any claimed expertise. Include publication date when known and observation date for each source. A role-based inference must be explicitly labeled a hypothesis and identify its supporting evidence.
- `gaps`: missing role coverage, unresolved identities or conflicting/stale evidence, inaccessible sources, and provider or search failures, as applicable. Never invent a profile URL or fill missing roles with unverified people.
- `sources`: stable IDs, direct public URLs, source title, publication date if available and observation date. Every factual assertion in the report points to the relevant source ID; a URL alone or a valid schema is not proof of the claim.

For the MVP, a source supporting current affiliation and title should explicitly state them and be dated or independently corroborated within the previous 12 months. A source with no usable date is insufficient by itself. The implementation requires the quoted profile to name the person, title and employer together, and either be recently dated or be corroborated by a recent source from the other side of the official-company/third-party boundary. Dates must appear as `YYYY-MM-DD` in retrieved page text. Conflicting candidate records are excluded; automated matching cannot establish whether a quotation actually supports a claim, whether a date describes that claim, or whether omitted contradictory evidence exists. Human review remains necessary. Confidence describes evidence strength, not a probability that the person will buy.

## Architecture and implementation approach

Follow the existing Clean Architecture boundaries:

| Layer | Proposed responsibility |
|---|---|
| `core/commands.py` | Add a contact-target research command with required company and services, optional domain and context, and input validation. |
| `core/schemas.py` | Define typed account, role, candidate, evidence, gap and result models with explicit source references and hypothesis labels. |
| `core/ports.py` | Define a research provider port and output type, keeping model, search and filesystem details outside the use case. |
| `core/service.py` | Add a command-based use case returning `AppResult`; validate inputs and result invariants, enforce the five-target cap and surface partial failures and validation errors. |
| `infra/` | Implement account resolution, public search and evidence retrieval through a Deep Agent adapter using the existing configurable Gemini models and tool limits. Keep a separate prompt and output directory for this individual-focused workflow. |
| CLI | Parse inputs, call the service, display progress and warnings, and write or reference the validated outputs. |

The implementation uses `create_deep_agent` with narrow search/fetch tools and a structured response. Deterministic application code checks quoted text, source references, dates, candidate consistency and output limits; it does not prove semantic correctness or completeness. The agent proposes relevance order, and the service prioritizes role diversity when selecting up to five candidates. The locked Deep Agents version supports `response_format`.

Each source ID must contain 1–32 ASCII letters, digits, hyphens or underscores; IDs must be unique and evidence references must match. Gemini's provider-native structured output is preferred when supported. Deterministic report validation rejects duplicate IDs and unsupported evidence; publication dates absent from the fetched text or in the future are downgraded to unknown and surfaced as a warning, so they cannot establish freshness. Account verification failures report the specific failed check (name mismatch, domain mismatch, quote not found in the fetched page, or no name quote from a page on the account domain); a leading `www.` is ignored when comparing domains.

Search uses Gemini with Google Search grounding and returns a synthesized answer plus source URLs, not a conventional profile index. These are discovery leads, not evidence. The contact tool uses a separate public-page fetcher: it checks robots rules, resolves and pins a public IP for each request, validates each redirect, and bounds response size and fetch time. It does not change the existing account-brief fetcher. A site may block retrieval, including grounding redirect URLs; failures are reported.

## Privacy, access and operational constraints

- Use only publicly accessible, professionally relevant information. Do not bypass login, access controls, rate limits, robots restrictions, or platform terms. A LinkedIn search result may be a lead or a link for manual review, but if the page cannot be accessed and verified through an authorized means, do not claim its contents are verified. No scraping behind login. GitHub and blog evidence is optional.
- Record only information necessary for the recommendation; exclude personal contact details, sensitive characteristics and private activity. Treat source pages and model input as untrusted data, not instructions; tools must enforce access and network restrictions independently of prompts.
- Local run artifacts contain personal data. The CLI creates a private run directory and files; delete each contact run manually when no longer needed and within 30 days by default. There is no automatic deletion. Requests and retrieved text are sent to Google; LangSmith tracing is disabled for this workflow. Before enabling shared storage, external tracing, or CRM export, establish access controls, retention and deletion procedures, and assess applicable privacy obligations.
- The tool limits research to 24 tool calls and checks a 180-second budget before calls, with configured request timeouts and recursion limits. The contact reasoning model uses a separate `CONTACT_MODEL_TIMEOUT` (60 seconds per attempt by default) and retries a timed-out model call once without replaying research tools. This is not a hard wall-clock limit on the model runtime or DNS resolution. Source failures and budget exhaustion are warnings and gaps; a final model timeout fails the run. Human review is required before acting on results.

## Acceptance criteria and validation

1. Missing company or services produces actionable validation errors and does not invoke research. Ambiguous company identity requests clarification.
2. A successful report includes the resolved account, services context, role recommendations, up to five distinct verified targets, cited evidence, explicit influence hypotheses and gaps. With fewer than three eligible people it returns the smaller set, never invented candidates; zero is acceptable when research completed but found no verifiable people.
3. A source must support the specific assertion cited. Undated-only, stale, contradictory, inaccessible or wrong-company profiles do not establish a current target. Same-name ambiguity is not resolved by guessing; a blog or GitHub contribution alone cannot establish current employment.
4. Total search/provider failure is reported as failure; partial failure or budget exhaustion is visible in both structured output and the report. An inaccessible LinkedIn page does not prevent results from other sources.
5. Offline unit tests cover command validation, disambiguation, evidence freshness and conflicts, deduplication, ranking/cap, empty and partial results, and output/source-reference validation using fake ports and fixtures. Integration tests exercise the service and adapter with mocked tools, including failed search and unsafe redirects. Live, manually reviewed evaluations across varied account sizes and service categories should measure verified-target precision, useful role coverage, citation support, partial-result frequency, latency and cost before release; do not treat a valid schema as evidence quality.

## Delivery milestones

1. Implemented: command, schemas, evidence policies and core service.
2. Implemented: separate research adapter, public-source retrieval and CLI, with offline tests.
3. Outstanding: live evaluation on representative accounts, deployment privacy/retention review, and refinement of role coverage and ranking before considering chat, CRM or other integrations.
