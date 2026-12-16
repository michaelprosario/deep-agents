# From tool calls to deep work: an introduction to Deep Agents

An agent that answers one question with one tool call can be simple. An agent asked to research a company, compare several sources, delegate different topics, and produce a cited report has a different challenge: it must organize work, keep useful context, and bring its results together.

Deep Agents is designed to provide that structure. It gives developers a ready-to-customize agent harness for multi-step work, built on LangChain and running on LangGraph. Rather than assembling every piece of an agent workflow from scratch, you can start with capabilities such as planning, a virtual filesystem, and specialized subagents, then connect your own models, prompts, and tools.

This post introduces those ideas through the account research agent in [`src/account_brief/infra/agent.py`](../src/account_brief/infra/agent.py).

## Why use a framework for deep agents?

A model can choose tools and continue in a loop, but a useful application needs more than a loop. A long-running task may need to be broken into manageable steps; research notes may need to survive as the conversation grows; independent work may be delegated; and a caller may need progress updates or a structured final result.

You can build those mechanisms yourself. The tradeoff is that your application then owns the orchestration and context-management details as well as its domain logic. Deep Agents packages a configurable harness around the agent loop, so developers can concentrate on the task-specific pieces: what the agent should do, what tools it may use, and what outputs the application expects.

Deep Agents is not a replacement for LangChain or LangGraph. LangChain supplies core building blocks for agent applications, while LangGraph provides the runtime for execution features such as streaming and persistence. Deep Agents builds on those foundations with a higher-level harness. If you need a small, tightly controlled agent, a base LangChain agent may be a better fit; if you need explicit deterministic workflow routing, consider LangGraph directly.

## The building blocks

### A harness around the agent loop

The harness brings together the model, instructions, tools, and capabilities that support multi-step work. It is configurable: an application can provide a model and tools, define specialized agents, and choose a filesystem backend or checkpointer. The harness is a starting point, not a requirement to use every capability.

### Planning

Planning lets an agent break a larger request into steps and track its progress. In the account research example, the orchestrator's prompt asks it to plan, confirm the company's identity, delegate research, save findings, and then write the brief. A plan can help the model manage the task, but it is not a substitute for application-level validation or a guarantee that every step succeeds.

### A virtual filesystem for context and artifacts

Agents can use files as working context: for example, save intermediate research and read it again when preparing a report. A backend determines where those files live and how they are accessed; it need not be the same storage choice for every application.

The example supplies a `FilesystemBackend` rooted in a run-specific directory. The agent's `/brief.md` and `/findings/...` paths therefore act as its working files for that run, while the application can load those artifacts afterward.

### Subagents for focused work

A parent agent can delegate a focused task to a subagent with its own instructions, model, tools, and output format. This is useful when work naturally divides into specialties. Each subagent can focus on its assignment, while the parent coordinates the overall task and combines the results.

In the example, the work is split among a news researcher, a hiring researcher, and a technology researcher. Their findings use the `ResearchFindings` schema, so the parent has structured information to synthesize instead of three unrelated prose responses.

### Tools connect the agent to the application

Tools are the operations the model can request. They should represent useful, well-scoped actions and return information in a form the agent can use. In this application, tools search the web, fetch public pages, and detect technology signatures. The prompts explain how those tools should be used, while the tool implementations handle the actual work.

## Walking through the account research agent

The application separates setup into two steps. `_build_subagents` creates the shared research tools and defines the three specialists. Here is a shortened excerpt:

```python
subagents = [
    {
        "name": "news-researcher",
        "description": "Finds news about the company from the last 90 days.",
        "system_prompt": prompts.NEWS_PROMPT.format(today=today),
        "tools": [tools["web_search"], tools["fetch_page"]],
        "model": researcher_model,
        "response_format": ResearchFindings,
    },
    # Hiring and technology researchers follow the same pattern.
]
```

Each entry gives the specialist a distinct job and the tools appropriate to it. The structured response format is important: each finding can carry a claim, evidence, source URL, date, and confidence. This gives the application a useful contract at the boundary between research and report-writing.

`build_agent` then assembles the orchestrator:

```python
return create_deep_agent(
    model=_model(settings.orchestrator_model, settings),
    tools=[tools["web_search"], tools["fetch_page"]],
    system_prompt=system_prompt,
    subagents=subagents,
    backend=FilesystemBackend(root_dir=run_dir, virtual_mode=True),
    checkpointer=checkpointer,
)
```

Notice the separation of responsibilities:

- The **orchestrator model** plans and synthesizes. The research specialists can use a separate model.
- The **system prompt** describes the workflow and the rules for reliable, cited output.
- The **top-level tools** help the orchestrator confirm the company and domain.
- The **subagents** handle the focused research assignments.
- The **backend** gives the agent a run-scoped place to save and read files.
- The optional **checkpointer** supports stateful conversations when one is supplied.

For a brief, `DeepAgentBriefGenerator.generate` creates a fresh run directory, builds the agent, and asks it to research the company and write `/brief.md`. The orchestrator prompt specifies a sequence: confirm the company, delegate research in parallel, save each specialist's structured result under `/findings/`, and synthesize the brief from those results. The application then reads the files and validates findings against the Pydantic schema.

That workflow shows how a framework capability and application code complement each other. Deep Agents provides the agent harness and delegation mechanism; this project supplies the research tools, detailed instructions, output schema, storage location, and post-run loading.

The same module also builds a chat agent. It passes an `InMemorySaver` checkpointer and a thread ID, so turns in that chat can share state during the process lifetime. This is in-memory checkpointing, not durable storage across restarts. Choosing a persistence backend is an application decision, and the lifetime and isolation of stored state should match the product's needs.

## What to take away

Deep Agents is useful when an agent needs to do more than respond once: it needs a working process for planning, context, delegation, and output. Start with the task and identify which of those capabilities it actually needs. Then add focused tools and subagents, choose storage deliberately, and validate important results in application code.

The account research example is a practical starting point: the orchestrator coordinates work, specialists investigate separate topics, and the final brief is grounded in structured findings. Explore the [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview), the [Python quickstart](https://docs.langchain.com/oss/python/deepagents/quickstart), and the [subagents guide](https://docs.langchain.com/oss/python/deepagents/subagents) in the LangChain docs for more patterns and configuration options.

Then explore the full application in the [deep-agents GitHub repository](https://github.com/michaelprosario/deep-agents) to see how the agent fits into the surrounding project.
