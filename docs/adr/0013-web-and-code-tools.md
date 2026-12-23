# ADR-0013: Web search, web pages and running code

**Status:** Proposed
**Date:** 2026-12-23

## Context

Agents could call registered functions, MCP servers, NVIDIA's retrieval endpoints and file tools.
They could not search the web, open a page or run code they wrote, so whole kinds of work were out
of reach, and the benchmarks covered only lookups in made-up data.

## Decision

Two tool kinds are added to `ToolEntry.kind` (a contract change that only adds values).

| Entry | Kind, `target` | What the agent gets |
|---|---|---|
| `web.search` | `web`, `search` | Title, address and snippet of up to 20 results |
| `web.open` | `web`, `open` | A page as Markdown in parts of 12,000 characters, or only the lines around a text (`find`) |
| `code.run_python` | `python-sandbox`, the Docker image | Exit code and output of a Python program |

1. **Search** asks a server with SearXNG's JSON interface, named by `endpoint_env`. It needs no key,
   can run on the operator's machine, and other search services can be put behind it. The public
   search engines behind SearXNG limit automated use, so heavy use needs a paid service. The
   alternatives were Pydantic AI's DuckDuckGo tool, which found nothing in our trial because the
   engine refused it, and a service with a key, which nobody could try without an account.
2. **Open** uses Pydantic AI's `web_fetch`, which refuses private addresses and cloud metadata
   addresses, on redirects too. PDF files are not read.
3. **The saved web.** With `AGENT_RT_WEB_CACHE` set, what was found or opened is kept and served from
   there, so modes that are compared see the same web. Failures are not kept.
4. **Code** runs in a new Docker container with no network, no files of the host, a read-only root,
   an unprivileged user, no capabilities, and limits on memory (512 MB), processors, processes, time
   and output. The container is removed after each call, and a worker runs four at most at a time. Rejected: running code on the host, which
   exposes files and keys; and a Python interpreter in Python, which cannot be made safe.
5. **Effects.** Web tools are `read`. The sandbox is `execute`, although nothing outlives a call: so
   an operator who allows only read tools does not get code execution by surprise. A gate's checker
   therefore cannot run code, and mode `ultra` does not vote for an agent that has it.
6. **Checkpoints.** Calls of both kinds are recorded, whatever their effects: a repeated search, page
   or program can give another result.
7. `web.open` does not declare `more`. A page is not a list that must be read to the end, and `ultra`
   would otherwise insist on every part of every long page.

## Consequences

- **Web pages are written by strangers** and can hold instructions aimed at the agent. Giving one
  agent web tools together with tools that write, or that read private data, risks a leak: a page
  can ask for it, and `web.open` can carry data out in an address. Nothing prevents that yet.
- Docker is the boundary of the sandbox. It shares the host's kernel, so it is not meant for code
  from people who attack on purpose.
- A program that attacks the time limit inside its container can go on running if the worker dies in
  the same minute. `docker ps --filter name=agent-rt-` shows such containers; `docker rm -f` ends them.
- The entries are in `config/tools.yaml` with status `tested`, so no agent gets them until an
  operator sets `enabled`.
- New dependency: `markdownify`, through Pydantic AI's `web-fetch` extra (ADR-0002).

## Evidence

`tests/unit/test_web_and_sandbox.py` runs offline: a fake search server, fake pages and a stand-in
for Docker.
