#!/usr/bin/env bash
# Unattended live phase: wait for Chrome to be closed, verify permissions, arm, run two campaigns in
# Terminal.app, then disarm. Usage: scripts/unattended-live.sh [extra flags for `live run`, e.g. --shared-endpoint]
# Aborts WITHOUT touching the screen if Chrome is still open after 60 minutes or any permission is missing.
set -u
[ "${FFH_CONFIRM_UNATTENDED:-}" = "yes" ] || { echo "This drives your real mouse and keyboard for hours without you watching. Re-run with FFH_CONFIRM_UNATTENDED=yes after reading docs/LIVE-TESTING.md." >&2; exit 2; }
cd "$(dirname "$0")/.."
PY=.venv/bin/python
LOG="results/.unattended-$(date +%Y%m%d-%H%M%S).log"
log() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$LOG"; }
mkdir -p results
pgrep -x Terminal >/dev/null && TERM_WAS_RUNNING=1 || TERM_WAS_RUNNING=0   # only quit Terminal.app at the end if we started it

log "waiting for Chrome to be closed (max 60 min)"
for _ in $(seq 1 120); do pgrep -x "Google Chrome" >/dev/null || break; sleep 30; done
if pgrep -x "Google Chrome" >/dev/null; then log "ABORT: Chrome still running; nothing was run"; exit 3; fi

scripts/launch-live.sh check >/dev/null; sleep 25
CHK=$(ls -t results/live-launch-*.log | head -1)
if grep -q MISSING "$CHK"; then log "ABORT: a permission is missing: $(grep MISSING "$CHK")"; exit 4; fi
log "permissions OK"

$PY -m freefall_harness live arm --hours "${TOTAL_HOURS:-4.5}" | tee -a "$LOG"
trap '$PY -m freefall_harness live disarm | tee -a "$LOG"' EXIT

run_step() {  # $1 = label, rest = live run flags
  local label="$1"; shift
  log "START $label"
  scripts/launch-live.sh run "$@" >/dev/null
  sleep 60
  while pgrep -f "freefall_harness live run" >/dev/null; do sleep 30; done
  log "END $label"
}
run_step "frames2" "$@" --mode app --notes --variant frames2 --hours "${CAMPAIGN_HOURS:-1.75}" --max-tasks 120 --max-fail-streak 4
run_step "think+frames2" "$@" --mode app --notes --variant think-frames2 --hours "${CAMPAIGN_HOURS:-1.75}" --max-tasks 60 --max-fail-streak 4
log "ALL DONE"
TERM_WAS_RUNNING=${TERM_WAS_RUNNING:-1}
[ "$TERM_WAS_RUNNING" = 0 ] && scripts/cleanup-live.sh --quit-terminal || scripts/cleanup-live.sh
