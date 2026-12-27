# ADR-0018: Pictures, video and sound, and single tools of an MCP server

**Status:** Proposed
**Date:** 2026-12-26

## Context

An operator's machine has programs that are worth more to an agent than another way to read text:
Blender behind a small service that queues its jobs, ffmpeg, and an agent workbench whose MCP server
has 170 tools, of which one says what works right now. Two things stood in the way. Both programs run
what they are told: a scene script is any Python program, and ffmpeg follows playlists to other files
and addresses. And an MCP entry gives an agent every tool of its server.

## Decision

1. **Media tools** (`tools/media.py`, `kind: python`): `media_info`, `media_convert`, `render_scene`,
   `render_blend`, `check_picture`, `picture_views`, `render_result`. An agent names files inside `$AGENT_RT_MEDIA_ROOT` and nothing else,
   by plain names; no file is replaced. It cannot pass an option to a program. ffmpeg may take a file
   only for one of a list of formats, without playlists, and may open only files.
2. **A scene is data.** `render_scene` takes shapes, colours, light and a camera, checks them, and has
   Blender build them with our own script. An agent gets no way to run a script in Blender: that would
   be the operator's full access to the machine. The service opens .blend files with their scripts
   switched off; this runtime relies on that.
3. **Jobs, not waiting.** A render returns a job id at once and `render_result` fetches it, so a slow
   render does not hold a step. A render has a key made from its run and call, so a recovered task does
   not render twice.
4. **Feedback by measurement.** `check_picture` returns what the graphics service measures: how much of
   each object is in the picture, hidden or filling it, the light, and a video's black, frozen and jumping
   frames. Things in a scene have names, so a warning says which one is cut off. `render_scene`
   itself warns of text that the camera sees from behind. `picture_views` shows the
   scene from four sides for someone who can see.
5. **`only` on an MCP entry** (a contract change) names the tools of the server that agents get. A name
   the server does not have is a configuration error. A stdio server's command may come from the
   environment variable in `endpoint_env`, because it can hold the operator's paths. The model sees such
   a tool with `_` for every sign that model endpoints refuse: NVIDIA's rejects a request that offers a
   tool with a dot in its name. A server offered whole keeps its names.

All are off in `config/` until an operator enables them.

## Consequences

- The media folder is the boundary for what an agent names, not a sandbox: ffmpeg and Blender run as the
  worker's user, and a flaw in how they read a file is a flaw here. Put only files you trust there, or
  run the worker as a user with few rights.
- A scene has simple shapes and text only. Models, textures and motion other than a circling camera
  need a .blend file from the operator.
- An agent gets measurements and file names back, not the picture. The checks find what is out of view,
  hidden or badly lit; they do not find objects that run into each other, garbled shapes, or a picture
  that is not what was asked for.
- `only` hides tools from the agent; the server still starts whole and must be trusted.
