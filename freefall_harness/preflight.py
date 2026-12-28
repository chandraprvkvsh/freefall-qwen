"""Environment check. Read-only: never starts, stops or pulls anything.

If Ollama is already running it is reused (RAM may be limited: never
run a second server). If it is not running, this says so and stops.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import urllib.request

PINNED = "38935eb473e61f1976d1522080972f3a8f081107"


def _get(url: str, body: dict | None = None, timeout: float = 5):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _installed_commit() -> str | None:
    try:
        from importlib.metadata import distribution

        data = json.loads(distribution("freefall").read_text("direct_url.json") or "{}")
        return data.get("vcs_info", {}).get("commit_id")
    except Exception:
        return None


def _shared(model: str) -> int:
    """Shared OpenAI-compatible endpoint: reachable, model listed, answers, and really sees an image."""
    import base64
    import io
    import time

    from PIL import Image

    base = os.environ["FREEFALL_OLLAMA_BASE_URL"].rstrip("/")
    hdr = {"Authorization": f"Bearer {os.environ['OPENAI_COMPATIBLE_API_KEY']}", "Content-Type": "application/json"}
    bad = 0

    def line(level: str, msg: str) -> None:
        nonlocal bad
        bad += level == "FAIL"
        print(f"[{level:4}] {msg}")

    def call(path: str, body: dict | None = None, timeout: float = 120):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None, headers=hdr)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    line("OK" if sys.version_info >= (3, 11) else "FAIL", f"python {platform.python_version()} (need >= 3.11)")
    try:
        ids = [m.get("id") for m in call("/models", timeout=10).get("data", [])]
    except Exception as exc:
        line("FAIL", f"shared endpoint {base} not reachable or key rejected ({type(exc).__name__}); is the LAN host up?")
        return 1
    line("OK", f"endpoint {base} reachable; models: {', '.join(map(str, ids))}")
    if model not in ids:
        line("FAIL", f"model {model!r} not served. Use --model or FFH_LLM_MODEL.")
        return 1
    img = Image.new("RGB", (160, 160), (220, 20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    body = {"model": model, "max_tokens": 40, "temperature": 0, "reasoning_effort": "none", "think": False,
            "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                                      {"type": "text", "text": "What single colour fills this image? One word."}]}]}
    t = time.time()
    try:
        msg = call("/chat/completions", body)["choices"][0]["message"]
    except Exception as exc:
        line("FAIL", f"image request failed ({type(exc).__name__}): the endpoint may not accept images")
        return 1
    text = (msg.get("content") or "").strip()
    line("OK" if "red" in text.lower() else "FAIL", f"vision probe ({time.time() - t:.1f}s) answered {text[:40]!r} (want 'red')"
         + ("" if text else f"; content empty, reasoning field present={bool(msg.get('reasoning'))}"))
    print(f"\nrun will talk to: {base}  (shared endpoint, model {model})")
    print("preflight " + ("FAILED" if bad else "passed"))
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="preflight")
    ap.add_argument("--model", default=os.environ.get("FFH_MODEL", "local-model:latest"))
    a = ap.parse_args(argv)
    if os.environ.get("FFH_ENDPOINT") == "shared":
        return _shared(a.model)
    try:
        from freefall.config import load_config

        base = load_config(None).base_url("ollama").rstrip("/").removesuffix("/v1")  # same resolution the run uses
    except Exception:
        base = "http://localhost:11434"
    bad = 0

    def line(level: str, msg: str) -> None:
        nonlocal bad
        bad += level == "FAIL"
        print(f"[{level:4}] {msg}")

    line("OK" if sys.version_info >= (3, 11) else "FAIL", f"python {platform.python_version()} (need >= 3.11)")
    line("OK" if platform.system() == "Darwin" else "WARN",
         f"{platform.system()} {platform.machine()} (harness is simulated and runs anywhere; Freefall itself targets macOS 14+)")
    try:
        mem = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).strip()) / 1e9
        line("OK", f"RAM {mem:.0f} GB")
    except Exception:
        mem = 0
    try:
        import freefall

        line("OK", f"freefall {freefall.__version__} importable")
        commit = _installed_commit()
        if commit == PINNED:
            line("OK", f"freefall installed from the pinned commit {PINNED[:7]}")
        elif commit is None:
            line("WARN", f"cannot read the installed freefall commit (editable/local install?); the harness was verified at {PINNED[:7]}")
        else:
            line("FAIL", f"freefall commit {commit[:7]} != pinned {PINNED[:7]}: dry-run safety was verified only at the pin. Run ./setup.sh")
    except Exception as exc:
        line("FAIL", f"freefall not importable: {exc}. Run ./setup.sh")
    try:
        ver = _get(f"{base}/api/version")["version"]
        line("OK", f"Ollama {ver} already running at {base}: reusing it (this tool never starts a second one)")
    except Exception:
        line("FAIL", f"Ollama not reachable at {base}. Start your usual Ollama (app or `ollama serve`) yourself, then rerun.")
        return 1
    tags = {m["name"]: m for m in _get(f"{base}/api/tags").get("models", [])}
    if a.model not in tags:
        line("FAIL", f"model {a.model!r} not installed. Installed: {', '.join(tags) or 'none'}. Use --model or FFH_MODEL.")
        return 1
    size = tags[a.model]["size"] / 1e9
    line("OK", f"model {a.model} installed ({size:.1f} GB on disk)")
    caps = _get(f"{base}/api/show", {"model": a.model}).get("capabilities", [])
    line("OK" if "vision" in caps else "FAIL", f"capabilities: {', '.join(caps)} (vision is required: the planner reads screenshots)")
    loaded = [m["name"] for m in _get(f"{base}/api/ps").get("models", [])]
    if loaded and a.model not in loaded:
        line("WARN", f"another model is loaded ({', '.join(loaded)}); loading {a.model} may evict it or exceed RAM")
    elif loaded:
        line("OK", f"{a.model} already loaded in memory")
    else:
        line("OK", "no model loaded yet; first call will load it (slow once)")
    if mem and size > mem * 0.8:
        line("WARN", f"model is {size:.0f} GB on a {mem:.0f} GB machine: expect swapping; try a smaller model")
    print(f"\nrun will talk to: {base}  (resolved like Freefall's config; FREEFALL_OLLAMA_BASE_URL overrides)")
    print("preflight " + ("FAILED" if bad else "passed"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
