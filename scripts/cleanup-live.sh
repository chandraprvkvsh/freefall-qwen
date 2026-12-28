#!/usr/bin/env bash
# Tidy up after live runs. Nothing is deleted: the throwaway sandbox is MOVED into results/ (git-ignored).
# Usage: scripts/cleanup-live.sh [--quit-terminal] [--close-iterm-test-tabs]
#   --quit-terminal           quit Terminal.app (use only if you do not use it yourself; the live launcher opens windows there)
#   --close-iterm-test-tabs   close non-first iTerm tabs (idle or not, so check them first) whose screen text mentions the harness sandbox ("ffh"/"sandbox"/"marker").
#                             Never closes the first tab of the first window (the session you are using).
set -u
[ "${FFH_CONFIRM_UNATTENDED:-}" = "yes" ] || { echo "This drives your real mouse and keyboard for hours without you watching. Re-run with FFH_CONFIRM_UNATTENDED=yes after reading docs/LIVE-TESTING.md." >&2; exit 2; }
cd "$(dirname "$0")/.."
.venv/bin/python -m freefall_harness live disarm || true
if [ -d "$HOME/ffh-live-sandbox" ]; then
  mkdir -p results; mv "$HOME/ffh-live-sandbox" "results/sandbox-archive-$(date +%Y%m%d-%H%M%S)" && echo "sandbox archived under results/"
fi
for a in "$@"; do
  case "$a" in
    --quit-terminal) killall Terminal 2>/dev/null && echo "Terminal.app quit" ;;
    --close-iterm-test-tabs)
      osascript <<'OSA' 2>&1 | tail -1
tell application "iTerm2"
  set n to 0
  repeat with wi from (count of windows) to 1 by -1
    set w to item wi of windows
    repeat with ti from (count of tabs of w) to 1 by -1
      set s to current session of (item ti of tabs of w)
      if not (wi is 1 and ti is 1) and (name of s ends with "(-zsh)") then
        set c to contents of s
        if c contains "sandbox" or c contains "ffh" or c contains "marker" then
          close s
          set n to n + 1
        end if
      end if
    end repeat
  end repeat
  return "closed iTerm test tabs: " & n
end tell
OSA
      ;;
  esac
done
echo "cleanup done (Chrome throwaway profiles are closed by the runner; your own apps are not touched)"
