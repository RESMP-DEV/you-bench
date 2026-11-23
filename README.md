# you-bench

you-bench is a public, evolving benchmark for measuring models against the operator's live tooling. Instead of freezing a single harness, it constructs lanes from the tools already in use, so every new model can be measured against the same infrastructure the operator relies on.

## Lanes

| Lane | What it measures | Current status |
| --- | --- | --- |
| toolbelt | Tool use through the existing toolbelt-bench project | Proposed. No adapter in this repository yet. Not measured. |
| cyber | Defensive capability, initially GLM-5.4 compared with GLM-5.3, on contained fixtures | Implemented with offline tests in [scripts/tests/test_cyber.py](scripts/tests/test_cyber.py); not exercised live. No model score. |
| computer-use | Desktop computer use through the omni-use episode contract, targeting a VM desktop adapter | Contract specified. Adapter not landed in this repository. Not measured. |
| workload | Real day-to-day tasks, sampled with contamination control and holdout rotation | Sampling policy specified. No sampler or adapter yet. Not measured. |

Cyber is implemented and covered by offline tests, but it has not been exercised against a live model, so it is labeled implemented rather than exercised or measured. The other three lanes are not implemented in this repository yet: computer-use reuses the existing omni-use episode contract and workload has a specified sampling approach, but neither has an adapter or a run here. They earn "implemented, not yet measured" only after their adapter commits land and an end-to-end exercise passes without producing a published score.

## Status and evidence

| Surface | Status | Evidence |
| --- | --- | --- |
| Documentation standup | Complete | [evidence/initial-standup.json](evidence/initial-standup.json) |
| toolbelt lane | Proposed; unmeasured | [initial standup](evidence/initial-standup.json) |
| cyber lane | Implemented with offline tests; not exercised live | [suite](benchmarks/cyber/suites/initial.json), [tests](scripts/tests/test_cyber.py) |
| computer-use lane | Contract specified; unmeasured | [initial standup](evidence/initial-standup.json) |
| workload lane | Sampling policy specified; unmeasured | [initial standup](evidence/initial-standup.json) |
| Verification scaffold | Present; local test suite and quality gate run on demand | [scaffold verification](evidence/scaffold-verification.json) |

No lane has been exercised against a live model and no model score exists.

## Verification

Prerequisites: `uv` and `just`. Run from the repository root:

```bash
uv sync
uv run pytest
just quality
uv run you-bench cyber run --help
```

The cyber lane tests run offline against a fake provider and make no model call. A live `cyber run` or `cyber compare` needs an OpenAI-compatible endpoint supplied with `--base-url`; no such run is recorded here. Verification is local only. This project does not use GitHub Actions.

## Repository layout

| Path | Contents |
| --- | --- |
| `AGENTS.md` | Canonical agent instructions and boundaries. |
| `CLAUDE.md` | Contract: relative symlink whose target is exactly `AGENTS.md`. |
| `CONTRIBUTING.md` | Code standards, work records, checks, and result reuse. |
| `docs/architecture.md` | Philosophy, ownership, open choices, work log, and preserved contracts. |
| `evidence/` | Sanitized, human-authored receipts. |
| `src/you_bench/` | Package: CLI, providers, scoring, receipts, and the cyber lane. |
| `benchmarks/cyber/suites/` | Contained cyber suites; `initial.json` holds the 12 defensive cases. |
| `lanes/`, `providers/`, `cases/`, `scoring/` | Planned surfaces for the remaining lanes; not present yet. |

## Public-repo safety

This is a public repository. Do not add credentials, absolute home paths, private tool manifests, private provider configuration, or unsanitized receipts. Every published receipt is sanitized. See [AGENTS.md](AGENTS.md) for the hard rules.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing code or evidence. Architectural decisions and their evidence gates live in [docs/architecture.md](docs/architecture.md).
