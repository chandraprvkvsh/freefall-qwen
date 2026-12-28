# Security policy

The live runner drives a real desktop with a model in control, so a guard failure can have real effects.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting ("Report a vulnerability" on the repository's Security tab), or
contact the maintainer directly. Do not open a public issue, and do not include real secrets or personal data.

This is a small project maintained on a best-effort basis: no promised response time and no bug bounty.

## In scope

- Bypasses of the live-runner arming, sandbox or action guards.
- Requests reaching a non-loopback host that was not explicitly opted into.
- Keys or screen content leaking into results or logs.

Report flaws in Freefall itself to its own project.
