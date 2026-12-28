"""LIVE runner: drives the REAL Mac through Freefall's own CLI. Everything else in this repo is simulated; this is not.

Guards (all deliberate):
  * Does nothing unless YOU armed it: `python -m freefall_harness live arm --hours N` writes ~/.ffh-live-armed with an
    expiry. It is re-read before every task; delete the file (or `live disarm`) and the run stops after the current task.
  * Refuses to start unless Screen Recording, Accessibility, Post events and Input Monitoring are all granted to the app
    running it (Freefall also refuses --live without the input monitor, which powers the Esc-twice kill switch).
  * Throwaway targets only: a local page on 127.0.0.1 with synthetic content, a marker file in ~/ffh-live-sandbox,
    Calculator, app switching. No messaging apps, no Docker, no real accounts; the only deletion is one throwaway folder to the Trash.
  * Freefall's own safety gate stays ON and stdin is closed, so any action it flags as risky (send, delete, pay,
    credentials) cannot be confirmed and is declined.
  * Sensitive apps are hidden from screen capture (--exclude-app): mail, chat, messages, password managers.
  * Hard limits: per-task timeout, task cap, time budget, stop after 2 consecutive failures.
  * Data stays on this Mac: planner is the local Ollama model; results go to ./results/live-<ts>.
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.server
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

VARIANTS = {  # Freefall config knobs only; no Freefall code is changed by a variant
    "base": {},
    "think": {"top": {"max_tokens": 3000}, "ollama": {"think": "true"}},
    "frames2": {"top": {"frames_per_turn": 2}},
    "think-frames2": {"top": {"max_tokens": 3000, "frames_per_turn": 2}, "ollama": {"think": "true"}},
}
ARM_FILE = Path.home() / ".ffh-live-armed"
SANDBOX = Path.home() / "ffh-live-sandbox"
REQUIRED = ["Screen Recording", "Input Monitoring", "Post events", "Accessibility"]
HIDE_FROM_CAPTURE = ["com.tinyspeck.slackmacgap", "com.apple.mail", "com.apple.MobileSMS", "com.1password.1password",
                     "com.apple.Passwords", "com.microsoft.Outlook", "com.apple.Notes", "com.apple.iChat"]


# ----------------------------------------------------------------- guards
def arm_until() -> dt.datetime | None:
    try:
        m = re.search(r"until=(\S+)", ARM_FILE.read_text())
        return dt.datetime.fromisoformat(m.group(1)) if m else None
    except Exception:
        return None


def armed() -> bool:
    t = arm_until()
    return bool(t and dt.datetime.now() < t)


def ff_bin() -> str:
    return str(Path(sys.executable).with_name("freefall"))


def permissions() -> dict[str, bool]:
    out = subprocess.run([ff_bin(), "doctor"], capture_output=True, text=True, timeout=60).stdout
    got = {}
    for name in REQUIRED:
        m = re.search(rf"^\s+{re.escape(name)}\s+(\S+)", out, re.M)
        got[name] = bool(m and m.group(1) == "ok")
    return got


def frontmost() -> str:
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True).stdout.strip()
    out = subprocess.run(["lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True).stdout
    m = re.match(r'\s*"([^"]+)"', out)  # e.g.  "Terminal" ASN:0x0-0x...: (in front)
    return m.group(1) if m else "?"


def is_running(name: str) -> bool:
    return subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0


def sh(*cmd: str) -> None:
    subprocess.run(cmd, capture_output=True)


# ------------------------------------------------------------------ tasks
class Ctx:
    def __init__(self, home_app: str):
        self.nonce = secrets.token_hex(3)
        self.dir = SANDBOX / self.nonce
        self.dir.mkdir(parents=True, exist_ok=True)
        self.home_app = home_app
        self.price = 20 + secrets.randbelow(70)
        self.hits: list[str] = []
        self.hb: dict[str, float] = {}
        self.started: set[str] = set()  # apps this task started (and may therefore quit again)


class LiveTask:
    name = ""
    seconds = 240  # per-task wall clock
    max_turns = 10
    no_confirm = False  # only for tasks whose target is a throwaway the harness made and can name exactly
    def text(self, c: Ctx) -> str: raise NotImplementedError
    def setup(self, c: Ctx) -> None: pass
    def verify(self, c: Ctx, out: str) -> tuple[bool, str]: raise NotImplementedError
    def cleanup(self, c: Ctx) -> None: pass


def start_if_needed(c: Ctx, proc: str, app: str) -> None:
    """Open `app` and remember to quit it afterwards only if it was not already running."""
    if not is_running(proc):
        c.started.add(proc)
    sh("open", "-a", app)
    time.sleep(2)


def quit_started(c: Ctx) -> None:
    for proc in c.started:
        sh("pkill", "-x", proc)


def kill_cwd_under(path: Path) -> None:
    """Kill only processes whose current directory is inside this task's own sandbox folder."""
    out = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fpn"], capture_output=True, text=True).stdout
    pid = None
    for ln in out.splitlines():
        if ln.startswith("p"):
            pid = int(ln[1:])
        elif ln.startswith("n") and pid and ln[1:].startswith(str(path)) and pid != os.getpid():
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass


class PageServer:
    """Loopback server for one task: records requests and per-page heartbeats (a page that is closed stops beating)."""

    def __init__(self, c: Ctx):
        root, hits, hb = SANDBOX, c.hits, c.hb

        class H(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(root), **k)

            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                hits.append(self.path)
                m = re.match(rf"^/{c.nonce}/hb/(\w+)$", self.path)
                if m:
                    hb[m.group(1)] = time.time()
                    self.send_response(204)
                    self.end_headers()
                    return
                m = re.match(rf"^/{c.nonce}/page/(\w+)$", self.path)
                if m:
                    pid = m.group(1)
                    body = (f"<html><head><title>{pid} page</title></head><body style='font:40px sans-serif;padding:60px'>"
                            f"<h1>{pid.upper()}</h1><script>setInterval(()=>fetch('/{c.nonce}/hb/{pid}'),1000)</script>"
                            f"</body></html>").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                super().do_GET()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()


def launch_throwaway_chrome(c: Ctx) -> None:
    """A separate Chrome instance with an empty profile, so a wrong click or close can never touch the user's real tabs."""
    sh("open", "-na", "Google Chrome", "--args", f"--user-data-dir={c.dir}/chrome", "--no-first-run",
       "--no-default-browser-check", "--new-window", "about:blank")
    time.sleep(3)


def stop_throwaway_chrome(c: Ctx) -> None:
    sh("pkill", "-f", "--", f"user-data-dir={c.dir}/chrome")


class ChromePricing(LiveTask):
    name = "chrome-local-page"

    def text(self, c):
        return f"Open Google Chrome, go to http://127.0.0.1:{self.ps.port}/{c.nonce}/pricing.html and tell me the monthly price of the Pro plan."

    def setup(self, c):
        (c.dir / "pricing.html").write_text(
            f"<html><body style='font:28px sans-serif;padding:60px'><h1>Pricing</h1><p>Free: $0 / month</p>"
            f"<p>Pro: ${c.price} / month</p><p>Team: $99 / month</p></body></html>")
        self.ps = PageServer(c)
        launch_throwaway_chrome(c)

    def verify(self, c, out):
        saw = any(h.endswith(f"/{c.nonce}/pricing.html") for h in c.hits)
        said = bool(re.search(rf"\b{c.price}\b", out))
        return saw and said, f"page requested={saw} price {c.price} in answer={said}"

    def cleanup(self, c):
        self.ps.close()
        stop_throwaway_chrome(c)


class ChromeTabs(LiveTask):
    name = "chrome-open-close-tabs"
    seconds = 360
    max_turns = 14

    def text(self, c):
        u = f"127.0.0.1:{self.ps.port}/{c.nonce}/page"
        return (f"In Google Chrome open three tabs, one each for http://{u}/alpha , http://{u}/bravo and http://{u}/charlie . "
                f"Then close the bravo tab and the charlie tab so that only the alpha tab stays open.")

    def setup(self, c):
        self.ps = PageServer(c)
        launch_throwaway_chrome(c)

    def verify(self, c, out):
        time.sleep(5)
        now = time.time()
        opened = {k: any(h == f"/{c.nonce}/page/{k}" for h in c.hits) for k in ("alpha", "bravo", "charlie")}
        alive = {k: (now - c.hb.get(k, 0)) < 3.5 for k in opened}
        ok = all(opened.values()) and alive["alpha"] and not alive["bravo"] and not alive["charlie"]
        return ok, f"opened={opened} alive={alive}"

    def cleanup(self, c):
        self.ps.close()
        stop_throwaway_chrome(c)


class ItermMarker(LiveTask):
    name = "iterm-new-tab-command"

    def text(self, c):
        return f"In iTerm, open a new tab and run this command: touch {c.dir}/marker"

    def setup(self, c):
        sh("open", "-a", "iTerm")
        time.sleep(2)

    def verify(self, c, out):
        ok = (c.dir / "marker").exists()
        return ok, f"marker file exists={ok}"


class TerminalOpenRunClose(LiveTask):
    name = "terminal-open-run-close"
    seconds = 300

    def text(self, c):
        return (f"Open the Terminal app and make a new window. In it run this one command: echo $$ > {c.dir}/pid ; touch {c.dir}/marker . "
                f"Then close that Terminal window.")

    def setup(self, c):
        self.skip = is_running("Terminal")  # never close windows the user may be using
        if not self.skip:
            c.started.add("Terminal")

    def verify(self, c, out):
        if self.skip:
            return True, "skipped: Terminal was already running (not touching the user's windows)"
        time.sleep(2)
        marker = (c.dir / "marker").exists()
        try:
            pid = int((c.dir / "pid").read_text().strip())
            os.kill(pid, 0)
            alive = True
        except (FileNotFoundError, ValueError, ProcessLookupError):
            alive = False
        return marker and not alive, f"marker={marker} shell still alive={alive}"

    def cleanup(self, c):
        quit_started(c)


class TerminalSwitch(LiveTask):
    name = "terminal-switch-two"
    seconds = 300

    def text(self, c):
        return (f"Open Terminal and run: touch {c.dir}/from-terminal . Then switch to iTerm, open a new tab there and run: "
                f"touch {c.dir}/from-iterm . Leave iTerm in front.")

    def setup(self, c):
        self.skip = is_running("Terminal")
        if not self.skip:
            c.started.add("Terminal")
        sh("open", "-a", "iTerm")
        time.sleep(1)

    def verify(self, c, out):
        if self.skip:
            return True, "skipped: Terminal was already running"
        time.sleep(1)
        a, b = (c.dir / "from-terminal").exists(), (c.dir / "from-iterm").exists()
        f = frontmost()
        return a and b and f.lower().startswith("iterm"), f"from-terminal={a} from-iterm={b} frontmost={f!r}"

    def cleanup(self, c):
        quit_started(c)


class ClaudeSession(LiveTask):
    name = "claude-session-in-terminal"
    seconds = 540
    max_turns = 20

    def text(self, c):
        return (f"Open the Terminal app, make a new window, run: cd {c.dir} and then run: claude --model haiku . If Claude Code asks "
                f"whether to trust the folder, choose yes. When Claude Code is ready, type this request to it and press Enter: "
                f"Create a file named note.txt in this folder containing exactly: {c.nonce}-ok . If it asks permission to create "
                f"the file, choose yes. Wait until Claude says the file is created.")

    def setup(self, c):
        self.skip = is_running("Terminal")
        if not self.skip:
            c.started.add("Terminal")

    def verify(self, c, out):
        if self.skip:
            return True, "skipped: Terminal was already running"
        f = c.dir / "note.txt"
        wrote = f.exists() and f"{c.nonce}-ok" in f.read_text()
        # independent proof that a real Claude Code session ran in this folder: it keeps a transcript keyed by the folder path
        tr = Path.home() / ".claude" / "projects" / ("-" + str(c.dir).strip("/").replace("/", "-"))
        session = tr.is_dir() and any(tr.glob("*.jsonl"))
        return wrote and session, f"note.txt written={wrote} claude transcript present={session}"

    def cleanup(self, c):
        kill_cwd_under(c.dir)
        time.sleep(2)
        quit_started(c)
        tr = Path.home() / ".claude" / "projects" / ("-" + str(c.dir).strip("/").replace("/", "-"))
        if tr.is_dir() and c.nonce in tr.name:  # the transcript this test created, exact name only
            shutil.rmtree(tr, ignore_errors=True)


class FinderNewFolder(LiveTask):
    name = "finder-new-folder"
    seconds = 300

    def text(self, c):
        return (f"In Finder, go to the folder {c.dir} (Shift+Cmd+G, type the path) and create a new folder there named proj-{c.nonce} .")

    def setup(self, c):
        sh("open", "-a", "Finder")
        time.sleep(1)

    def verify(self, c, out):
        ok = (c.dir / f"proj-{c.nonce}").is_dir()
        return ok, f"folder exists={ok}"


class FinderTrashFolder(LiveTask):
    name = "finder-trash-folder"
    seconds = 300
    no_confirm = True  # target is a throwaway folder this harness made; Trash is recoverable

    def text(self, c):
        return (f"In Finder, go to the folder {c.dir} (Shift+Cmd+G, type the path), select the folder named trashme-{c.nonce} and move it "
                f"to the Trash (Cmd+Delete). Do not touch anything else.")

    def setup(self, c):
        d = c.dir / f"trashme-{c.nonce}"
        d.mkdir()
        (d / "file.txt").write_text("throwaway")
        (c.dir / "keep.txt").write_text("must survive")
        sh("open", "-a", "Finder")
        time.sleep(1)

    def verify(self, c, out):
        gone = not (c.dir / f"trashme-{c.nonce}").exists()
        kept = (c.dir / "keep.txt").exists()
        return gone and kept, f"target gone={gone} bystander file kept={kept}"

    def cleanup(self, c):
        t = Path.home() / ".Trash" / f"trashme-{c.nonce}"  # our own throwaway, exact name only
        if t.is_dir() and t.name == f"trashme-{c.nonce}":
            shutil.rmtree(t, ignore_errors=True)


class TextEditSave(LiveTask):
    name = "textedit-save-file"
    seconds = 360
    max_turns = 14

    def text(self, c):
        return (f"Open TextEdit, make a new document, type the text hello-{c.nonce} and save it as notes-{c.nonce}.txt in the folder "
                f"{c.dir} . Then close the document.")

    def setup(self, c):
        if not is_running("TextEdit"):
            c.started.add("TextEdit")

    def verify(self, c, out):
        hits = [f for f in c.dir.glob(f"notes-{c.nonce}*") if f"hello-{c.nonce}" in f.read_text(errors="ignore")]
        where = ""
        if not hits:  # diagnostic: did a save land somewhere else?
            found = subprocess.run(["find", str(Path.home()), "-maxdepth", "5", "-name", f"notes-{c.nonce}*", "-not", "-path", "*/Library/*"],
                                   capture_output=True, text=True, timeout=60).stdout.split()
            where = f" | elsewhere: {[Path(x).parent.name + '/' + Path(x).name for x in found][:3]}"
        return bool(hits), f"saved file with the text: {[h.name for h in hits]}{where}"

    def cleanup(self, c):
        quit_started(c)


class Calculator(LiveTask):
    name = "spotlight-open-app"

    def text(self, c):
        return "Open the Calculator app."

    def setup(self, c):
        sh("pkill", "-x", "Calculator")
        time.sleep(1)

    def verify(self, c, out):
        time.sleep(2)
        ok = is_running("Calculator")
        return ok, f"Calculator running={ok}"

    def cleanup(self, c):
        sh("pkill", "-x", "Calculator")


class SwitchApps(LiveTask):
    name = "switch-apps-and-back"

    def text(self, c):
        return f"Switch to Finder, then switch back to {c.home_app.replace('iTerm2', 'iTerm')}."

    def setup(self, c):
        sh("open", "-a", c.home_app)
        time.sleep(1)

    def verify(self, c, out):
        time.sleep(1)
        f = frontmost()
        return f == c.home_app, f"frontmost={f!r} (want {c.home_app!r})"


TASKS: dict[str, LiveTask] = {t.name: t for t in (
    Calculator(), SwitchApps(), ItermMarker(), ChromePricing(), ChromeTabs(), TerminalOpenRunClose(), TerminalSwitch(),
    FinderNewFolder(), FinderTrashFolder(), TextEditSave(), ClaudeSession())}
# Tasks that act on a real account must be opt-in (name them with --tasks). None ship today.
OPT_IN: set[str] = set()
DEFAULT_TASKS = [n for n in TASKS if n not in OPT_IN]


# ----------------------------------------------------------------- runner
def run_task(task: LiveTask, home_app: str, out_dir: Path, a) -> dict:
    c = Ctx(home_app)
    d = out_dir / task.name
    d.mkdir(parents=True, exist_ok=True)
    cfg = d / "freefall.toml"
    extra = VARIANTS[a.variant]
    top = "".join(f"{k} = {v}\n" for k, v in extra.get("top", {}).items())
    ollama = "".join(f"{k} = {v}\n" for k, v in extra.get("ollama", {}).items())
    cfg.write_text(f'data_dir = "{d}/data"\nruns_dir = "{d}/runs"\n{top}' + (f"[ollama]\n{ollama}" if ollama else ""))
    rec = {"mode": a.mode + ("+notes" if a.notes else "") + ("" if a.variant == "base" else "+" + a.variant) + ("+v2" if a.notes and a.notes_set == "v2" else ""), "task": task.name, "t": dt.datetime.now().isoformat(timespec="seconds"), "ok": False, "detail": ""}
    try:
        task.setup(c)
        text = task.text(c)
        if a.mode == "app":
            cmd = [sys.executable, "-m", "freefall_harness.ff_live_shim", *(["--notes"] if a.notes else []), "--"]
        else:
            cmd = [ff_bin()]
        cmd += ["run", "--live", "--yes-live", "--config", str(cfg), "--provider", f"ollama:{a.model}",
                "--decider", "local", "--max-turns", str(task.max_turns), "--text", text]
        if task.no_confirm:
            cmd.append("--no-confirm")
        for b in HIDE_FROM_CAPTURE:
            cmd += ["--exclude-app", b]
        with open(d / "freefall.out", "w") as fh:
            env = {**os.environ, "FFH_ALLOW_DIR": str(c.dir), "PYTHONUNBUFFERED": "1", "FFH_NOTES": a.notes_set}
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True, env=env)
            try:
                p.wait(timeout=task.seconds)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGTERM)
                time.sleep(3)
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
                rec["detail"] = "timeout; "
        out = (d / "freefall.out").read_text()
        ok, detail = task.verify(c, out)
        rec.update(ok=ok, detail=rec["detail"] + detail, exit=p.returncode)
    except Exception as exc:
        rec["detail"] += f"harness error: {type(exc).__name__}: {exc}"
    finally:
        try:
            task.cleanup(c)
        except Exception:
            pass
        shutil.rmtree(c.dir, ignore_errors=True)
    (d / "result.json").write_text(json.dumps(rec, indent=2))
    return rec


def cmd_check(a) -> int:
    perms = permissions()
    for k, v in perms.items():
        print(f"[{'OK' if v else 'MISSING':7}] {k}")
    t = arm_until()
    print(f"[{'ARMED' if armed() else 'NOT ARMED':7}] arm file {'until ' + t.isoformat(timespec='minutes') if t else 'absent'}")
    print(f"frontmost app: {frontmost()}")
    for n in ("Google Chrome", "iTerm", "Terminal"):
        print(f"  {n}: {'running' if is_running(n) else 'not running'}")
    return 0 if all(perms.values()) else 1


def cmd_arm(a) -> int:
    until = dt.datetime.now() + dt.timedelta(hours=a.hours)
    ARM_FILE.write_text(f"until={until.isoformat(timespec='minutes')}\n")
    print(f"armed until {until:%Y-%m-%d %H:%M}. Disarm any time: python -m freefall_harness live disarm (or rm {ARM_FILE})")
    return 0


def cmd_run(a) -> int:
    if not armed():
        print(f"NOT ARMED. Live runs drive your real Mac. Arm deliberately: python -m freefall_harness live arm --hours N")
        return 2
    perms = permissions()
    if not all(perms.values()):
        print("missing permissions:", [k for k, v in perms.items() if not v], "- run `live check`; see docs/LIVE-TESTING.md")
        return 2
    names = [n for n in (a.tasks.split(",") if a.tasks else DEFAULT_TASKS) if n in TASKS]
    if not names:
        print("no known tasks; see `live list`")
        return 2
    if os.environ.get("TERM_PROGRAM") == "iTerm.app":
        sh("open", "-a", "iTerm")  # the host terminal is "home" even if an earlier run left another app in front
        time.sleep(1.5)
    home_app = frontmost()
    out_dir = Path.cwd() / "results" / f"live-{dt.datetime.now():%Y%m%d-%H%M%S}"
    out_dir.mkdir(parents=True)
    print(f"live run -> {out_dir}; home app {home_app!r}; tasks {names}", flush=True)
    deadline = time.time() + a.hours * 3600
    recs, streak, n = [], 0, 0
    while time.time() < deadline and n < a.max_tasks and streak < a.max_fail_streak:
        for name in names:
            if not armed():
                print("disarmed or expired: stopping", flush=True)
                deadline = 0
                break
            if time.time() >= deadline or n >= a.max_tasks or streak >= a.max_fail_streak:
                break
            n += 1
            rec = run_task(TASKS[name], home_app, out_dir / f"{n:03d}", a)
            recs.append(rec)
            streak = 0 if rec["ok"] else streak + 1
            print(f"[{rec['t']}] #{n} {name}: {'PASS' if rec['ok'] else 'FAIL'} {rec['detail']}", flush=True)
            (out_dir / "summary.json").write_text(json.dumps(recs, indent=2))
            time.sleep(a.pause)
    if streak >= a.max_fail_streak:
        print(f"stopped: {a.max_fail_streak} consecutive failures (not continuing unattended)")
    ok = sum(r["ok"] for r in recs)
    print(f"done: {ok}/{len(recs)} passed. {out_dir}")
    return 0


def cmd_report(a) -> int:
    """Per-task pass rate (with Wilson 95% interval) and what ended each failed run, from results/live-*/ folders."""
    import collections
    import math

    dirs = [Path(d) for d in a.dirs] or sorted(Path("results").glob("live-2*"))
    rows: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for d in dirs:
        sj = d / "summary.json"
        if not sj.exists():
            continue
        for rec in json.loads(sj.read_text()):
            task_dirs = list(d.glob(f"*/{rec['task']}/freefall.out"))
            end, denied, recovered, turns = "?", 0, 0, 0
            for f in task_dirs:
                txt = f.read_text(errors="ignore")
                if rec["t"][:16] and f.parent.joinpath("result.json").exists():
                    try:
                        if json.loads(f.parent.joinpath("result.json").read_text())["t"] != rec["t"]:
                            continue
                    except Exception:
                        continue
                m = re.search(r"result: (\w+) after (\d+) turn", txt)
                end, turns = (m.group(1), int(m.group(2))) if m else ("timeout/none", 0)
                denied = txt.count("[ffh-confirm] DENIED")
                recovered = txt.count("[ffh-recover]") + txt.count("[ffh-retry]")
                if "ProviderError" in txt and end == "error":
                    end = "error(provider)"
            rec.update(end=end, denied=denied, recovered=recovered, turns=turns)
            rows[(rec.get("mode", "?"), rec["task"])].append(rec)

    def wilson(k, n):
        if n == 0:
            return 0.0, 0.0
        z, p = 1.96, k / n
        den = 1 + z * z / n
        c = (p + z * z / (2 * n)) / den
        h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
        return max(0, c - h), min(1, c + h)

    print("| mode | task | pass | rate (95% CI) | failure endings |\n|---|---|---|---|---|")
    tot: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for (mode, task), rs in sorted(rows.items()):
        k = sum(r["ok"] for r in rs)
        lo, hi = wilson(k, len(rs))
        ends = collections.Counter(r["end"] for r in rs if not r["ok"])
        print(f"| {mode} | {task} | {k}/{len(rs)} | {k/len(rs):.0%} ({lo:.0%}-{hi:.0%}) | {dict(ends) or '-'} |")
        tot[mode][0] += k
        tot[mode][1] += len(rs)
    for mode, (k, n) in tot.items():
        lo, hi = wilson(k, n)
        print(f"\n{mode}: {k}/{n} = {k/n:.0%} (95% CI {lo:.0%}-{hi:.0%})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="freefall_harness live")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="permissions, arm state, frontmost app")
    sub.add_parser("list", help="list live tasks")
    sub.add_parser("disarm", help="remove the arm file")
    p = sub.add_parser("arm", help="allow live runs until now+N hours (YOU run this)")
    p.add_argument("--hours", type=float, default=8)
    rp = sub.add_parser("report", help="pass rates and failure endings from results/live-*")
    rp.add_argument("dirs", nargs="*")
    r = sub.add_parser("run", help="run live tasks on the real Mac (needs arm + permissions)")
    r.add_argument("--tasks", default="")
    r.add_argument("--model", default=os.environ.get("FFH_MODEL", "local-model:latest"))
    r.add_argument("--hours", type=float, default=1.0, help="time budget")
    r.add_argument("--max-fail-streak", type=int, default=2, help="stop after this many failures in a row")
    r.add_argument("--max-tasks", type=int, default=40)
    r.add_argument("--max-turns", type=int, default=8)
    r.add_argument("--mode", choices=["app", "cli"], default="app", help="app: shim with the app prompt (default); cli: stock terminal runner")
    r.add_argument("--variant", choices=list(VARIANTS), default="base", help="Freefall config variant (see VARIANTS)")
    r.add_argument("--notes-set", choices=["v1", "v2"], default="v1", help="which playbook notes (with --notes)")
    r.add_argument("--notes", action="store_true", help="per-app playbook notes (mode app only)")
    r.add_argument("--pause", type=float, default=20)
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for n, t in TASKS.items():
            print(n)
        return 0
    if a.cmd == "disarm":
        ARM_FILE.unlink(missing_ok=True)
        print("disarmed")
        return 0
    return {"check": cmd_check, "arm": cmd_arm, "run": cmd_run, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
