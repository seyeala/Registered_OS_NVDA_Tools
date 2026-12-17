#!/usr/bin/env bash
# Kill-and-resume demo (same flow as tests/lifecycle/test_kill_resume.py), through the CLI.
# Runs offline: the agent uses a scripted FunctionModel. Run from the repository root.
#
# The agent calls a checkpointed tool three times. Worker 1 is killed during call 2, after
# call 1 has completed; worker 2 recovers the task. It must run call 2 again (it never
# finished) and call 3, but not call 1. Every wait has a deadline; a worker that exits or a
# task that ends in another state stops the demo with FAIL.
set -euo pipefail

work="$(mktemp -d)"
trap 'kill $(jobs -p) 2>/dev/null || true; wait 2>/dev/null; rm -rf "$work"' EXIT

export AGENT_RT_CONFIG="tests/lifecycle/config"
export DBOS_SYSTEM_DATABASE_URL="sqlite:///$work/sys.sqlite"
export COUNTER_FILE="$work/counter.txt"       # one line per step (a step run again adds none)
export COUNTER_EXEC_LOG="$work/executions.txt"  # one line per execution: call number, pid
export COUNTER_SLEEP=2
export PYDANTIC_AI_NO_VERSION_CHECK=1  # stay offline

# Run the interpreter directly so $! is the worker itself, not a wrapper process.
py="$(uv run python -c 'import sys; print(sys.executable)')"
rt() { "$py" -m agent_runtime.cli "$@"; }
field() { "$py" -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"; }

fail() { echo "FAIL: $*" >&2; exit 1; }

lines() { [ -f "$COUNTER_FILE" ] && wc -l < "$COUNTER_FILE" || echo 0; }
# The call numbers worker $1 (a pid) executed, in order, space-separated.
ran() {
  [ -f "$COUNTER_EXEC_LOG" ] || return 0
  awk -v pid="$1" '$2 == pid {printf "%s%s", sep, $1; sep=" "} END {print ""}' "$COUNTER_EXEC_LOG"
}

start_worker() {
  "$py" -m tests.lifecycle.worker_entry > "$work/worker$1.log" 2>&1 &
  worker_pid=$!
  local deadline=$((SECONDS + 60))
  until grep -q "worker ready" "$work/worker$1.log"; do
    if ! kill -0 "$worker_pid" 2>/dev/null; then
      cat "$work/worker$1.log" >&2
      fail "worker $1 exited before it was ready"
    fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      cat "$work/worker$1.log" >&2
      fail "worker $1 not ready after 60 s"
    fi
    sleep 0.2
  done
  echo "worker $1 started (pid $worker_pid)"
}

start_worker 1
first_pid=$worker_pid
task_id="$(rt create --agent test.counter --input go | field task_id)"
[ -n "$task_id" ] || fail "task was not created"
echo "submitted task $task_id"

deadline=$((SECONDS + 60))
until [ "$(lines)" -ge 2 ]; do
  kill -0 "$first_pid" 2>/dev/null || { cat "$work/worker1.log" >&2; fail "worker 1 exited"; }
  [ "$SECONDS" -lt "$deadline" ] || fail "no second tool call after 60 s"
  sleep 0.1
done
kill -9 "$first_pid"; wait "$first_pid" 2>/dev/null || true
kill -0 "$first_pid" 2>/dev/null && fail "worker 1 still alive"
echo "killed worker 1 during tool call 2; status: $(rt status "$task_id" | field state)"

start_worker 2
deadline=$((SECONDS + 120))
while :; do
  status="$(rt status "$task_id")" || true
  state="$(field state <<< "$status")"
  case "$state" in
    completed) break ;;
    failed | cancelled | timed_out | reconciliation_required)
      echo "$status" >&2
      fail "task ended $state" ;;
  esac
  if [ "$SECONDS" -ge "$deadline" ]; then
    echo "$status" >&2
    fail "task not completed after 120 s"
  fi
  sleep 0.5
done

rt result "$task_id"
echo "counter file ($(lines) lines, expected 3):"
cat "$COUNTER_FILE"
echo "worker 1 ran calls: $(ran "$first_pid"); worker 2 ran calls: $(ran "$worker_pid")"
[ "$(lines)" -eq 3 ] || fail "the counter file has $(lines) lines, expected 3"
[ "$(ran "$first_pid")" = "1 2" ] && [ "$(ran "$worker_pid")" = "2 3" ] ||
  fail "expected worker 1 to run calls 1 2 and worker 2 to run calls 2 3"
echo "PASS: resumed after SIGKILL; the interrupted call ran again, no completed call did"
