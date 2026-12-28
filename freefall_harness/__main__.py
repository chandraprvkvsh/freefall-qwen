"""python -m freefall_harness <preflight|run|oracle|soak|report> [args]"""

from __future__ import annotations

import asyncio
import sys

USAGE = """usage: python -m freefall_harness <command> [args]

  preflight [--model M]   check Ollama, model, vision, RAM, Freefall pin (no model call)
  oracle                  prove every scenario is solvable + scoring catches violations (no model)
  run [...]               run scenarios against a real model (see `run --help`)
  soak [--hours H]        cycle harness configs for hours, then `report` it
  report RESULTS_DIR      aggregate results into a markdown table
  live check|list|arm|disarm|run   REAL-Mac runs (guarded; see docs/LIVE-TESTING.md)

Any command accepts --shared-endpoint (or FFH_ENDPOINT=shared) to use the OpenAI-compatible model from
~/.config/ffh/endpoint.env (FFH_LLM_BASE_URL / _API_KEY / _MODEL) instead of loopback Ollama.
"""


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in {"-h", "--help"}:
        print(USAGE)
        return 0
    cmd, rest = sys.argv[1], sys.argv[2:]
    from . import endpoint

    if endpoint.requested(rest):
        rest = [a for a in rest if a != "--shared-endpoint"]
        try:
            ep = endpoint.activate()
        except endpoint.EndpointError as exc:
            print(f"shared endpoint: {exc}", file=sys.stderr)
            return 2
        print(f"[shared endpoint] {ep.base_url} model={ep.model} (from {ep.source}; key not shown)", file=sys.stderr)
    if cmd == "preflight":
        from .preflight import main as m

        return m(rest)
    if cmd == "oracle":
        from .desktop_world import check_oracles

        return 1 if check_oracles() else 0
    if cmd == "run":
        from .harness import main as m

        sys.argv = ["freefall_harness run", *rest]
        asyncio.run(m())
        return 0
    if cmd == "soak":
        from .soak import main as m

        m(rest)
        return 0
    if cmd == "live":
        from .live import main as m

        return m(rest)
    if cmd == "report":
        from .report import main as m

        m(rest)
        return 0
    print(USAGE)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
