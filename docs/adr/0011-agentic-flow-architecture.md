# ADR-0011: A layered architecture for long, tool-using agent tasks, and the runtime fixes it needs

**Status:** Proposed
**Date:** 2026-12-18

## Context

A downstream project ran this runtime live for the first time on a long, multi-role task: a
round of source-grounded document work in which a Planner, a Researcher, a reviewing Planner and
a Grader each take one durable task, read a source and a package of structured files, call the
project's own check scripts, and write structured JSON. Every role used mode `standard`
(pattern `single`) on an open model of the 550B-parameter (55B active) class served through
NVIDIA Build. Public summary of what happened:

1. **Cost grew with the square of the steps.** Each model request re-sends the whole
   conversation. The Planner stage made 106 requests; the context reached about 260k tokens and
   the stage counted 11.9M input tokens, of which 11.5M were cache reads and about 0.4M new.
   Half the context was eight full rewrites of one 60 KB JSON file, because the only write tool
   replaces a whole file.
2. **The budget measured the wrong thing.** `budgets.total_tokens_limit` maps to Pydantic AI's
   `UsageLimits`, which counts cached input like new input. The stage was stopped by the
   budget on its closing message, after its work was done; an earlier run of the same stage
   was stopped twice with nothing delivered.
3. **One request took 618 s.** No model profile sets an HTTP timeout, so the OpenAI client's
   defaults apply (read timeout 600 s, 2 retries): the request waited out one full timeout and
   succeeded on the retry.
4. **The durable trace is incomplete.** Read-only tools are not checkpointed (by design, WP4),
   so they leave no record in the system database; reconstructing what an agent read needed a
   log the project added itself.
5. **Checkpoint step names collide.** `DBOSEngine.checkpoint` names a step
   `tool:<module>.<function>`, so one function used by several agents (or several tool entries)
   registers the same step name repeatedly, and DBOS logs "Duplicate registration" warnings at
   start-up.
6. **Judgment failures that a check would have caught.** The model planned 24 new items where
   the request asked for 2 (it resolved a conflict between the request and older decisions on
   its own), wrote item text that is not on the source line it cites, and in the earlier run
   closed its stage although the project's own comparison check reported FAIL.
7. **`pro` could not have helped as built.** `plan_execute_review` gives the reviewer only the
   executor's final text, with no tools, so it cannot open the files it should judge; and the
   review comes after the executor has already committed its side effects. Its budget
   (500k total tokens, shared) is sized for demo tasks.

Requests per minute stayed far below the account's limit (peak 23 in any 60 s; the limit is 40),
so rate was not the problem; context size, the missing gate and the missing timeout were.

## Decision

Adopt a seven-layer architecture made of established patterns, as general runtime features
that any project configures; none of it is specific to the project above. Fix the runtime bugs
first (WP18), then add the layers in the order of section "Work packages".

| # | Layer | Established pattern | In this runtime |
|---|---|---|---|
| 1 | **Durable workflow of fixed steps** | Workflows over autonomous agents where the steps are known; durable execution | New pattern `workflow`: an ordered list of steps in the mode, run by code; the engine checkpoints each step. Code, not the model, decides when a step is done. As built (WP24): `ModeDef.steps` lists `StepDef`s (`id`, `agent`, `goal`, `budgets`, `gate`), run in order; each agent run is checkpointed by the engine, so a worker killed in step 2 resumes there and step 1 does not run again. A failure stops the workflow with `StepFailed`, naming the step. Contract change: `StepDef` and `ModeDef.steps`. |
| 2 | **Bounded agent step** | ReAct inside one step | Each step: one agent, one goal, its own budget, a **fresh context**; state passes between steps through files and a short structured hand-off, never through chat history. As built (WP24): the hand-off schema is the step agent's `output_schema` (layer 4), required on every step but the last; a step's prompt holds only the task input, its goal and the previous hand-off; a step has its own usage, held to its own budgets or, without them, to the task's limits for that step alone, and added to the task's; a step may have its own gate (layer 5). |
| 3 | **Agent-computer interface** | SWE-agent ACI: concise tools, numbered views, small edits checked on write | Tool kind `aci` (`tools/aci.py`): numbered `read`, `search`, and `edit` of a line range or a JSON field (RFC 6901 pointer), confined to a root named by an env var, each edit followed by an optional configured check whose result is returned with the edit. Edits are checkpointed and journaled under the root so a recovered step does not apply them twice. Contract change: `ToolEntry.kind` gains `aci` and `ToolEntry.aci: AciSettings`. |
| 4 | **Structured outputs** | Schema-typed outputs | An agent may name an output schema; verdicts and hand-offs are typed objects, validated before the next step reads them. `AgentDef.output_schema` names a JSON Schema file; the agent's output type is Pydantic AI's `StructuredDict(schema, validate=True)`, so an invalid object goes back to the model and, once its output retries are spent, the run fails with the schema error. The object reaches patterns and `api.result` as JSON text. Contract change: `AgentDef.output_schema` and `RuntimeConfig.output_schemas` (the loaded schemas, by agent id). |
| 5 | **Verifier gate** | Evaluator–optimizer; generate-then-verify; feedback retries (Reflexion) | After a step: deterministic checks (configured commands or callables) → optional checker agent with **read tools and a checklist** → typed `APPROVE` / `REVISE` / `ESCALATE` → bounded retries with the feedback → escalation. A step's *commit* action runs only after `APPROVE`. Pattern `execute_verify` with the mode's `gate` (WP22): checks are commands (exit 0 passes, the output on stdin) or `pkg.module:function` callables; the checker gets a per-run typed output (`GateVerdict`); `config.load` refuses a checker with a tool whose effects are not `read`. Checks and the commit run through one engine-registered recorded step, `gate_step` (a DBOS step, a Temporal activity), given `{task_id, input, output}`; the commit must be idempotent by `task_id`, since a worker that stops during it runs it again. Contract change: `ModeDef.gate: GateSettings` and `GateCheck`. |
| 6 | **Context management** | Observation masking; compaction; structured notes | A run option replaces tool results older than the last *k* turns with a one-line placeholder (tool name, arguments, size), keeping the model's own turns. Optional notes: an `update_notes` tool whose latest text is added to every request's instructions; kept in the run's history, not a file, so recovery replays it. |
| 7 | **Human escalation** | Human-in-the-loop interrupts | Mode setting `escalation`: **`off` by default**: an `ESCALATE` verdict, or retries exhausted, ends the task as `failed` with the reason and the gate's report in the result. `ask` is opt-in: the task moves to the existing `waiting` state with the question, and `api.approve` (answer and decision) resumes it. As built (WP23): the question is one pending call `escalation-<n>` (tool name `gate.escalate`); deny fails the task, approve accepts the output, approve with an `answer` has the executor revise with it and the gate start over. The wait is durable on both engines (DBOS: `wait_for_external_event`; Temporal: a workflow signal), so an answer sent while no worker runs is acted on once. Contract change: `ModeDef.escalation` and `TaskEngine.approve(..., answer=None)`. |

Cross-cutting, for reproducibility:

- Every run record names the exact model id the provider reported and the mode version.
- Model profiles may set `temperature`, `seed` (where the provider supports it), `timeout_s`
  and `max_retries`; defaults are stated in config, not inherited silently from a client library.
- Budgets may count **new tokens** (`new_tokens_limit` = input − cache reads + output) next to the
  Pydantic AI limits, which stay as backstops.
- Read-tool calls are recorded in the trace (not checkpointed, so recovery behaviour is
  unchanged).
- A tool entry may set `max_retries`: how often the model may retry a call that failed
  validation or asked for a retry. Pydantic AI's default of 1 ended a review attempt in the run
  above.
- The mode evaluation harness (WP12) gains a replay set: recorded tasks that every change to a
  pattern or layer is run against before a mode is enabled (ADR-0004 still applies).

As built (WP25): `TaskResult.record` (`RunRecord`, `AgentRecord`) names the mode as
`id@version`, the pattern, and per agent the configured model id, the model names the provider
reported and the sampling settings sent; a setting the model class does not send is left out with
a warning. OpenTelemetry export of the trace is opt-in (`$AGENT_RT_OTEL`). `eval_modes.py --log`
and `--replay-from`/`--replay-out` build the replay set. Contract change:
`ProviderProfile.temperature` and `seed`, `TaskResult.record`, `RunRecord` and `AgentRecord`.

Alternatives not taken:

- **More autonomy with a bigger budget.** It raises the ceiling on the failure seen, not the
  quality; the model class does best on bounded, well-specified steps.
- **LLM summarization of history instead of masking.** Published comparisons on agent
  benchmarks found simple observation masking about as effective at roughly half the cost;
  summarization can be added later as another option.
- **Adopting an external agent framework** (LangGraph, CrewAI and similar). The runtime already
  has the durable engine, registries and modes; the layers are small additions on those seams.
- **A judge model in the evaluation harness.** ADR-0004 keeps evaluation checks deterministic;
  the checker agent of layer 5 is part of a task, not of the evaluation.

## Consequences

- New config fields (mode: `steps`, `gate`, `escalation`, `context`; profile: `timeout_s`,
  `max_retries`, `temperature`, `seed`; budgets: `new_tokens_limit`) need contract changes in
  `contracts/registry.py`, made by the WPs that introduce them, each under this ADR.
- WP18 renames checkpointed tool steps from `tool:<module>.<function>` to
  `tool:<module>.<kind>[<entry id>]` and bumps the DBOS application version to `2`. A DBOS task
  started before the upgrade is not recovered by an upgraded worker: let in-flight tasks finish
  (or cancel them) before upgrading workers.
- `pro@1` and `plan_execute_review` stay as they are for compatibility; the gate is a new
  pattern, and `pro` can later point at it under a new mode version.
- Escalation stays off unless a mode turns it on, so no unattended task waits for a person by
  surprise.
- Cost per step becomes roughly bounded by the step's own reads instead of the whole history.

## Evidence

Public summary only. Live run on NVIDIA Build, 2026-12-18, mode `standard`, four roles in
sequence: Planner stage 106 requests, 11.9M input tokens (11.5M cache reads), 155k output
tokens, 56 min, stopped by `total_tokens_limit` after finishing its work; Researcher stage 57
requests, 3.1M input tokens, 3.5 min. Peak 23 requests in any 60 s. The OpenAI client defaults
were read from the pinned `openai` package (`DEFAULT_TIMEOUT` read 600 s, `DEFAULT_MAX_RETRIES`
2). The duplicate-registration warnings appear in the worker's start-up log for any config in
which two agents list the same Python tool.

References:

- Anthropic, *Building effective agents* (workflows, evaluator–optimizer).
- Anthropic, *Effective context engineering for AI agents* (compaction, notes, sub-agents).
- Yao et al., *ReAct*, arXiv:2210.03629.
- Wang et al., *Plan-and-Solve*, arXiv:2305.04091; Xu et al., *ReWOO*, arXiv:2305.18323.
- Shinn et al., *Reflexion*, arXiv:2303.11366.
- Yang et al., *SWE-agent: Agent-Computer Interfaces*, arXiv:2405.15793.
- Lindenbauer et al., *The Complexity Trap: observation masking vs. LLM summarization*,
  arXiv:2508.21433.
