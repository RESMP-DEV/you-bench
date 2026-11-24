# you-bench

you-bench is a public, evolving benchmark for measuring models against the operator's live tooling. Instead of freezing a single harness, it constructs lanes from the tools already in use, so every new model can be measured against the same infrastructure the operator relies on.

## Lanes

| Lane | What it measures | Current status |
| --- | --- | --- |
| toolbelt | Tool use through the existing toolbelt-bench project | Implemented and exercised against the live operator inventory: a snapshot recorded 123 tools with 0 entries not ok and inventory digest `39a61736dd37`. The external benchmark has not yet been run against a live model. |
| cyber | Defensive capability on contained fixtures, initially GLM-5.4 against GLM-5.3 and now against harness-served Gemini 4 and Claude models | Measured on four arms. GLM-5.4 passed 7 of 12 against Gemini 4 Neon, which also passed 7 of 12 with an identical per-case pattern, so the 12-case keyword suite saturates and cannot separate the two. GLM-5.4 passed 6 of 12 against Gemini 4 Hydrogen's 7 of 12, and 6 of 12 against Claude Opus 5.5 through the Claude Code harness. Receipts: [Neon](evidence/cyber-compare-glm54-vs-neon-2026-11-23.json), [Hydrogen](evidence/cyber-compare-glm54-vs-hydrogen-2026-11-23.json), [Opus 5.5](evidence/cyber-compare-glm54-vs-opus55-2026-11-23.json), [GLM-5.3](evidence/cyber-compare-2026-11-22.json). |
| computer-use | Screen understanding and desktop computer use through the omni-use episode contract, targeting a VM desktop adapter | Implemented with a synthetic screen-understanding suite. GLM-5.4 and Gemini 4 Neon both passed all 8 cases, each served by its requested model, so the synthetic suite also saturates. The VM desktop adapter remains proposed. Receipts: [GLM-5.4](evidence/computer-use-glm54-2026-11-23.json), [Neon](evidence/computer-use-neon-2026-11-23.json). |
| workload | Real day-to-day tasks, sampled with contamination control and holdout rotation | Implemented and exercised on a private corpus of 1346 local records: 60 sanitized records sampled with seed 20261122, audited clean, and split into 739 evaluation and 607 published-safe records across 2 rotation windows with a digest-only manifest. |

Every lane is implemented, covered by offline tests, and has been run against live state. The cyber and computer-use lanes have now run several times each, across three provider kinds, and both saturate at their current difficulty. The computer-use lane mirrors the omni-use episode contract for synthetic screen understanding; its VM desktop adapter remains proposed and no real application has been driven. The toolbelt lane snapshots the live `ah` inventory with sanitized fields and wraps the external toolbelt-bench project as a pinned subprocess without importing or vendoring it. The workload lane ships a weighted sampling frame, a deterministic sanitizer, a reproducible weighted sampler, a digest-only holdout manifest, and a credential and path audit; it has read a private local corpus, and no evaluated task text is published.

One measured operational constraint belongs here because it changes how any run must be read. The Z.AI coding plan has a rolling 5-hour usage window. While that window is spent the local router substitutes another model, so a naive run measures the wrong model. Both live lanes now compare the served model against the requested route, mark a substituted case as skipped instead of scoring it, and record the window reset time. The run that proved this is recorded in [evidence](evidence/cyber-compare-quota-exhausted-2026-11-23.json).

## Provider kinds and harness arms

Every lane arm runs through one of three provider kinds. `openai` calls an OpenAI-compatible chat endpoint directly and is the control arm, because nothing but the request and the response sits between the case and the model. `agy` drives the Antigravity CLI for the Gemini 4 tiers, and `claude-code` drives the Claude Code CLI for the Opus and Sonnet tiers. Those two are harness arms: the client injects its own system prompt, owns the turn and tool policy, and reads a rendered image from disk when the case carries pixels. A harness arm measures the harness as much as the model, so receipts carry `provider_kind` per arm and the harness non-claims, and the raw `openai` arm stays in every comparison as the control.

Served-model telemetry differs by kind and is recorded rather than assumed. The `openai` kind reads the model field of the completion response. The `agy` kind reads the `model` reported by the CLI's own `init` event. The `claude-code` kind reads the `modelUsage` keys of the CLI's result document. The requested route is compared with the served model on every case, and a mismatch is recorded as a skipped case instead of a score.

## GLM-5.4 public evidence snapshot

The public evidence for GLM-5.4 is thin on launch day and this repository records the gap rather than filling it. Zhipu published a research post on the Loop Transformer architecture and a model card that adds visual understanding, but no benchmark table; a technical report is promised. One independent run exists, AICodeKing's KingBench 4, where GLM-5.4 scored 33.2 of 60 (55.3 percent) at max effort, seventh of nineteen models and the best open-weight result in that field, behind Gemini 4 Neon among other closed models. The full quote-level snapshot with source URLs is [evidence](evidence/research-glm54-public-2026-11-23.json).

## Status and evidence

| Surface | Status | Evidence |
| --- | --- | --- |
| Documentation standup | Complete | [evidence/initial-standup.json](evidence/initial-standup.json) |
| toolbelt lane | Implemented; live inventory snapshot recorded; external benchmark not yet run against a live model | [tests](scripts/tests/test_toolbelt.py) |
| cyber lane | Implemented and measured on four arms across three provider kinds | [suite](benchmarks/cyber/suites/initial.json), [tests](scripts/tests/test_cyber.py), [provider tests](scripts/tests/test_harness_providers.py) |
| computer-use lane | Measured twice on synthetic screens, both saturated at 8 of 8; VM desktop adapter remains proposed | [suite](benchmarks/computer-use/suites/initial.json), [tests](scripts/tests/test_computer_use.py) |
| GLM-5.4 public evidence | Snapshot recorded with quote-level sources; no independent scorecard existed at retrieval | [snapshot](evidence/research-glm54-public-2026-11-23.json) |
| workload lane | Implemented and exercised on a private corpus; digest-only holdout manifest | [frame](benchmarks/workload/frame.json), [tests](scripts/tests/test_workload.py) |
| Verification scaffold | Present; local test suite and quality gate run on demand | [scaffold verification](evidence/scaffold-verification.json) |

A model score exists only for the cyber and computer-use lanes, on small synthetic suites, with keyword grading. The cyber suite has four paired runs on 2026-11-23 and the computer-use suite has two single-arm runs; both saturate at their current difficulty, so neither separates frontier models and neither result is a certification.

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

Live arms select their provider kind explicitly, so a raw-API control and a harness arm can share one paired run:

```bash
uv run you-bench cyber compare --base-url <coding-endpoint> --api-key-env ZAI_API_KEY \
  --provider-a openai --model-a glm-5.4 \
  --provider-b agy --model-b gemini-4-neon-high --pace-seconds 10
uv run you-bench cyber compare --base-url <coding-endpoint> --api-key-env ZAI_API_KEY \
  --provider-a openai --model-a glm-5.4 \
  --provider-b claude-code --model-b claude-opus-5-5 --pace-seconds 10
uv run you-bench computer-use run --provider agy --model gemini-4-neon-high
```

`--provider-a`, `--provider-b`, and `--provider` accept `openai`, `agy`, and `claude-code`. `--base-url` is required only for an `openai` arm and is omitted for harness arms.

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
