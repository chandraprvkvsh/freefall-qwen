"""Named harness configurations. `{model}` is replaced by --model. Add a preset by adding a dict entry.

The knobs are Freefall's own (BrainConfig / Config) plus the playbook notes; no Freefall code is changed.
"""

APP = ["--app-client"]  # the real macOS app prompt: open "Name", no Spotlight/cmd+tab suggestions
PRESETS: dict[str, list[str]] = {
    "P0-baseline": ["--decider", "local"],
    "P1-app": [*APP, "--decider", "local"],
    "P2-app-nodraw": [*APP, "--no-draw", "--decider", "local"],
    "P3-app-notes": [*APP, "--notes", "--decider", "local"],
    "P4-app-notes-nodraw": [*APP, "--notes", "--no-draw", "--decider", "local"],
    "P5-app-notes-qdec": [*APP, "--notes", "--risk-timeout", "20", "--decider", "structured:ollama:{model}"],
    "P6-app-notes-nodraw-qdec": [*APP, "--notes", "--no-draw", "--risk-timeout", "20", "--decider", "structured:ollama:{model}"],
    "P7-app-notes-think": [*APP, "--notes", "--think", "--max-tokens", "3000", "--decider", "local"],
    "P8-app-notes-2frames": [*APP, "--notes", "--frames", "2", "--decider", "local"],
}
