"""Opt-in: drive Freefall with a shared OpenAI-compatible model endpoint instead of loopback Ollama.

Default behaviour is unchanged (loopback Ollama only). This module is used only when you pass `--shared-endpoint`
(or set FFH_ENDPOINT=shared). It reads the same two values other local tools use and NEVER stores or prints the key:

  FFH_LLM_BASE_URL   e.g. http://10.99.99.99:8081/v1   (https, or http to loopback / a literal private-LAN IP)
  FFH_LLM_API_KEY
  FFH_LLM_MODEL      optional, default local-model

Lookup order (first source that supplies both required values wins): process environment, $FFH_ENV_FILE,
~/.config/ffh/endpoint.env.

It then maps them onto Freefall's own settings for the `ollama` vendor (which also turns thinking off, as the
shared endpoint's reasoning_effort=none does): FREEFALL_OLLAMA_BASE_URL, OPENAI_COMPATIBLE_API_KEY and, only for a
literal private-LAN http URL, FREEFALL_ALLOW_CLEARTEXT_BASE_URL=1 (Freefall's own opt-in for that case).
Freefall's source is not modified.
"""
from __future__ import annotations

import ipaddress
import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

REQUIRED = ("FFH_LLM_BASE_URL", "FFH_LLM_API_KEY")
KEYS = REQUIRED + ("FFH_LLM_MODEL",)
DEFAULT_ENV_FILE = Path.home() / ".config" / "ffh" / "endpoint.env"
_LAN = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]


class EndpointError(Exception):
    """Message never contains the key."""


@dataclass(frozen=True)
class Endpoint:
    base_url: str
    api_key: str = ""
    model: str = "local-model"
    source: str = ""

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    def __repr__(self) -> str:  # keep the key out of logs and tracebacks
        return f"Endpoint(base_url={self.base_url!r}, model={self.model!r}, source={self.source!r}, api_key=<hidden>)"


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_private_lan_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(ip.version == n.version and ip in n for n in _LAN)


def validate_base_url(raw: str) -> str:
    url = urlsplit(raw)
    try:
        host = url.hostname or ""
        url.port
    except ValueError:
        raise EndpointError("FFH_LLM_BASE_URL is not a valid URL") from None
    plain_ok = url.scheme == "http" and (is_loopback(host) or is_private_lan_ip(host))
    if not (url.scheme == "https" or plain_ok) or not host or url.username or url.password or url.query \
            or url.fragment or not url.path.rstrip("/").endswith("/v1"):
        raise EndpointError("FFH_LLM_BASE_URL must be https (or http to loopback / a literal private-LAN IP) and end in /v1")
    return raw.rstrip("/")


def parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key not in KEYS:
            continue
        try:
            tokens = shlex.split(value.strip(), comments=True, posix=True)
        except ValueError:
            raise EndpointError(f"{path.name}: invalid quoting for {key}") from None
        if len(tokens) == 1:
            out[key] = tokens[0]
    return out


def load(environ: dict[str, str] | None = None, env_file: Path | None = None) -> Endpoint:
    environ = os.environ if environ is None else environ
    sources: list[tuple[str, dict[str, str]]] = [("environment", {k: environ[k] for k in KEYS if k in environ})]
    candidates = [Path(environ["FFH_ENV_FILE"])] if environ.get("FFH_ENV_FILE") else []
    candidates.append(env_file or DEFAULT_ENV_FILE)
    for p in candidates:
        if p.is_file():
            if p.stat().st_mode & 0o077:
                raise EndpointError(f"{p} is readable by other users; run: chmod 600 {p}")
            sources.append((str(p), parse_env_file(p)))
    for name, vals in sources:
        if all(vals.get(k) for k in REQUIRED):
            if any(h in vals["FFH_LLM_API_KEY"] for h in ("paste-your-api-key-here",)):
                raise EndpointError(f"{name}: FFH_LLM_API_KEY is still the placeholder")
            return Endpoint(validate_base_url(vals["FFH_LLM_BASE_URL"]), vals["FFH_LLM_API_KEY"],
                            vals.get("FFH_LLM_MODEL") or "local-model", name)
    raise EndpointError("no FFH_LLM_BASE_URL + FFH_LLM_API_KEY found (environment, $FFH_ENV_FILE, ~/.config/ffh/endpoint.env)")


def requested(argv: list[str]) -> bool:
    return "--shared-endpoint" in argv or os.environ.get("FFH_ENDPOINT") == "shared"


def activate(ep: Endpoint | None = None) -> Endpoint:
    """Point Freefall's `ollama` vendor at the shared endpoint for this process and its children."""
    ep = ep or load()
    os.environ["FREEFALL_OLLAMA_BASE_URL"] = ep.base_url
    os.environ["OPENAI_COMPATIBLE_API_KEY"] = ep.api_key
    os.environ["FFH_ENDPOINT"] = "shared"
    os.environ["FFH_SHARED_HOST"] = ep.host
    os.environ.setdefault("FFH_MODEL", ep.model)
    if urlsplit(ep.base_url).scheme == "http" and not is_loopback(ep.host):
        os.environ["FREEFALL_ALLOW_CLEARTEXT_BASE_URL"] = "1"  # only reachable here for a literal private-LAN IP
    return ep


def allowed_host(host: str) -> bool:
    """True for loopback, or for exactly the shared endpoint's host when it was activated."""
    return is_loopback(host) or (os.environ.get("FFH_ENDPOINT") == "shared" and host == os.environ.get("FFH_SHARED_HOST"))
