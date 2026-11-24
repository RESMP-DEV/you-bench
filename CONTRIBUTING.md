# Contributing to you-bench

## Scope

Changes either improve measurement validity, add a lane or case surface, or improve local verification. Unrelated refactors and speculative abstractions are out of scope. The priority order in [docs/architecture.md](docs/architecture.md) resolves conflicts: measurement validity first, local integration breadth second, ergonomics third.

## Code standards

- Python 3.12, managed with `uv`. Do not pip-install into the repository environment.
- PEP 585 built-in generics (`list[str]`, `dict[str, object]`), not `typing.List`, `typing.Dict`, `typing.Optional`, or `typing.Union`. Import abstract collections from `collections.abc`.
- `pathlib.Path` for filesystem paths; do not build paths with `os.path`.
- Type hints on every function and method signature. Use `X | None`, not `Optional[X]`.
- f-strings; ruff for lint and format.
- Tests are colocated with the code they cover and run with `uv run pytest`.
- New dependencies need a stated measurement or integration reason and a lockfile update.
- Keep lane adapters, providers, cases, scoring, and receipts behind the boundaries in [AGENTS.md](AGENTS.md).
- A harness arm (`agy`, `claude-code`) records `provider_kind` and the harness non-claims in its receipt, and a comparison keeps a raw `openai` control arm.
- Public-repo safety is a code requirement: no credentials, private manifest data, absolute home paths, or unsanitized receipts.

When shell scripts are needed, use `#!/usr/bin/env bash`, keep the code compatible with bash 3.2, and use `set -euo pipefail`. Do not add CI workflows.

## Work-record format

Every state-changing unit leaves a receipt. Minimum fields:

| Field | Content |
| --- | --- |
| `claim` | One sentence stating what was done or found. |
| `command` | The exact command and arguments that produced the evidence. |
| `exit_code` | The observed exit code, or an explicit not-run value with the reason. |
| `recorded_at` | ISO 8601 date or timestamp. |
| `source_revision` | Commit or tree identity plus dirty flag. |
| `non_claims` | What the result does not prove. |

Illustrative receipt, with placeholder values:

```json
{
  "claim": "The toolbelt adapter replays its fixture cases without provider calls.",
  "command": "uv run pytest lanes/toolbelt/tests -q",
  "exit_code": 0,
  "recorded_at": "<date>",
  "source_revision": "<revision> (clean)",
  "non_claims": [
    "No provider route was exercised.",
    "No model score exists."
  ]
}
```

Machine receipts go under `build/reports/<mode>/receipt.json` and are not committed. Durable evidence is sanitized, human-reviewed, and tracked under `evidence/`. A claim without a command and exit code is a note, not a receipt.

## Required-check matrix

| Check | Applies to | Command | Pass condition |
| --- | --- | --- | --- |
| structure | Every change | `just quality` structure target once the scaffold lands; until then the manual checks below | Required files present, `CLAUDE.md` target is exactly `AGENTS.md`, evidence JSON parses, no `.github/workflows`, no credentials, private data, or absolute home paths, and every tracked receipt is sanitized. |
| quality | Every code change | `uv sync`; `uv run pytest`; `just quality` | Every command exits 0 at the tested revision and a receipt records each command and result. |

Interim structure checks:

```bash
python3 -c "import json,pathlib; json.loads(pathlib.Path('evidence/initial-standup.json').read_text())"
test -L CLAUDE.md && test "$(readlink CLAUDE.md)" = AGENTS.md
```

The public-repo scan looks for credential patterns, private manifest data, absolute home prefixes, and unsanitized receipts, and must return no matches. A skipped or unavailable check is not green.

## Result-reuse rules

A previous result may be reused only when all of the following match:

- the source revision and dirty state;
- the exact command, arguments, and relevant environment;
- the dependency lockfile;
- the case fixtures and case IDs;
- the provider route and observed served model;
- the scoring code and statistical model, for score results.

Any change to one of these invalidates the result. A reused result names the original receipt path and the comparison performed. Worker or subagent output is evidence for the owning work area, not integration acceptance; the owner reruns or directly inspects the named acceptance command. Do not reuse a documentation-only structure check as proof that a lane works, and do not reuse a result across lanes.

## Public-repo hygiene and commits

- Keep commits focused and keep the repository functional at each commit.
- Commit documentation with the behavior or boundary it describes.
- Do not commit `build/`, `runtime/`, `.venv/`, caches, run logs, or unsanitized evidence.
- Never add `.github/workflows`; verification is local.
- Sanitize before staging, not after review.
