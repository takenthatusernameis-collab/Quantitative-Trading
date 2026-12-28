#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

test_root="$(mktemp -d)"
trap 'rm -rf "$test_root"' EXIT

export RUNNER_TEMP="$test_root"
export GITHUB_RUN_ID="progress-helper-test"
export GITHUB_RUN_ATTEMPT="1"
WORKFLOW_STARTED_EPOCH="$(date +%s)"
cutoff_epoch=$(( $(date +%s) + 60 ))
SESSION_LIMIT_POLICY=3
agent_index=2
session_attempt=4
sessions_completed=1
failed_sessions=0
persisted_checkpoints=2
last_verified_checkpoint_sha="abc123"

source .github/scripts/kilo-progress.sh

if ! declare -F write_progress >/dev/null; then
  echo "ERROR: write_progress was not defined by the shared helper." >&2
  exit 1
fi

write_progress "smoke-phase" "smoke test detail"

grep -Fq 'phase=smoke-phase' "$KILO_PROGRESS_STATE_FILE"
grep -Fq 'detail=smoke test detail' "$KILO_PROGRESS_STATE_FILE"
grep -Fq 'session_limit=3' "$KILO_PROGRESS_STATE_FILE"
grep -Fq 'session=2' "$KILO_PROGRESS_STATE_FILE"
grep -Fq 'phase=smoke-phase' "$KILO_PROGRESS_LOG"
grep -Fq 'detail=smoke test detail' "$KILO_PROGRESS_LOG"
grep -Fq 'state_written=1' "$KILO_PROGRESS_LOG"

# A state-file failure must not make telemetry fatal or suppress the log record.
KILO_PROGRESS_STATE_FILE="$test_root/missing-directory/state.txt"
write_progress "nonfatal-state-failure" "logging still works" 2>/dev/null
grep -Fq 'phase=nonfatal-state-failure' "$KILO_PROGRESS_LOG"
grep -Fq 'state_written=0' "$KILO_PROGRESS_LOG"

# The controller must treat handoff documentation as control metadata, not
# project progress, alongside the .kilo lifecycle markers.
exclusion_line="$(grep -F '.kilo/TWO_AGENT_ONCE|.kilo/SKIP_NEXT_ROUTINE_KILO' .github/scripts/kilo-controller.sh | head -n1 || true)"
if [ -z "$exclusion_line" ] || ! printf '%s\n' "$exclusion_line" | grep -Fq 'HANDOFF_NEXT_AGENT.md'; then
  echo "ERROR: controller must exclude HANDOFF_NEXT_AGENT.md from project progress" >&2
  exit 1
fi

echo "Kilo progress helper smoke test and non-fatal state-write test: OK"
