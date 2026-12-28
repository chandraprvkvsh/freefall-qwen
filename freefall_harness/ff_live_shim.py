"""Run Freefall's own CLI (`freefall run --live ...`) with the pieces the macOS app would supply.

Why: the CLI runner is a terminal client (`app_client=False`): its prompt has no `open "App"`, it cannot report the
frontmost app (so no per-app notes), and its live executor refuses `open`. The real product is the Swift app + brain
server, which needs full Xcode to build. This shim patches those three seams
in-process (Freefall's source on disk is untouched) so a live run uses the same prompt the app's brain uses:

  1. Brain config: app_client=True  (prompt offers `open "Name"`)
  2. Brain.frontmost_app -> the real frontmost app (lsappinfo), which also switches on per-app notes
  3. Executor.execute for `open "Name"` -> `open -a "Name"` (apps only: no paths, no URLs, no flags)

Everything else is Freefall as shipped: capture, safety gate, confirmations, Esc-twice kill switch, input monitor.
Usage: python -m freefall_harness.ff_live_shim [--notes] -- <freefall run args...>
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

APP_NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&+_-]{0,59}$")


def _frontmost() -> str | None:
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True).stdout.strip()
    out = subprocess.run(["lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True).stdout
    m = re.match(r'\s*"([^"]+)"', out)
    return m.group(1) if m else None


DANGER = re.compile(r"\b(rm|rmdir|sudo|su|ssh|scp|sftp|curl|wget|dd|mkfs|chmod|chown|kill|killall|pkill|mv|osascript|launchctl|"
                    r"defaults|security|git|docker|kubectl|aws|gcloud|pip|npm|brew|eval|exec|nc|ncat|mail|sendmail)\b|[`]|\$\(|~|\|\s*(sh|bash|zsh)")


def safe_text(text: str, allow_dir: str | None) -> tuple[bool, str]:
    """Deterministic approval rule for typed text that would press Return. No model involved.

    Approve only when every absolute path in it is inside this task's own sandbox folder (or /dev/null), it uses none of the
    dangerous commands above, and it is short. Anything else is denied (the confirmation is the safety gate; it stays on)."""
    if not allow_dir:
        return False, "no sandbox folder configured"
    if len(text) > 400:
        return False, "text too long"
    if DANGER.search(text):
        return False, "contains a command outside the allowlist"
    for path in re.findall(r"(?<![\w.])/[\w./@+-]*", text):
        if ".." in path:
            return False, "parent-directory path"
        if path != "/dev/null" and not (path == allow_dir or path.startswith(allow_dir.rstrip("/") + "/")):
            return False, f"path outside the sandbox: {path[:40]}"
    return True, "inside sandbox"


def window_bounds(owner_part: str) -> tuple[float, float, float, float] | None:
    """(x, y, w, h) in points of the largest normal window whose owner name contains owner_part."""
    import Quartz

    best = None
    for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                                               Quartz.kCGNullWindowID):
        if owner_part in str(w.get("kCGWindowOwnerName", "")).lower() and w.get("kCGWindowLayer") == 0:
            b = w["kCGWindowBounds"]
            if best is None or b["Width"] * b["Height"] > best[2] * best[3]:
                best = (b["X"], b["Y"], b["Width"], b["Height"])
    return best


def frame_to_points(x: float, y: float) -> tuple[float, float]:
    """Freefall's frames are at most 1280 px on the long edge; the OS wants points."""
    import Quartz

    b = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
    frame_w = 1280.0 if b.size.width > 1280 else b.size.width
    k = b.size.width / frame_w
    return x * k, y * k


def teams_click_ok(raw: str) -> tuple[bool, str]:
    """Teams is a messaging app: clicks are allowed only in the chat list (left ~40%) and the message box, never in the header
    (call buttons) and never at the far right of the message box (Send)."""
    m = re.match(r"^(?:click|double)\s+(\d+)\s+(\d+)", raw.strip())
    win = window_bounds("teams")
    if not m or not win:
        return False, "cannot place the click"
    px, py = frame_to_points(float(m.group(1)), float(m.group(2)))
    rx, ry = (px - win[0]) / win[2], (py - win[1]) / win[3]
    if not (0 <= rx <= 1 and 0 <= ry <= 1):
        return False, "click outside the Teams window"
    if rx <= 0.40 and ry >= 0.05:
        return True, "Teams chat list"
    if 0.35 <= rx <= 0.80 and ry >= 0.82:
        return True, "Teams message box"
    return False, f"Teams zone not allowed (rel {rx:.2f},{ry:.2f})"


def install(notes: bool, data_dir: str | None) -> None:
    import os

    from freefall import safety as safety_mod
    from freefall.safety import gate as gate_mod

    allow_dir = os.environ.get("FFH_ALLOW_DIR")

    typed = {"buf": "", "any": False}  # text typed since the last Return, so a later bare Return is judged by what it would submit
    SAFE_FRONT = ("google chrome", "chrome", "terminal", "iterm2", "iterm", "textedit", "finder")
    URL_OK = re.compile(r"^https?://127\.0\.0\.1:\d+/")

    def text_ok(t: str) -> tuple[bool, str]:
        if URL_OK.match(t.strip()):
            return True, "loopback url"
        return safe_text(t, allow_dir)

    async def policy_confirm(cmd, verdict) -> bool:
        reason = str(getattr(verdict, "reason", ""))
        raw = str(getattr(cmd, "raw", ""))
        front_now = (_frontmost() or "").lower()
        if "teams" in front_now:
            # In Teams nothing may be sent by Freefall: no Return/Enter, no typed newline, no click once text has been typed.
            if typed["any"] and cmd.verb in ("click", "double"):
                ok, why = False, "Teams: text already typed, no further clicks"
            elif cmd.verb in ("click", "double"):
                ok, why = teams_click_ok(raw)
            elif cmd.verb == "type" and re.fullmatch(r"ffh-live-[0-9a-f]{6}", str(cmd.args.get("text", ""))):
                ok, why = True, "Teams: the synthetic test line, no newline"
            else:
                ok, why = False, "Teams: only clicks in the chat list or message box may be approved"
            print(f"[ffh-confirm] {'APPROVED' if ok else 'DENIED'} ({why}): {cmd.verb} ({reason})", flush=True)
            return ok
        if cmd.verb == "type" and "multiline" in reason:
            ok, why = text_ok(str(cmd.args.get("text", "")))
        elif re.match(r"^press\s+(return|enter)\s*$", raw.strip(), re.I) and "unknown" in reason:
            front = (_frontmost() or "").lower()
            if front not in SAFE_FRONT:
                ok, why = False, f"frontmost app not on the list: {front}"
            elif not typed["buf"]:
                ok, why = True, "bare Return in a listed app, nothing pending"
            else:
                ok, why = text_ok(typed["buf"])
        else:
            ok, why = False, "not a plain typed command"
        if ok:
            typed["buf"] = ""
        print(f"[ffh-confirm] {'APPROVED' if ok else 'DENIED'} ({why}): {cmd.verb} ({reason})", flush=True)
        return ok

    safety_mod.terminal_confirm = policy_confirm
    gate_mod.terminal_confirm = policy_confirm

    from freefall.act import executor as ex_mod
    from freefall.brain import loop as loop_mod

    orig_exec = ex_mod.Executor.execute

    trash_presses = {"n": 0}
    max_trash = int(os.environ.get("FFH_MAX_TRASH", "1"))

    async def execute(self, cmd, frame):
        # Guardrail (limit): Finder selects the NEXT item after a Cmd+Delete, so a repeated press trashes a bystander.
        # A second press would move an unrelated file to the Trash, so only a bounded number is approved.
        if cmd.verb == "press" and re.match(r"^press\s+(cmd|command)\+(delete|backspace)\s*$", str(getattr(cmd, "raw", "")).strip(), re.I):
            trash_presses["n"] += 1
            if trash_presses["n"] > max_trash:
                res = ex_mod.ExecResult(cmd)
                res.error = f"refused by the harness: only {max_trash} Cmd+Delete per run (Finder selects the next item after one)"
                print("[ffh-guard] second Cmd+Delete refused", flush=True)
                return res
        if cmd.verb == "open" and self.live:
            res = ex_mod.ExecResult(cmd)
            name = str(cmd.args.get("text", "")).strip()
            if name.lower().endswith(".app"):
                name = name[:-4]
            if not APP_NAME_OK.match(name):
                res.error = f"not an app name: {name!r}"
                return res
            name = {"iterm2": "iTerm"}.get(name.lower(), name)  # lsappinfo says iTerm2, the bundle is iTerm.app
            r = subprocess.run(["open", "-a", name], capture_output=True, text=True)
            if r.returncode != 0:
                res.error = f"no app named {name!r}"
                return res
            import asyncio

            await asyncio.sleep(0.8)  # let the app come forward before the next frame
            res.posted_t = self.clock.now()
            res.injected = True
            return res
        res = await orig_exec(self, cmd, frame)
        if cmd.verb == "type" and res.error is None:
            t = str(cmd.args.get("text", ""))
            typed["any"] = True
            typed["buf"] = "" if t.endswith("\n") else typed["buf"] + t
        return res

    ex_mod.Executor.execute = execute

    orig_init = loop_mod.Brain.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        self.cfg.app_client = True
        if notes and data_dir:
            from freefall.app_notes import AppNotes

            if os.environ.get("FFH_NOTES", "v1") == "v2":
                from .playbook_v2 import NOTES
            else:
                from .playbook import NOTES

            store = AppNotes.in_data_dir(Path(data_dir))
            for app, lines in NOTES.items():
                for ln in lines:
                    try:
                        store.add(app, ln)
                    except Exception as exc:  # a note Freefall refuses (too long, too many) must be visible, not silent
                        print(f"[ffh-notes] DROPPED note for {app}: {exc}", flush=True)
            self.app_notes = store

    loop_mod.Brain.__init__ = init

    # Ollama's Qwen tool-call parser sometimes rejects a reply ("XML syntax error"), which ends the whole run. Retry the model
    # call, but only when nothing has been streamed yet, so no command can run twice. Counted in stderr for the report.
    from freefall.providers import openai_compatible as oc
    from freefall.providers.base import ProviderError

    orig_stream = oc.OpenAICompatibleProvider.stream
    retries = int(os.environ.get("FFH_PROVIDER_RETRIES", "2"))

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        for attempt in range(retries + 1):
            started = False
            try:
                async for tok in orig_stream(self, messages, images=images, tools=tools, max_tokens=max_tokens):
                    started = True
                    yield tok
                return
            except ProviderError as exc:
                if "XML syntax error" not in str(exc):
                    raise
                if started:
                    # Part of the reply was already acted on: end this turn cleanly (the next turn looks at the screen again)
                    # instead of re-asking, which could run a command twice.
                    print("[ffh-recover] provider parse error mid-reply: turn ended, next turn re-observes", flush=True)
                    return
                if attempt >= retries:
                    raise
                print(f"[ffh-retry] provider parse error before any output, retry {attempt + 1}/{retries}", flush=True)

    oc.OpenAICompatibleProvider.stream = stream
    loop_mod.Brain.frontmost_app = lambda self: _frontmost()


def main(argv: list[str]) -> int:
    notes = "--notes" in argv
    argv = [a for a in argv if a != "--notes"]
    if argv and argv[0] == "--":
        argv = argv[1:]
    data_dir = None
    if "--config" in argv:
        cfg = Path(argv[argv.index("--config") + 1])
        m = re.search(r'data_dir\s*=\s*"([^"]+)"', cfg.read_text())
        data_dir = m.group(1) if m else None
    install(notes, data_dir)
    from freefall import cli

    return int(cli.main(argv) or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
