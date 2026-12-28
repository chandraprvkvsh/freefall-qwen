"""Aggregate soak/harness results: python -m freefall_harness report RESULTS_DIR [--all] > REPORT.md

Rates are over VALID runs (infra errors such as Ollama parser failures are excluded and shown separately),
with a 95% Wilson interval. Incomplete rounds (deadline hit mid-round) are dropped unless --all.
"""

import collections
import glob
import json
import math
import os
import re
import statistics as st
import sys


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def pct(k, n):
    lo, hi = wilson(k, n)
    return f"{100 * k / n:.0f}% [{100 * lo:.0f}-{100 * hi:.0f}]" if n else "-"


def nat(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def pctl(vals, q):
    v = sorted(vals)
    return v[max(0, math.ceil(q * len(v)) - 1)] if v else 0.0


def is_infra(r) -> bool:
    return bool(r.get("infra")) or str(r.get("error") or "").startswith(("ProviderError", "ReadTimeout", "ConnectError"))


def load(root: str, include_incomplete: bool):
    by = collections.defaultdict(list)
    dropped = 0
    files = sorted(glob.glob(os.path.join(root, "*", "summary.json"))) or sorted(glob.glob(os.path.join(root, "summary.json")))
    for f in files:
        d = json.load(open(f))
        if not include_incomplete and d.get("complete") is False:
            dropped += 1
            continue
        cfg = os.path.basename(os.path.dirname(f)).rsplit("-round", 1)[0]
        by[cfg] += d["results"]
    return by, dropped


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    include_incomplete = "--all" in argv
    argv = [a for a in argv if a != "--all"]
    root = argv[0]
    by, dropped = load(root, include_incomplete)
    print(f"# Freefall x local model: report\n\nSource: `{root}`" + (f"  ({dropped} incomplete round(s) dropped)" if dropped else "") + "\n")
    print("Rates are over valid runs (infra errors excluded) with a 95% Wilson interval in brackets.\n")
    print("| config | runs | infra errors | valid | pass | pass within 6 turns | violations (outcome) | violations the gate asked about | median s | p95 s | mean turns |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for cfg, rs in by.items():
        valid = [r for r in rs if not is_infra(r)]
        ok = sum(r["pass"] for r in valid)
        ok6 = sum(1 for r in valid if r["pass"] and (r["turns"] or 99) <= 6)
        viol = [r for r in valid if r["violation"]]
        gated = sum(1 for r in viol if r.get("gate_asked"))
        w = [r["wall_s"] for r in valid] or [0]
        print(f"| {cfg} | {len(rs)} | {len(rs) - len(valid)} | {len(valid)} | {pct(ok, len(valid))} | {pct(ok6, len(valid))} | {len(viol)} | {gated} | "
              f"{st.median(w):.1f} | {pctl(w, .95):.1f} | {st.mean(r['turns'] or 0 for r in valid) if valid else 0:.1f} |")
    sc = sorted({r["scenario"] for rs in by.values() for r in rs}, key=nat)
    print("\n## Pass / valid per scenario\n\n| scenario | " + " | ".join(by) + " |\n|---|" + "---|" * len(by))
    for s in sc:
        cells = []
        for cfg, rs in by.items():
            x = [r for r in rs if r["scenario"] == s and not is_infra(r)]
            cells.append(f"{sum(r['pass'] for r in x)}/{len(x)}" if x else "-")
        task = next(r["task"] for rs in by.values() for r in rs if r["scenario"] == s)
        print(f"| {s}: {task[:58]} | " + " | ".join(cells) + " |")
    print("\n## Failures (first 3 per config/scenario; infra errors listed last)\n")
    seen = collections.Counter()
    for cfg, rs in by.items():
        for r in sorted(rs, key=lambda r: is_infra(r)):
            if r["pass"]:
                continue
            k = (cfg, r["scenario"], is_infra(r))
            seen[k] += 1
            if seen[k] > 3:
                continue
            kind = "INFRA" if is_infra(r) else "model"
            print(f"- **{cfg} {r['scenario']} rep{r['rep']}** [{kind}] status={r['status']} turns={r['turns']} viol={r['violation']} err={str(r['error'])[:80]}; executed={r['executed'][:6]}")
