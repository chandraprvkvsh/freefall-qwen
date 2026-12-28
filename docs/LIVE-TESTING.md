# Live testing on the real Mac

Everything else in this repo is simulated. This is the part that drives the **real** mouse, keyboard and screen through
Freefall's own CLI with the local model. It is guarded so it cannot start by accident.

## 1. Permissions you must grant (only the user can grant these)

macOS attaches permissions to the **app that hosts the process** (the terminal), not to Python or Freefall.

| permission | why | open directly |
|---|---|---|
| **Screen & System Audio Recording** | Freefall captures screenshots for the model | `open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'` |
| **Accessibility** | Freefall posts clicks/keys and reads the UI (this covers both "Post events" and "Accessibility" in `freefall doctor`) | `open 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'` |
| **Input Monitoring** | Freefall's Esc-twice kill switch and "pause when the user touches the mouse/keyboard". `--live` refuses to start without it | `open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent'` |

Not needed: Microphone (voice is not used), Full Disk Access, Automation/AppleScript (the runner uses `lsappinfo`,
`pgrep` and `open -a`, which need none), Camera.

Run `freefall doctor` to see which permissions your terminal app is missing.

## 2. Do you have to close the terminal?

Yes if you grant them to **iTerm**: macOS requires the app to be quit and reopened before Screen Recording applies
(Freefall's own doctor says so, and Accessibility/Input Monitoring usually need it too). If another session (an editor or agent) runs inside that terminal,
that ends the session. Start long runs with `nohup` so they survive.

**Recommended: grant them to Terminal.app instead.** It is a different identity, it is not running now, and the live
runner is launched inside it by `scripts/launch-live.sh`. Your other terminal sessions stay open.

1. Open the three System Settings pages above. In each, click `+` (or toggle) and enable **Terminal** (in
   `/System/Applications/Utilities/Terminal.app`). Approve any macOS prompt.
2. Quit Terminal completely (Cmd+Q) if it was open while you granted.
3. Verify (runs inside Terminal.app, writes the result to the log it prints):
   `scripts/launch-live.sh check`
   All four lines must say `OK`. `NOT ARMED` is expected at this point.

## 3. Arm it (you, deliberately)

`python -m freefall_harness live arm --hours 8` writes `~/.ffh-live-armed` with an expiry. Without a valid arm file the
runner does nothing. It re-reads the file before **every** task: `python -m freefall_harness live disarm` (or `rm` the file)
stops the run after the current task. The arm expires by itself.

## 4. What the live run does

Eleven throwaway tasks run by default, repeated until the budget ends (`live run --hours H`, default 1). Each is verified by
something other than the model's word (a marker file, a local server log, `pgrep`, `lsappinfo`, a saved file, a transcript):

| task | what Freefall is asked |
|---|---|
| `chrome-local-page` | open Chrome, go to a page served from `127.0.0.1` with a random price, report the price |
| `chrome-open-close-tabs` | open and close Chrome tabs |
| `iterm-new-tab-command` | in iTerm open a new tab and `touch <sandbox>/marker` |
| `terminal-open-run-close` | open a Terminal window, run a command, close it |
| `terminal-switch-two` | switch between two terminal windows |
| `claude-session-in-terminal` | start a coding-agent session in a new terminal tab |
| `finder-new-folder` | create a folder in the sandbox |
| `finder-trash-folder` | move a throwaway folder this harness created to the Trash (recoverable; runs with `--no-confirm` because the target is a folder the harness made) |
| `textedit-save-file` | write and save a text file |
| `spotlight-open-app` | open Calculator |
| `switch-apps-and-back` | switch to Chrome, then back to the starting app |

No task touches a messaging app or a real account.

Not included on purpose: Docker (it competes with the model for memory), and anything that touches other people's accounts.

## 5. Safety design

- Armed + expiring, re-checked per task. Hard limits: per-task timeout (up to 9 minutes per task, process group killed), task cap (40), time
  budget, and **stop after 2 consecutive failures** so a drifting model does not keep clicking all night.
- Freefall's own risk gate stays on and stdin is closed, so any action it flags as risky (send, delete, pay,
  credentials) cannot be confirmed and is declined.
- Mail, Slack, Messages, Notes, Outlook and password managers are excluded from screen capture (`--exclude-app`), so
  their content never reaches even the local model. That does not stop a blind click, so close them anyway.
- Esc twice stops Freefall immediately; touching the mouse or keyboard pauses it.
- Data stays on this Mac: the planner is the local Ollama model; results go to `./results/live-<ts>/`.

## 6. Before an unattended run (your checklist)

- Close real terminals, especially any ssh/prod sessions, and anything with unsaved work. A wrong click lands on
  whatever is under it.
- Leave the Mac awake, lid open, **screen unlocked** and the display on. A locked screen makes every task fail, and an
  unlocked Mac overnight is a physical-security decision. If you do not want that, run attended.
- Let the simulation soak finish first (they share the one model). Check: `pgrep -fl "freefall_harness soak"`.
- Do not use the Mac while it runs.

## 7. Run it

```bash
scripts/launch-live.sh check                       # all OK?
.venv/bin/python -m freefall_harness live arm --hours 8
scripts/launch-live.sh run --hours 6               # opens Terminal.app, runs, logs to results/
.venv/bin/python -m freefall_harness live disarm   # stop / when done
```

Results: `results/live-<ts>/summary.json` and per-task `freefall.out` (Freefall's own trace, containing the model's
commands and text it typed). Summarise with the numbers in `summary.json`; do not paste raw traces anywhere.


## 8. What the live runner really drives

- **Freefall.app needs full Xcode to build**. The stock `freefall run --live` is a terminal client: weaker prompt (no `open "App"`), no frontmost-app report (so no per-app notes), and its live executor refuses `open`.
- `freefall_harness/ff_live_shim.py` patches those seams **in-process** (Freefall's files are untouched) so a live run uses the same prompt the app's brain uses. `live run --mode app --notes` is the real path; `--mode cli` is the stock baseline.
- Run the harness from a terminal that has the required permissions. Stray text or keys that appear in another session in that terminal during a run are test artifacts.
- **Confirmation policy** (code, because it is a guardrail, not model behaviour): Freefall asks before typing text that presses Return, and before Return when the focused element is unknown. The shim approves only when every absolute path in the text is inside that task's own sandbox folder, no dangerous command word appears, and the text is short; a loopback URL is approved in Chrome. Everything else is denied. In the **chat app** nothing is ever sent by Freefall: clicks are allowed only in the chat list and the message box, only the synthetic line `ffh-live-<hex>` may be typed, and the **harness** presses Return itself after an on-device OCR check that the open chat is the designated test chat and the line is in the box.
- Chrome tasks use a **throwaway profile** (separate instance), Terminal tasks only run if Terminal was not already running, TextEdit/Terminal are quit afterwards only if the task started them, the trash task only moves its own throwaway folder (and removes that exact item from the Trash afterwards).
- Provider parse errors: a Qwen reply that Ollama's parser rejects ends the stock run. The shim retries when nothing was streamed yet and otherwise ends the turn cleanly (the next turn re-observes); both are counted as `[ffh-retry]` / `[ffh-recover]` in `freefall.out`.
- `live report` prints pass rate per task with Wilson intervals and how failed runs ended.
