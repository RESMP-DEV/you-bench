<!-- openrabbit:review-template v1 -->
# Review rules for RESMP-DEV/you-bench

## What matters

- you-bench is a public benchmark that measures models against the operator's live tooling; `AGENTS.md` is the only instruction authority and `CLAUDE.md` must remain a relative symlink to it.
- Four lanes are in scope: toolbelt, cyber, computer-use, workload; each lane owns exactly one adapter surface.
- Lane adapters translate cases into provider calls and observations; adapters do not score, sanitize, or publish.
- Providers resolve a requested model to a live route and record both the requested and served model.
- Scoring consumes saved observations and is reproducible without calling a provider.
- Status vocabulary is strict: proposed, implemented, exercised, measured.

## Blocking

- A change that describes a proposed lane or mock as implemented, exercised, or measured.
- A change that lets an adapter score, sanitize, or publish its own run.
- A change that adds a workflow file under `.github/workflows`.
- A change that commits a credential, absolute home path, private provider or route configuration, or unsanitized receipt in this public repository.
- A change that substitutes a different served model than the one requested without recording both.

## Accepted

- The repository is documentation standup only as of 2026-11-22: all four lanes are proposed, no lane has run, and no model score exists.
- Machine receipts live under `build/reports/<mode>/receipt.json` and are not committed; only sanitized human-authored evidence is tracked under `evidence/`.
- A worker's green tests are evidence, never integration acceptance; the receiving work-area owner runs the named acceptance command.

## Severity calibration

- **critical:** Data loss, a credential or private data leaking, a guard bypassed.
- **high:** A contract the repository depends on is broken.
- **medium:** A real gap that does not break the contract: a missing test, a missing co-change.
- **low:** Clarity and maintainability with no behavioral defect.

## Verification

- `just quality` passes on the change at the tested revision.
- `uv sync` and `uv run pytest` pass on the change.
- `test -L CLAUDE.md && test "$(readlink CLAUDE.md)" = AGENTS.md` holds, per the interim structure checks.
