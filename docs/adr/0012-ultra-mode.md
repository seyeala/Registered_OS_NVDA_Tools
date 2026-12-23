# ADR-0012: Mode `ultra`: a planned, coverage-checked flow, with an endpoint per role and skills

**Status:** Proposed. Built: WP26 to WP29. The benchmark met the rule for keeping `ultra`; enabling it is a separate decision (ADR-0004)
**Date:** 2026-12-22

## Context

`bench/` compares the modes on multi-step tool tasks. The errors seen so far are mostly lookups
that were never made, usually a list's next page. Showing `pro`'s reviewer the tool calls stopped
its needless revisions, but it has still approved a total built on an unfinished list, with
`next_page: 2` in the calls it was shown. A model's opinion is a weak check for this; code can
decide it.

Two recent designs address it. Their results do not carry over to the models used here:

- Capability-grounded planning (arXiv 2610.41040): a model states the goals, a classical planner
  derives the calls from the tool catalog, and code rejects calls that break the plan.
- Typed plans with a light judge (arXiv 2612.17231): a typed plan, cheap checks on every step, a
  larger model only when something is flagged.

`ultra` takes the typed plan, the code check and the review on demand. It is our own combination,
so its value has to be measured.

## Decision

### 1. Flow (pattern `plan_cover_verify`)

| Step | Who | What |
|---|---|---|
| Plan | planner (model) | From the task and the executor's tool catalog, a typed list of needed lookups: tool, purpose, what each depends on. The planner cannot call tools. |
| Work | executor (model) | Does the task with its tools. Independent calls may go out in one turn, which the engine already runs in parallel and replays in order. |
| Cover | code | Flags planned lookups never made, lists left unfinished, and failed calls never retried. |
| Fill | executor | Gets the exact gaps and finishes the work. At most `max_fills` times (default 2). |
| Review | reviewer (model) | Runs when `review` says so: `flagged` (default: after any flag, or when evidence was cut), `always` or `never`. Sees the tool calls, as in `pro`. |
| End | code | Returns the answer. If gaps or a rejection remain, the task **fails with the reasons**; it is never returned as completed. |

A plan may be wrong. The executor may mark a planned lookup as not needed, with a reason; that is
a flag, so the reviewer sees it. Agents still run one after another.

An unfinished list is found from the tool's entry, not guessed. A new optional field says how a
result shows there is more:

    - id: shop.list_orders
      more: {field: next_page, argument: page}   # not null: call again with page=<value>

For MCP servers with several tools, `more` is keyed by tool name. A tool without `more` is checked
only against the plan.

As built (WP28):

- The planner's list is typed and may only name tools the executor has. `config/agents.yaml` has a
  planner for it, `demo.lookup_planner`. Without tools the planner is skipped.
- A planned lookup counts as made when the tool was called with different arguments as often as
  the plan names it. It does not check that the arguments fit the plan's purpose.
- "Not needed" is a line in the executor's answer to a fill (`NOT NEEDED P2: reason`), accepted
  only by the reviewer. With `review: never` a gap must be filled.
- A rejection sends the work back too, and counts as a fill.
- A failed call to a tool with side effects is never asked for again; it goes to the reviewer.
- A tool that failed in three turns without working since counts as out of order. Its calls are no
  longer asked for and the reviewer decides. Added after the web pilot, where search was down and
  `ultra` kept asking for it although the facts had been found elsewhere.
- `more` with the value `true` ("has more") asks for any later page.
- `context.mask_after` is refused, because the check reads the tool results.

**Vote** (added 2026-12-23, off by default). All misses `ultra` returned as completed in the
benchmark had raised no flag, so its own checks could not have told them apart. A second run can:

| Setting | Meaning |
|---|---|
| `vote: never` (default) | One run. |
| `vote: auto` | One run when the first run made fewer than `vote_min_calls` (10) tool calls, else a vote. |
| `vote: always` | A vote. |

- A vote does the task again from the start, planner included. Two runs that agree give the
  answer; a third run settles a difference; three different answers fail the task as not sure.
- Code compares the answers: a JSON object or list, the value of a last line `ANSWER: ...`, or an
  answer of at most five words. Case, Markdown and number format do not count. Any other answer
  is returned after one run.
- When the planner, executor or reviewer has a tool that does more than read, there is one run
  whatever `vote` says, so nothing is done twice.
- A run that ends not verified has no vote.
- The gate counts the first run's calls, not the plan's entries. One entry can stand for dozens of
  calls: plans of 5 entries took 22 to 38 calls in the benchmark, two of the misses among them.
- Each run may use the mode's budgets in full, so a voted task can cost up to three times as much.
- `vote_min_calls: 10` is a first guess, not tuned.
- Measured live only on the three questions `ultra` had missed: 14 of 15 right with the vote, 11 of
  15 for the first runs alone, about twice the tokens of one run. The one miss was a wrong answer
  given by two runs: a vote cannot catch a mistake the model repeats. Counted from the saved
  answers of the whole benchmark, a vote would have been right in 97% of cases against 95% for one
  run. See [the report](../../bench/results/README.md).

### 2. Choosing endpoints

Today an agent's `model_profile` picks its endpoint, so using another one for a role means a
second copy of the agent. A role may now name it, in every mode with roles:

    id: ultra
    version: 1
    pattern: plan_cover_verify
    roles:
      planner:  {agent: demo.planner,  model_profile: nvidia-catalog/chat}
      executor: {}                          # the task's own agent and endpoint
      reviewer: {agent: demo.reviewer, model_profile: deepseek/chat}
    review: flagged
    max_fills: 2
    overridable: [review, max_fills, roles.planner.model_profile, roles.reviewer.model_profile]
    status: proposed

or per task, where the mode allows it:

    agent-rt create --agent demo.assistant --input "..." --mode ultra \
        --set roles.reviewer.model_profile=deepseek/chat

As built (WP26): `endpoints` lists what a task may choose. Pattern `single` honours
`roles.executor` too, so `standard` can set its endpoint the same way. A workflow step has
`model_profile` and a gate `checker_model_profile`, set in the mode only. The agent runs, and
appears in the task's record, as `demo.reviewer[deepseek/chat]`.

- A new endpoint is one entry in `providers.yaml`; its URL, model and key stay in env vars.
- Durable engines need every agent built before launch. The worker builds one variant per agent
  and profile used by a mode, plus those listed in a new `endpoints` list of the mode. A task
  asking for any other profile is refused at submission.
- A worker needs the env vars of every endpoint its modes name when it starts.
- A role on another provider sends it the task and the tool results.

### 3. Tools, MCP servers and skills

These belong to the agent, so every mode gets them and none needs its own copy.

| To add | Do this | Status |
|---|---|---|
| Python tool | entry in `tools.yaml`, id in the agent's `tools` | works today |
| MCP server | the same, `kind: mcp` (stdio, http, sse) | works today |
| NVIDIA retrieval, file tools | the same, their `kind` | works today |
| Skill | folder `config/skills/<id>/SKILL.md`, id in the agent's new `skills` list | **new** |

A skill is instructions and reference files. The agent sees each skill's name and description, and
reads the rest through a `read_skill` tool when it needs it. A skill grants no permission: scripts
in it do not run, and a tool it mentions must still be in the agent's `tools`. The existing rule
stays: a mode may narrow the task agent's tools, never widen them.

### 4. Contract changes

Built: `AgentDef.skills`, `SkillDef`, `RuntimeConfig.skills`; `ModeDef.endpoints`; a checked
`model_profile` in `ModeDef.roles`; `StepDef.model_profile`; `GateSettings.checker_model_profile`;
`agent_ref`; `ToolEntry.more` (`MoreRule`), `ModeDef.review`, `max_fills`, `vote` and
`vote_min_calls`. All are optional, so existing configurations load unchanged.

## Work packages

| WP | Content | Done when |
|---|---|---|
| 26 | Endpoint per role, all modes with roles | `pro` runs offline with its reviewer on a second provider, set in the mode and per task; an unlisted profile is refused; a killed worker recovers the task |
| 27 | Skills, all modes | An agent reads a skill in `single` and `pro`; a path outside the skill's folder is refused |
| 28 | `more`, the coverage check, pattern and mode `ultra` | Scripted models: a skipped page is caught and filled; a gap never filled fails the task; a clean run calls no reviewer; kill and resume passes |
| 29 | Benchmark | Section below, recorded in `bench/results` |

26 and 27 are independent of each other and useful without `ultra`. 28 needs 26.

## Proving it

- Compare `standard@1`, `pro@1` and `ultra@1` on one model with equal budgets.
- Use a new task set, written before `ultra` is tuned and not used for tuning, on which `standard`
  gets 60 to 85% right. The current sets may be too easy to separate the modes. Include tools
  with no `more` entry, so the result does not rest on that field alone.
- At least 100 runs per mode; 40 cannot settle a difference of a few points.
- **Keep `ultra` if** it is at least 15 points above `standard`, not below `pro`, and uses at most
  twice `standard`'s tokens. Report wrong answers returned as completed separately.
- If it misses, leave it `proposed` and keep WP26 and WP27.

**Result (2026-12-23): `ultra` is kept.** On 20 new questions, 100 runs per mode, one model:

| | `standard@1` | `pro@1` | `ultra@1` |
|---|---|---|---|
| Correct | 68 | 73 | 95 |
| Wrong, returned as completed | 32 | 27 | 4 |
| Failed openly | 0 | 0 | 1 |
| Tokens per run | 96,672 | 82,904 | 50,814 |

It is 27 points above `standard` (15 needed), above `pro`, and uses about half of `standard`'s
tokens (twice was allowed). `standard`'s 68% is in the intended range. The result covers long
read-only lookups with arithmetic, not general tasks; details, limits and the saved runs are in
[the report](../../bench/results/README.md).

## Consequences

- `more` helps only where someone declares it. Without it, coverage is as good as the plan.
- Failing honestly means `ultra` can complete fewer tasks than `standard` while returning fewer
  wrong answers.
- Not included: agents running at the same time, model-written code, automatic mode choice, and
  self-tuning prompts.
