"""Shared-endpoint loader: validation, precedence, key hygiene. No network."""
import os
import stat

import pytest

from freefall_harness import endpoint as ep


def _env(url="http://10.99.99.99:8081/v1", key="k-secret-123", model=None):
    d = {"FFH_LLM_BASE_URL": url, "FFH_LLM_API_KEY": key}
    if model:
        d["FFH_LLM_MODEL"] = model
    return d


def test_load_from_environment_and_repr_hides_key():
    e = ep.load(_env(model="local-model"), env_file=ep.Path("/nonexistent"))
    assert e.host == "10.99.99.99" and e.model == "local-model"
    assert "k-secret-123" not in repr(e) and "hidden" in repr(e)


@pytest.mark.parametrize("url", [
    "http://example.com/v1", "http://8.8.8.8/v1", "ftp://192.168.99.99/v1", "http://192.168.99.99/api",
    "http://user:pw@192.168.99.99/v1", "https://h.example/v1?x=1", "http://192.168.99.99:99999/v1"])
def test_bad_urls_rejected(url):
    with pytest.raises(ep.EndpointError) as exc:
        ep.load(_env(url=url), env_file=ep.Path("/nonexistent"))
    assert "k-secret-123" not in str(exc.value)


@pytest.mark.parametrize("url", ["https://h.example/v1", "http://127.0.0.1:11434/v1", "http://10.99.99.97:8081/v1/"])
def test_good_urls(url):
    assert ep.load(_env(url=url), env_file=ep.Path("/nonexistent")).base_url == url.rstrip("/")


def test_env_file_parsed_and_perms_enforced(tmp_path):
    f = tmp_path / "x.env"
    f.write_text("# c\nexport FFH_LLM_BASE_URL='http://10.99.99.99:8081/v1'\nFFH_LLM_API_KEY=abc\nFFH_LLM_MODEL='m1'\nOTHER=1\n")
    f.chmod(0o644)
    with pytest.raises(ep.EndpointError):
        ep.load({}, env_file=f)
    f.chmod(stat.S_IRUSR | stat.S_IWUSR)
    e = ep.load({}, env_file=f)
    assert (e.model, e.api_key) == ("m1", "abc")


def test_placeholder_key_rejected():
    with pytest.raises(ep.EndpointError):
        ep.load(_env(key="paste-your-api-key-here"), env_file=ep.Path("/nonexistent"))


def test_missing_raises():
    with pytest.raises(ep.EndpointError):
        ep.load({}, env_file=ep.Path("/nonexistent"))


def test_activate_and_guard(monkeypatch):
    from freefall.config import load_config
    from freefall_harness.harness import guard_endpoint

    for k in ("FREEFALL_OLLAMA_BASE_URL", "OPENAI_COMPATIBLE_API_KEY", "FFH_ENDPOINT", "FFH_SHARED_HOST",
              "FREEFALL_ALLOW_CLEARTEXT_BASE_URL", "FFH_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FREEFALL_OLLAMA_BASE_URL", "http://10.99.99.99:8081/v1")
    with pytest.raises((SystemExit, ValueError)):  # not opted in: refused by Freefall's cleartext check or our guard
        guard_endpoint(load_config(None), "local")
    ep.activate(ep.Endpoint("http://10.99.99.99:8081/v1", "k", "local-model"))
    guard_endpoint(load_config(None), "local")
    assert os.environ["FFH_MODEL"] == "local-model"
    monkeypatch.setenv("FREEFALL_OLLAMA_BASE_URL", "http://10.99.99.98:8081/v1")  # a different host stays refused
    with pytest.raises(SystemExit):
        guard_endpoint(load_config(None), "local")
