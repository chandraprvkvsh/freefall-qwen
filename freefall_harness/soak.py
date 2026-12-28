"""Soak driver: cycles harness configs over the hard suite until a time budget ends.
Usage: python -m freefall_harness soak [--hours 2] [--reps 3] [--only P0-baseline,...]
Results: results/soak-<ts>/<config>-round<N>/ ; aggregate with report.py."""
import argparse, os, subprocess, sys, time
from datetime import datetime
from pathlib import Path

from .presets import PRESETS as CONFIGS
def _all_infra_errors(out) -> bool:
    import json

    try:
        rs = json.load(open(Path(out) / "summary.json"))["results"]
    except Exception:
        return True
    return bool(rs) and all(str(r.get("error") or "").startswith("ProviderError") for r in rs)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=2.0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--only", default="", help="comma list of preset names")
    ap.add_argument("--suite", default="hard")
    ap.add_argument("--seed-base", type=int, default=0)
    ap.add_argument("--model", default=os.environ.get("FFH_MODEL", "local-model:latest"))
    a = ap.parse_args(argv)
    from .preflight import main as preflight

    if preflight(["--model", a.model]) != 0:
        raise SystemExit("preflight failed; not starting the soak")
    root = Path.cwd() / "results" / f"soak-{datetime.now():%Y%m%d-%H%M%S}"
    root.mkdir(parents=True)
    deadline = time.time() + a.hours * 3600
    unknown = [n for n in (a.only.split(",") if a.only else []) if n not in CONFIGS]
    if unknown:
        raise SystemExit(f"unknown preset(s) {unknown}; known: {', '.join(CONFIGS)}")
    names = [n for n in CONFIGS if not a.only or n in a.only.split(",")]
    rnd = bad_rounds = 0
    while time.time() < deadline:
        rnd += 1
        k = (rnd - 1) % len(names)
        for n in names[k:] + names[:k]:  # rotate start each round so no preset always runs first (cache confound)
            if time.time() >= deadline:
                break
            out = root / f"{n}-round{rnd}"
            print(f"[{datetime.now():%H:%M:%S}] {n} round {rnd}", flush=True)
            with open(root / f"{n}-round{rnd}.log", "w") as logf:
              subprocess.run([sys.executable, "-m", "freefall_harness", "run", "--suite", a.suite, "--seed-base", str(a.seed_base + (rnd - 1) * 10 if a.seed_base else 0), "--model", a.model, "--repeats", str(a.reps),
                            "--deadline", str(deadline), "--out", str(out), *[x.replace('{model}', a.model) for x in CONFIGS[n]]],
                           stdout=logf, stderr=subprocess.STDOUT)
            if _all_infra_errors(out):  # (return codes are ignored on purpose: summary.json is the record)
                bad_rounds += 1
                if bad_rounds >= 2:
                    raise SystemExit("two consecutive rounds were all provider errors: is Ollama down or out of memory? stopping")
            else:
                bad_rounds = 0
    print("soak finished", root, flush=True)
