#!/usr/bin/env bash
# Kill-and-resume demo (same flow as tests/lifecycle/test_kill_resume.py), through the CLI.
# Runs offline: the agent uses a scripted FunctionModel. Run from the repository root.
set -euo pipefail

work="$(mktemp -d)"
trap 'kill $(jobs -p) 2>/dev/null || true; wait 2>/dev/null; rm -rf "$work"' EXIT

export AGENT_RT_CONFIG="tests/lifecycle/config"
export DBOS_SYSTEM_DATABASE_URL="sqlite:///$work/sys.sqlite"
export COUNTER_FILE="$work/counter.txt"
export COUNTER_SLEEP=2
export PYDANTIC_AI_NO_VERSION_CHECK=1  # stay offline

# Run the interpreter directly so $! is the worker itself, not a wrapper process.
py="$(uv run python -c 'import sys; print(sys.executable)')"
rt() { "$py" -m agent_runtime.cli "$@"; }
state() { rt status "$1" | "$py" -c 'import json,sys; print(json.load(sys.stdin)["state"])'; }

lines() { [ -f "$COUNTER_FILE" ] && wc -l < "$COUNTER_FILE" || echo 0; }

start_worker() {
  "$py" -m tests.lifecycle.worker_entry > "$work/worker$1.log" 2>&1 &
  worker_pid=$!
  until grep -q "worker ready" "$work/worker$1.log"; do sleep 0.2; done
  echo "worker $1 started (pid $worker_pid)"
}

start_worker 1
task_id="$(rt create --agent test.counter --input go | "$py" -c 'import json,sys; print(json.load(sys.stdin)["task_id"])')"
echo "submitted task $task_id"

until [ "$(lines)" -ge 1 ]; do sleep 0.1; done
kill -9 "$worker_pid"; wait "$worker_pid" 2>/dev/null || true
kill -0 "$worker_pid" 2>/dev/null && { echo "worker 1 still alive"; exit 1; }
echo "killed worker 1 during tool call 1; status: $(state "$task_id")"

start_worker 2
until [ "$(state "$task_id")" = completed ]; do sleep 0.5; done

rt result "$task_id"
echo "counter file ($(lines) lines, expected 3):"
cat "$COUNTER_FILE"
[ "$(lines)" -eq 3 ] && echo "PASS: resumed after SIGKILL, no step ran twice"
