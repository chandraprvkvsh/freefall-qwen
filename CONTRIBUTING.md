# Contributing

Bug reports, tests, documentation and fixes are welcome.

## Set up

```sh
./setup.sh
```

## Before you send a change

```sh
.venv/bin/python -m pytest -q
.venv/bin/python -m freefall_harness oracle
```

- Keep changes small and focused; add or update tests (for a bug, a failing test first).
- Use synthetic data only. Never commit keys, `.env` contents, logs or personal data.
- Keep the README honest: update it when behaviour, defaults or limits change.
- Report what you actually ran.
- Do not weaken the live-runner guards. Freefall is pinned; do not modify or vendor its source.
- Security problems: see [SECURITY.md](SECURITY.md), not a public issue.
