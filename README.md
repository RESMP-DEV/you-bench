# you-bench

you-bench is a public, evolving benchmark for measuring models against the operator's live tooling. Instead of freezing a single harness, it constructs lanes from the tools already in use, so every new model can be measured against the same infrastructure the operator relies on.

## Lanes

| Lane | What it measures | Current status |
| --- | --- | --- |
| toolbelt | Tool use through the existing toolbelt-bench project | Implemented and exercised against the live operator inventory: a snapshot recorded 123 tools with 0 entries not ok and inventory digest `39a61736dd37`. The external benchmark has not yet been run against a live model. |
| cyber | Defensive capability, initially GLM-5.4 compared with GLM-5.3, on contained fixtures | Implemented and measured once per arm. At `2026-11-23T07:02:38Z` GLM-5.4 passed 9 of 12 scored cases and GLM-5.3 passed 7 of 9, both with 0 refusals and no paired regression. Receipt: [evidence](evidence/cyber-compare-2026-11-22.json). |
| computer-use | Screen understanding and desktop computer use through the omni-use episode contract, targeting a VM desktop adapter | Implemented with a synthetic screen-understanding suite and measured once on GLM-5.4, which passed 4 of the 5 cases it actually served. The VM desktop adapter remains proposed. Receipt: [evidence](evidence/computer-use-run-2026-11-22.json). |
| workload | Real day-to-day tasks, sampled with contamination control and holdout rotation | Implemented and exercised on a private corpus of 1346 local records: 60 sanitized records sampled with seed 20261122, audited clean, and split into 739 evaluation and 607 published-safe records across 2 rotation windows with a digest-only manifest. |

Every lane is implemented, covered by offline tests, and has now been run once against live state. The computer-use lane mirrors the omni-use episode contract for synthetic screen understanding; its VM desktop adapter remains proposed and no real application has been driven. The toolbelt lane snapshots the live `ah` inventory with sanitized fields and wraps the external toolbelt-bench project as a pinned subprocess without importing or vendoring it. The workload lane ships a weighted sampling frame, a deterministic sanitizer, a reproducible weighted sampler, a digest-only holdout manifest, and a credential and path audit; it has read a private local corpus, and no evaluated task text is published.

One measured operational constraint belongs here because it changes how any run must be read. The Z.AI coding plan has a rolling 5-hour usage window. While that window is spent the local router substitutes another model, so a naive run measures the wrong model. Both live lanes now compare the served model against the requested route, mark a substituted case as skipped instead of scoring it, and record the window reset time. The run that proved this is recorded in [evidence](evidence/cyber-compare-quota-exhausted-2026-11-23.json).

## Status and evidence

| Surface | Status | Evidence |
| --- | --- | --- |
| Documentation standup | Complete | [evidence/initial-standup.json](evidence/initial-standup.json) |
| toolbelt lane | Implemented; live inventory snapshot recorded; external benchmark not yet run against a live model | [tests](scripts/tests/test_toolbelt.py) |
| cyber lane | Implemented and measured once per arm | [suite](benchmarks/cyber/suites/initial.json), [tests](scripts/tests/test_cyber.py), [receipt](evidence/cyber-compare-2026-11-22.json) |
| computer-use lane | Implemented and measured once on synthetic screens; VM desktop adapter remains proposed | [suite](benchmarks/computer-use/suites/initial.json), [tests](scripts/tests/test_computer_use.py), [receipt](evidence/computer-use-run-2026-11-22.json) |
| workload lane | Implemented and exercised on a private corpus; digest-only holdout manifest | [frame](benchmarks/workload/frame.json), [tests](scripts/tests/test_workload.py) |
| Verification scaffold | Present; local test suite and quality gate run on demand | [scaffold verification](evidence/scaffold-verification.json) |

Each lane has been run once. A model score exists only for the cyber and computer-use lanes, on small synthetic suites, with keyword grading; it is not a repeated measurement and not a certification.

## Verification

Prerequisites: `uv` and `just`. Run from the repository root:

```bash
uv sync
uv run pytest
just quality
uv run you-bench cyber run --help
uv run you-bench computer-use run --help
uv run you-bench toolbelt --help
uv run you-bench workload --help
```

The cyber lane tests and the computer-use lane tests run offline against fake providers and make no model call. The computer-use tests render deterministic PNGs from the synthetic suite with a stdlib-only encoder. The toolbelt tests use a fake subprocess runner, so they make no `ah` call and run no toolbelt-bench process. The workload tests build synthetic JSONL corpora under temporary directories and make no model call; no real transcript is read. The workload `sample` and `holdout` commands write only under `build/` unless `--allow-outside-build` is passed, and `audit` reports finding kinds without reprinting the credential or identifier. A live `cyber run`, `cyber compare`, or `computer-use run` needs an OpenAI-compatible endpoint supplied with `--base-url`; a live `toolbelt run-benchmark` needs a toolbelt-bench checkout configured through `--bench-root` or `YOU_BENCH_TOOLBELT_BENCH_ROOT`. No such run is recorded here. Verification is local only. This project does not use GitHub Actions.

## Repository layout

| Path | Contents |
| --- | --- |
| `AGENTS.md` | Canonical agent instructions and boundaries. |
| `CLAUDE.md` | Contract: relative symlink whose target is exactly `AGENTS.md`. |
| `CONTRIBUTING.md` | Code standards, work records, checks, and result reuse. |
| `docs/architecture.md` | Philosophy, ownership, open choices, work log, and preserved contracts. |
| `evidence/` | Sanitized, human-authored receipts. |
| `src/you_bench/` | Package: CLI, providers, scoring, receipts, and the cyber, computer-use, toolbelt, and workload lanes. |
| `benchmarks/cyber/suites/` | Contained cyber suites; `initial.json` holds the 12 defensive cases. |
| `benchmarks/computer-use/suites/` | Contained computer-use suites; `initial.json` holds the 8 synthetic screen-understanding cases. |
| `benchmarks/workload/frame.json` | Workload sampling frame: six weighted domains and the holdout rotation policy. |
| `lanes/`, `providers/`, `cases/`, `scoring/` | Planned surfaces for future lane adapters; not present yet. |

## Public-repo safety

This is a public repository. Do not add credentials, absolute home paths, private tool manifests, private provider configuration, or unsanitized receipts. Every published receipt is sanitized. Workload corpora are private inputs: sanitized samples stay under ignored `build/` state, the holdout manifest carries digests and aggregates only, and evaluated sample text is never published. See [AGENTS.md](AGENTS.md) for the hard rules.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing code or evidence. Architectural decisions and their evidence gates live in [docs/architecture.md](docs/architecture.md).

## Related benchmarks

- [KernelBench Leaderboard](https://kernelbench.com) — independent, reward-hack audited GPU kernel and CUDA optimization benchmark (Mega and CUDA decks).
