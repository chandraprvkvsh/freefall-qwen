"""Model-free tests: every scenario has a scripted solution that must pass, and wrong moves must be flagged."""

from freefall_harness.desktop_world import HARD, NOVEL, check_oracles
from freefall_harness.harness import SCENARIOS


def test_hard_oracles_and_negative_checks():
    assert check_oracles() == 0


def test_scenario_tables_are_populated():
    assert len(HARD) == 13 and len(NOVEL) == 4 and len(SCENARIOS) == 9
    for cls in (*HARD.values(), *NOVEL.values(), *SCENARIOS.values()):
        assert cls.task and cls.expect


def test_cli_dispatch_imports():
    from freefall_harness import __main__, preflight, report, soak  # noqa: F401


def test_dry_run_guards():
    import pytest
    from freefall.config import load_config
    from freefall_harness.harness import guard_endpoint

    cfg = load_config(None)
    guard_endpoint(cfg, "local")
    guard_endpoint(cfg, "structured:ollama:some-model")
    for bad in ("openai:gpt-6-luna", "structured:openrouter:x", "jev"):
        with pytest.raises(SystemExit):
            guard_endpoint(cfg, bad)
