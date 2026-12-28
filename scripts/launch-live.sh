#!/usr/bin/env bash
# Run a live command under Terminal.app (a different macOS permission identity from other terminals), so granting
# Terminal.app the permissions does not require closing your other terminal sessions.
# Usage: scripts/launch-live.sh check | run [live-run flags]
# Output is tee'd to results/live-launch-<ts>.log. Terminal.app needs the 4 permissions (see docs/LIVE-TESTING.md).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$REPO/results"
TS="$(date +%Y%m%d-%H%M%S)"
LOG="$REPO/results/live-launch-$TS.log"
CMDFILE="$(mktemp "$REPO/results/.launch-XXXXXX").command"
{
  echo '#!/bin/zsh'
  echo "cd '$REPO' || exit 1"
  printf "'%s/.venv/bin/python' -m freefall_harness live" "$REPO"
  for a in "$@"; do printf " %q" "$a"; done
  echo " 2>&1 | tee '$LOG'"
  echo "echo; echo '[launch-live] finished; this window can be closed'"
} > "$CMDFILE"
chmod +x "$CMDFILE"
open -a Terminal "$CMDFILE"
echo "launched in Terminal.app; log: $LOG"
