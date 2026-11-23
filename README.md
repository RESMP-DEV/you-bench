# you-bench

you-bench is a public, evolving benchmark for measuring models against the operator's live tooling. Instead of freezing a single harness, it constructs lanes from the tools already in use, so every new model can be measured against the same infrastructure the operator relies on.

## Lanes

| Lane | What it measures | Current status |
| --- | --- | --- |
| toolbelt | Tool use through the existing toolbelt-bench project | Proposed. No adapter in this repository yet. Not measured. |
| cyber | Defensive capability, initially GLM-5.4 compared with GLM-5.3, on contained fixtures | Proposed. No fixtures or adapter yet. Not measured. |
| computer-use | Desktop computer use through the omni-use episode contract, targeting a VM desktop adapter | Contract specified. Adapter not landed in this repository. Not measured. |
| workload | Real day-to-day tasks, sampled with contamination control and holdout rotation | Sampling policy specified. No sampler or adapter yet. Not measured. |

All four lanes arrive in later commits. None is implemented in this repository yet, so none is labeled implemented-but-not-yet-measured. In particular, computer-use reuses the existing omni-use episode contract and workload has a specified sampling approach, but neither lane has an adapter or a run here. They earn "implemented, not yet measured" only after their adapter commits land and an end-to-end exercise passes without producing a published score.

## Status and evidence

| Surface | Status | Evidence |
| --- | --- | --- |
| Documentation standup | Complete | [evidence/initial-standup.json](evidence/initial-standup.json) |
| toolbelt lane | Proposed; unmeasured | [initial standup](evidence/initial-standup.json) |
| cyber lane | Proposed; unmeasured | [initial standup](evidence/initial-standup.json) |
| computer-use lane | Contract specified; unmeasured | [initial standup](evidence/initial-standup.json) |
| workload lane | Sampling policy specified; unmeasured | [initial standup](evidence/initial-standup.json) |
| Verification scaffold | Not yet present; commands below are contractual | [initial standup](evidence/initial-standup.json) |

No lane receipt exists yet and no model score exists yet.

## Verification

Prerequisites: `uv` and `just`. Once the Python scaffold lands, run:

```bash
uv sync
uv run pytest
just quality
```

The current commit is documentation-only and does not yet contain `pyproject.toml`, the test suite, or the `justfile`, so these commands are not runnable here. Do not record them as passing before the scaffold and checks exist. Documentation-only validation covers the evidence JSON parse, the `CLAUDE.md` symlink, public-repo sanitization, and the absence of workflow files.

Verification is local only. This project does not use GitHub Actions.

## Repository layout

| Path | Contents |
| --- | --- |
| `AGENTS.md` | Canonical agent instructions and boundaries. |
| `CLAUDE.md` | Contract: relative symlink whose target is exactly `AGENTS.md`. |
| `CONTRIBUTING.md` | Code standards, work records, checks, and result reuse. |
| `docs/architecture.md` | Philosophy, ownership, open choices, work log, and preserved contracts. |
| `evidence/` | Sanitized, human-authored receipts. |
| `lanes/`, `providers/`, `cases/`, `scoring/` | Planned implementation surfaces; not present yet. |

## Public-repo safety

This is a public repository. Do not add credentials, absolute home paths, private tool manifests, private provider configuration, or unsanitized receipts. Every published receipt is sanitized. See [AGENTS.md](AGENTS.md) for the hard rules.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing code or evidence. Architectural decisions and their evidence gates live in [docs/architecture.md](docs/architecture.md).
