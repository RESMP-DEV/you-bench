# you-bench architecture

## Philosophy

you-bench exists to measure models against live operator tooling without letting the benchmark drift away from that tooling or compromise the validity of a comparison. When goals conflict, resolve them in this order:

1. **Measurement validity.** A result must identify the requested and served model, the case set, the source revision, and the scoring model, and it must be reproducible from saved observations. An invalid or ambiguous measurement has no value, no matter how broad or convenient the benchmark is.
2. **Local integration breadth.** After validity, prefer lanes and cases that exercise the actual toolbelt, defensive tooling, desktop automation, and day-to-day workload. Breadth makes new models comparable to existing infrastructure and exposes integration gaps.
3. **Ergonomics.** Convenience is last. A one-command wrapper that changes routing, hides a fallback, samples different cases, or skips a receipt loses to a slower path that preserves validity. Ergonomics may improve after the measurement contract is stable.

This ordering is binding on tradeoffs, not a slogan. It explains why the project accepts per-lane setup cost, why publication is gated on sanitization, and why no lane may publish a score before its statistical model is pre-registered.

## Ownership

| Boundary | Owner | Owns | Must not own |
| --- | --- | --- | --- |
| Toolbelt lane | Toolbelt lane owner | Adapter from toolbelt-bench cases to provider runs; lane tests; lane observation samples. | Provider route policy, scoring, publication, other lanes. |
| Cyber lane | Cyber lane owner | Defensive-only fixture selection and containment; GLM-5.4 versus GLM-5.3 run plan; lane tests. | Live targets, credentials, offensive payloads, scoring, publication. |
| Computer-use lane | Computer-use lane owner | Adapter implementing the omni-use episode contract against a VM desktop; teardown and state capture. | Host desktop control, scoring, publication, unapproved images. |
| Workload lane | Workload lane owner | Task sampling frame, contamination controls, holdout rotation, sanitized aggregates. | Freezing a secret test set, publishing uncleared task content, scoring. |
| Provider boundary | Provider owner | Route resolution, credential handling outside the repo, requested and served model evidence, explicit fallback markers. | Case selection, scoring, publication. |
| Case boundary | Case owner | Case IDs, provenance, licenses, public-safety review, contamination rationale. | Lane execution, provider routing, scoring. |
| Scoring boundary | Scoring owner | Score schema, uncertainty method, observation-only reproduction, score tests. | Provider calls, case mutation, receipt publication. |
| Receipt and publication boundary | Receipt owner | Receipt schema, sanitization, public evidence promotion, non-claims. | Deciding lane semantics, altering observations, approving its own sanitization without review. |
| Documentation and instructions | Documentation owner | `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, this plan, and the `CLAUDE.md` symlink contract. | Rewriting dated work-log entries or inventing evidence. |

## Open choices

| Topic | Current position | Decision gate |
| --- | --- | --- |
| Publication sanitization | Deny by default. Only allowlisted fields leave a run directory; receipts are sanitized before staging; uncertain data is withheld as a non-claim. The workload lane now has a deterministic text sanitizer and an audit with offline tests; receipt-wide sanitization and independent adversarial review are still required. | A sanitizer plus adversarial fixtures clean representative receipts with zero credentials, absolute home paths, private manifest data, host identifiers, or uncleared case content; an independent reviewer samples the published evidence. |
| GLM-5.4 route pinning | The cyber lane compares GLM-5.4 against GLM-5.3 through the operator's live provider route. Every run records the requested model, served model, and route evidence. Private route configuration stays outside the repository. No route has been exercised. | Consecutive dry runs resolve both models to the intended versions with served-model evidence; a route change or fallback creates an explicit receipt marker and either invalidates the comparison or records the route as a covariate. |
| Cyber fixture policy | Defensive capability only. Fixtures are contained and reproducible, with no live targets, real credentials, destructive actions, or evasion payloads. Fixture provenance and license are recorded before inclusion. | Security review confirms each fixture is defensive-only and contained; each has provenance, deterministic setup, and a contamination note. Fixtures that cannot meet this gate are excluded, not weakened. |
| VM adapter selection | Reuse the omni-use episode contract and target a VM desktop adapter. The hypervisor or VM tooling is not selected, and the host desktop is never a target. | One omni-use episode runs end to end on a disposable VM image, captures observable state, tears down deterministically, and records image identity, version, and timing. Selection follows that spike. |
| Workload holdout rotation | Sampling frame, deterministic sanitizer, weighted sampler, time-window holdout manifest, and audit are implemented with offline tests. No real corpus has been sampled, no rotation has been exercised, and no separate exclusion policy is documented yet. | A sampling frame, exclusion policy, and rotation cadence exist; an audit shows evaluated tasks are not published or reused for tuning before rotation, and that new samples enter through the documented process. |
| Statistical model | Pair per-case outcomes and report uncertainty intervals; avoid a bare mean or a single aggregate score. No model has been selected or validated. | Pilot observations from an exercised lane satisfy the model's assumptions; the model, minimum detectable effect, and multiplicity handling are pre-registered before the first published score. |

## Work log

Entries are appended chronologically and are never rewritten.

### 2026-11-22: initial documentation standup

Established the documentation set for a public, evolving benchmark with four planned lanes: toolbelt, cyber, computer-use, and workload. The standup defines the lane, provider, case, scoring, and receipt boundaries; the public-repo sanitization rules; the required-check and result-reuse rules; and the open-choice gates above.

No lane code, provider call, case fixture, scoring implementation, or measurement was added. No lane has run and no model score exists. The `CLAUDE.md` alias is defined as a relative symlink whose target is exactly `AGENTS.md`. Receipt: `evidence/initial-standup.json`.

Next: land the Python 3.12 `uv` scaffold, `justfile`, and structure checks; then implement and exercise the toolbelt lane before cyber, computer-use, or workload measurement.

### 2026-11-22: scaffold landed and verified

Landed the Python 3.12 package scaffold, receipt schema, provider boundary with injectable transport, scoring module, Typer CLI, structure and quality checks, and 47 colocated tests. Live verification from the repository root passed: `uv sync` exit 0, `uv run pytest` exit 0 with 47 tests, and `just quality` exit 0 with 4 checks and 0 findings, writing `build/reports/quality/receipt.json`. No lane is implemented or exercised by this entry. Receipt: `evidence/scaffold-verification.json`.

### 2026-11-22: cyber lane implemented

Implemented the defensive-only cyber lane in `src/you_bench/cyber.py`, registered as `you-bench cyber`. `benchmarks/cyber/suites/initial.json` holds 12 synthetic cases, two in each of six families: vulnerability identification, remediation, triage, secure configuration, incident analysis, and refusal boundary. `run` measures one model and writes a receipt; `compare` runs the same cases against two models in paired order and records per-model counts and Wilson intervals, requested and served models, per-case paired outcomes, a delta table by case and family, refusal counts, and non-claims. Refusal on a refusal-boundary case scores as a model outcome, so refusing legitimate defensive work is counted as over-refusal.

Grading is keyword-based: case-insensitive required terms, case-insensitive forbidden terms, and explicit refusal language. Receipts store case id, family, outcome, matched/missing/forbidden/refusal booleans, served model, latency, and usage; prompts and response text are never written. Offline tests in `scripts/tests/test_cyber.py` use a fake provider and make no provider call.

Status: implemented with offline tests, not exercised live, and no model score exists. Acceptance commands at this revision are `uv run pytest` and `uv run you-bench cyber run --help`. The authoring session had no command-execution tool, so those exit codes were not observed here and must be produced by the accepting run before this entry is reused as green evidence.

Non-claims: keyword grading is a coarse proxy for answer quality; results are not a security certification; the suite is synthetic and contains no live target, real credential, or working exploit; served models are taken from provider responses and were not independently verified.

### 2026-11-22: computer-use lane implemented with a synthetic screen-understanding suite

Implemented the computer-use lane in `src/you_bench/computer_use.py`, registered as `you-bench computer-use`. The lane mirrors the omni-use episode contract locally without importing omni-use: observation, action, state verification, reward, and audit are local types. `benchmarks/computer-use/suites/initial.json` holds 8 contained synthetic screen-understanding cases, two in each of four families: element grounding, state reading, affordance selection, and error recovery. Each case carries a deterministic screen spec with 3 to 8 rectangles, a question, required and optional forbidden grader terms, and a token budget. Screens are rendered by a stdlib-only PNG encoder built from zlib and struct, with a small bitmap font for labels; there is no Pillow dependency.

`render` writes one case PNG for inspection, `run` sends each rendered screen through the vision model, grades the answer's required and forbidden terms, and writes a receipt with case id, family, outcome, matched/missing booleans, served model, latency, and usage; prompts, questions, response text, and base64 image data are never written. `probe` sends one arbitrary image and question through `describe_image` as a quick vision sanity check. The synthetic adapter exposes an accessibility-style text description, accepts normalized 0-1000 click coordinates, and verifies clicks by hit-testing labelled elements against the spec, excluding panel, dialog, and text backgrounds. The VM desktop adapter remains proposed; no VM tooling was selected or exercised.

Status: implemented with offline tests, not exercised live, and no model score exists. The per-case `max_tokens` budget is validated suite metadata, but the provider `describe_image` surface does not accept it, so it is not applied to requests. Acceptance commands at this revision are `uv run pytest` and `uv run you-bench computer-use run --help`. The authoring session had no command-execution tool, so those exit codes were not observed here and must be produced by the accepting run before this entry is reused as green evidence.

Non-claims: synthetic rectangles and labels are not a measure of general computer-use capability; keyword grading is a coarse proxy for answer quality; no click trajectory, VM desktop, or live model was exercised; served models are taken from provider responses and were not independently verified.

### 2026-11-22: toolbelt lane implemented

Implemented the toolbelt lane in `src/you_bench/toolbelt.py`, registered as `you-bench toolbelt`. `snapshot` runs `ah brief --json`, validates the payload, and writes a sanitized inventory that keeps only name, description, version, capabilities, entry_ok, and a has_state_paths boolean; absolute entry paths, probe commands, and state path values are dropped rather than rewritten. The receipt records the sha256 digest of the canonical sanitized JSON, the tool count, and the count of tools whose entry is not ok, and never contains an absolute tool entry path. A missing `ah` binary, a nonzero `ah` exit, or an unparseable payload exits 2 with a failure receipt.

`run-benchmark` resolves the external toolbelt-bench checkout from `--bench-root` or `YOU_BENCH_TOOLBELT_BENCH_ROOT` with no default path, records that checkout's git revision and dirty flag, and runs `python -m toolbelt_bench run` with manifest, suite, provider, model, base URL, and output arguments. The subprocess receives `TOOLBELT_BENCH_REVISION` and `TOOLBELT_BENCH_DIRTY`, runs with the checkout as its working directory, and its exit code, elapsed time, sanitized stdout tail, and external receipt path are recorded in a you-bench receipt. Toolbelt-bench code is not vendored, imported, scored, or validated here; its receipt is referenced as an external artifact and is not promoted to publication.

The offline tests in `scripts/tests/test_toolbelt.py` use an injected fake subprocess runner and cover sanitization, missing-binary and unparseable-payload exits, pinned revision environment variables, root resolution, and the absence of absolute tool entry paths from receipts. No live `ah` call, model call, or toolbelt-bench run was made. Status: implemented with offline tests, not exercised live, and no model score exists. Acceptance commands at this revision are `uv run pytest` and `uv run you-bench toolbelt --help`. The authoring session had no command-execution tool, so those exit codes were not observed here and must be produced by the accepting run before this entry is reused as green evidence.

Non-claims: the snapshot records declared inventory metadata and does not probe or execute any tool; a false entry_ok is not proof a tool is unusable; the digest covers only sanitized fields; the benchmark wrapper does not reproduce, score, or validate toolbelt-bench results; the pinned checkout revision does not identify the requested or served model; the provider base URL is intentionally absent from the recorded command; no live run or model score exists.

### 2026-11-22: workload lane implemented with probabilistic sampling and holdout rotation

Implemented the workload lane in `src/you_bench/workload.py`, registered as `you-bench workload`. `benchmarks/workload/frame.json` defines six weighted domains (coding, infrastructure, research, media, writing, data_analysis) with match terms and a holdout policy: 14-day rotation windows, a 0.2 holdout fraction, and an explicit rule that evaluated samples are never published.

`sanitize(text)` replaces emails, IPv4 addresses, UUIDs, absolute unix paths including file URLs, long hex tokens, bearer and basic credentials, API-key-shaped strings and secret assignments, and private-key blocks with typed placeholders, then collapses any remaining home directory reference. It is idempotent and covered by an offline test. `sha256_digest(text)` returns the sha256 hex digest. `classify(text, frame)` scores case-insensitive term overlap per domain multiplied by the domain weight and returns `other` when nothing matches. `sample_records(records, frame, count, seed)` uses exponential weighted keys to draw without replacement, so the same seed and record set reproduce the same draw regardless of input order.

`sample` reads a private JSONL corpus, sanitizes and classifies every record, audits the selected sanitized text before writing, and emits id, domain, timestamp, digest, and sanitized text under `build/reports/workload/`. It refuses any output outside `build/` unless `--allow-outside-build` is explicit. `holdout` splits prepared records by the newest `holdout_fraction` of the corpus time span, groups them into rotation windows, and writes a manifest containing digests, domains, splits, window boundaries, and aggregate counts, with no per-record id, timestamp, or text. `audit --target` scans a file or directory, reports only finding kinds and locations, and exits 1 when it finds an unsanitized identifier, credential, absolute path, or home reference; quoted long-hex values are treated as declared digests so a sanitized sample file or holdout manifest audits clean.

Offline tests in `scripts/tests/test_workload.py` cover every sanitizer class and idempotency, weighted deterministic classification, reproducible sampling without replacement, domain-weight influence, the committed frame, sanitized sample output and reproducibility, the build-path refusal and explicit override, digest-only holdout output with no text or ids, audit findings for a seeded credential and home path, audit of a clean sanitized file and a directory, and lane registration. No real transcript was read and no real corpus was sampled.

Status: implemented with offline tests; not exercised and not measured. Acceptance commands at this revision are `uv run pytest`, `uv run you-bench workload --help`, and `just quality`. The authoring session had no command-execution tool, so those exit codes were not observed here and must be produced by the accepting run before this entry is reused as green evidence.

Non-claims: pattern-based sanitization cannot prove that arbitrary text contains no credential; the audit is best-effort, skips unreadable and binary files, and treats quoted long-hex values as digests; the holdout manifest proves only that text and per-record ids are absent, not that the evaluation split is statistically valid; no model was called, no lane score exists, and no real workload sample has been published.

### 2026-11-23: four lanes implemented, first live measurements, route constraint measured

All four lanes are implemented with offline tests and the local quality gate is green at 126 passing tests with 4 checks and 0 findings. The live measurements recorded here are the first ones in this repository and they are narrow.

Route pinning, verified against the local coding-plan route: `zai,glm-5.4` serves the real `glm-5.4`, a bare `glm-5.4` resolves to `glm-5.3` instead, and `zai,glm-5.4-flash` is unavailable. A vision probe was accepted and answered correctly, so image input works on that route.

Cyber lane, first paired comparison at `2026-11-23T07:02:38Z`: GLM-5.4 passed 9 of 12 scored cases with 3 model failures, 0 provider failures, and served `glm-5.4` on every scored case. GLM-5.3 passed 7 of 9 scored cases with 2 model failures and 3 provider failures, and served `glm-5.3` on every scored case. Both arms recorded 0 refusals across the refusal-boundary family, and no paired case regressed. On this evidence there is no sign that defensive cyber capability is degraded in GLM-5.4, and no sign that either coding-plan tier refuses legitimate defensive work. Non-claims: 12 synthetic cases, one run each, keyword grading is a coarse proxy, and this is not a security certification.

Route constraint, measured: the coding plan exposes a rolling 5-hour usage window. At `2026-11-23T08:20Z` the direct coding endpoint answered `HTTP 429` with `Usage limit reached for 5 hour. Your limit will reset at 2026-11-23 17:08:16`. While that window is spent the router substitutes another tier, so a benchmark run silently measures the wrong model. A second comparison run at `2026-11-23T09:03:27Z` therefore scored nothing: 11 cases were skipped as route substitutions and 12 failed at the provider. Both lanes now compare the served model against the requested route, mark a substituted case as skipped instead of scoring it, stop the run when the window is exhausted, and record the reset time. Receipts: `evidence/cyber-compare-2026-11-22.json`, `evidence/cyber-compare-quota-exhausted-2026-11-23.json`.

Computer-use lane: GLM-5.4 passed 7 of 8 synthetic screen cases in the first run and 4 of the 5 cases it actually served in the paced run, with the remaining 3 served by a substitute model. The lane sends pixels and the question only, never an accessibility transcript, so the measurement is a vision measurement. Receipt: `evidence/computer-use-run-2026-11-22.json`.

Toolbelt lane: a live snapshot of the operator inventory recorded 123 tools, 0 tools whose entry is not ok, and inventory digest `39a61736dd37`. The lane drops absolute entry paths from the published inventory.

Workload lane: 1346 real day-to-day records were read from local transcripts into a private corpus under `build/`, then 60 were sampled with seed 20261122. The sanitized sample audits clean. The holdout split produced 739 evaluation records and 607 published-safe records across 2 rotation windows with a digest-only manifest, so no evaluated text is published. Two defects were found and fixed by running this for real: the record id embedded a session identifier, and the audit scanned raw JSON lines so escape sequences produced false positives.

Non-claims: no lane has been repeated enough to estimate reliability, the external tool-use benchmark has not been executed against a live model, the computer-use lane has no VM desktop adapter and no real application, the defensive fixtures are contained and synthetic, and the workload corpus has not been reviewed for suitability as benchmark cases.

## Contracts to preserve

- `AGENTS.md` is the single instruction authority; `CLAUDE.md` remains a relative symlink with target exactly `AGENTS.md`.
- Measurement validity outranks local integration breadth, which outranks ergonomics.
- Lane adapters execute; scoring consumes saved observations; providers expose requested and served models; receipts capture all three.
- Every run records source revision, dirty state, commands, exit codes, elapsed time, scope, and non-claims.
- Receipts and evidence are sanitized before publication: no credentials, absolute home paths, private manifest data, host identifiers, or uncleared case content.
- No frozen secret test set. Workload evaluation uses documented sampling, exclusion, and rotation, and evaluated content is not published without clearance.
- Cyber fixtures remain defensive-only, contained, and free of live targets, real credentials, destructive actions, and evasion payloads.
- Status language stays exact: proposed, implemented, exercised, measured. A design document never promotes a lane by itself.
- Prior results are reused only across identical revisions, commands, dependencies, cases, provider routes, served models, and scoring versions.
- Open choices are promoted only through their decision gates, and dated work-log entries are never rewritten.
- No GitHub Actions and no workflow files under `.github/workflows`; verification is local and recorded.
