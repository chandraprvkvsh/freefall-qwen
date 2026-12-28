#!/usr/bin/env bash
# Sequential live runs (one screen, one model slot). Usage: scripts/live-campaign.sh <log-prefix> "<args for run>" ["<args>" ...]
set -u
[ "${FFH_CONFIRM_UNATTENDED:-}" = "yes" ] || { echo "This drives your real mouse and keyboard for hours without you watching. Re-run with FFH_CONFIRM_UNATTENDED=yes after reading docs/LIVE-TESTING.md." >&2; exit 2; }
cd "$(dirname "$0")/.."
pref="$1"; shift
i=0
for args in "$@"; do
  i=$((i+1))
  echo "=== campaign step $i: $args ($(date +%H:%M))" >> "results/.$pref.log"
  # shellcheck disable=SC2086
  .venv/bin/python -m freefall_harness live run $args >> "results/.$pref.log" 2>&1 || true
done
echo "=== campaign finished $(date +%H:%M)" >> "results/.$pref.log"
