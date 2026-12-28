#!/usr/bin/env bash
# One-shot setup on a new Mac. Creates .venv, installs the pinned Freefall + this harness,
# then runs the model-free self-check. Does not start Ollama or pull any model.
set -euo pipefail
cd "$(dirname "$0")"
if command -v uv >/dev/null 2>&1; then
  uv venv --python 3.12 .venv 2>/dev/null || uv venv .venv
  uv pip install --python .venv/bin/python -e ".[dev]"
else
  python3 -m venv .venv
  .venv/bin/pip install -e ".[dev]"
fi
echo; echo "== self-check (no model needed) =="
.venv/bin/python -m freefall_harness oracle | tail -3
echo; echo "== preflight =="
.venv/bin/python -m freefall_harness preflight || true
echo; echo "Next:  .venv/bin/python -m freefall_harness run --suite hard --repeats 1"
