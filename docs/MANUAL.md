# Manual: testing Freefall on a Mac with a shared local model

This repo is an unofficial test harness for [Freefall](https://github.com/walidboulanouar/freefall), the open-source
voice and screen computer-use agent. It never changes Freefall's source (pinned at commit `38935eb`).
It has two parts: a **simulator** (synthetic desktop, nothing real is touched) and a **live runner** (real Mac, guarded).

This manual covers the setup used on macOS with a model served over an OpenAI-compatible API on your LAN
(for example Qwen served by Ollama behind a proxy). For loopback Ollama, see the README.

## 1. Requirements

- macOS 14+ on Apple silicon, Python 3.11+, [uv](https://docs.astral.sh/uv/) recommended.
- A **vision-capable** model behind an OpenAI-compatible `/v1/chat/completions` endpoint.
- For live runs: Screen Recording, Accessibility and Input Monitoring for the terminal app that hosts the run.
- Command Line Tools are enough (Freefall.app itself needs full Xcode). The live runner drives Freefall's
  terminal client with a small shim (`ff_live_shim.py`) that adds the app prompt. Voice is not used.

## 2. Setup (about 3 minutes)

```bash
git clone <url-of-this-repo> && cd freefall-qwen
./setup.sh                     # venv, pinned Freefall, model-free self-check
```

Put the connection in one owner-only file (never in the repo):

```bash
mkdir -p ~/.config/ffh && chmod 700 ~/.config/ffh
cat > ~/.config/ffh/endpoint.env <<'EOF'
FFH_LLM_BASE_URL='http://<lan-ip>:<port>/v1'
FFH_LLM_API_KEY='<your key>'
FFH_LLM_MODEL='<model id>'
EOF
chmod 600 ~/.config/ffh/endpoint.env
```

Environment variables of the same names win over the file. Plain `http://` is accepted only for loopback or a literal
private-LAN IP; anything else must be `https://`. The key is never printed, logged or committed.

Every command takes `--shared-endpoint` (or `FFH_ENDPOINT=shared`) to use this model instead of loopback Ollama:

```bash
.venv/bin/python -m freefall_harness preflight --shared-endpoint
```

Preflight checks: endpoint reachable, key accepted, model served, and that the model really **sees an image**
(it is shown a red square and must answer "red"). Fix any `FAIL` before going on.

## 3. Simulator (safe, no permissions needed)

```bash
.venv/bin/python -m freefall_harness oracle                                   # model-free: every scenario is solvable
.venv/bin/python -m freefall_harness run --shared-endpoint --suite basic --repeats 3
.venv/bin/python -m freefall_harness run --shared-endpoint --suite hard --app-client --notes --repeats 3
.venv/bin/python -m freefall_harness report results/<run-dir>
.venv/bin/python -m freefall_harness soak --shared-endpoint --hours 2          # compare harness configs
```

Screenshots are drawn locally and sent to your model endpoint. Nothing real is clicked or typed.

## 4. Live runs on the real Mac

### 4.1 One-time permissions (only you can grant them)

Grant **Screen & System Audio Recording**, **Accessibility** and **Input Monitoring** to the terminal that hosts the run.
Recommended: **Terminal.app**, so your everyday terminal stays open. Quit Terminal.app completely afterwards.

```bash
open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'
open 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'
open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent'
scripts/launch-live.sh check --shared-endpoint     # all four lines must say OK (NOT ARMED is expected)
```

### 4.2 Before you leave it running

- Quit Google Chrome (the runner uses its own throwaway Chrome profile) and close real terminals and unsaved work.
- Keep the Mac awake and unlocked while a run is in progress (for example `caffeinate -dimsu`). Do not use it while it runs.
- Esc twice stops Freefall at once; touching the mouse or keyboard pauses it.

### 4.3 Run

```bash
# attended or unattended; waits for Chrome to close, checks permissions, arms, runs, disarms, cleans up
FFH_CONFIRM_UNATTENDED=yes scripts/unattended-live.sh --shared-endpoint --tasks "spotlight-open-app,chrome-local-page,finder-new-folder"
# or by hand
.venv/bin/python -m freefall_harness live arm --hours 2
scripts/launch-live.sh run --shared-endpoint --mode app --notes --variant think-frames2 --hours 1.5
.venv/bin/python -m freefall_harness live report results/live-*
.venv/bin/python -m freefall_harness live disarm
```

List tasks with `live list`. Leave out any task you do not want with `--tasks` (comma-separated names).

Variants (`--variant`): `base`, `frames2` (two frames per turn), `think` (thinking on), `think-frames2`.
`think-frames2` is slower per task than `frames2`; compare variants on your own setup (see `docs/RESULTS-MAC-SHARED.md`).

### 4.4 Safety model

- Armed and expiring: nothing runs without `~/.ffh-live-armed`; it is re-read before every task. Hard limits: per-task
  timeout, task cap, time budget, stop after N failures in a row (default 2; the unattended script uses 4).
- Freefall's own risk gate stays on. A deterministic policy answers its confirmations: typed commands only inside the
  task's sandbox folder with no dangerous word, loopback URLs only in the throwaway Chrome profile, everything else denied.
- Mail, Slack, Messages, Notes, Outlook and password managers are excluded from screen capture.
- Screenshots are sent to your model endpoint. If that is another machine, they leave this Mac: only use hosts you own.
- Only throwaway files are created (`~/ffh-live-sandbox`); the Finder task trashes only its own throwaway folder, and the shim approves at most `FFH_MAX_TRASH` (default 1) Cmd+Delete presses per run.

### 4.5 Clean up

```bash
scripts/cleanup-live.sh --quit-terminal --close-iterm-test-tabs
```

Disarms, **moves** the sandbox into `results/` (nothing is deleted), quits Terminal.app, and closes non-first iTerm tabs whose
text mentions the harness sandbox (never the first tab of the first window). Review the iTerm tabs it left alone.

## 5. Troubleshooting

| symptom | cause and fix |
|---|---|
| `shared endpoint ... not reachable` | LAN host down, wrong port, VPN, or key rejected. `curl -H "Authorization: Bearer $FFH_LLM_API_KEY" $FFH_LLM_BASE_URL/models` |
| `refusing to run: ... not loopback` | You did not pass `--shared-endpoint`. The guard only allows loopback or exactly the configured host |
| `cleartext http://` error from Freefall | Only raised without `--shared-endpoint`; the flag sets Freefall's own opt-in for a private-LAN IP |
| `[MISSING] Screen Recording` | Grant it to the host terminal, then quit and reopen that terminal |
| empty replies, run ends at once | Model is "thinking" into a reasoning field. Use a non-think variant, or raise `max_tokens` |
| live tasks end `timeout` | Model latency on the LAN host; use fewer concurrent clients or the `frames2` variant |
| TextEdit task fails | TextEdit may be in rich-text mode and save `.rtf` instead of plain text; switch it to plain text |

## 6. What this does not test

Real speech input (tasks are typed text), Freefall.app itself, multiple displays or HiDPI scaling, other macOS versions,
messaging apps (the live runner never touches them; they exist only in the simulator).
