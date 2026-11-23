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
| Publication sanitization | Deny by default. Only allowlisted fields leave a run directory; receipts are sanitized before staging; uncertain data is withheld as a non-claim. No sanitizer is implemented yet. | A sanitizer plus adversarial fixtures clean representative receipts with zero credentials, absolute home paths, private manifest data, host identifiers, or uncleared case content; an independent reviewer samples the published evidence. |
| GLM-5.4 route pinning | The cyber lane compares GLM-5.4 against GLM-5.3 through the operator's live provider route. Every run records the requested model, served model, and route evidence. Private route configuration stays outside the repository. No route has been exercised. | Consecutive dry runs resolve both models to the intended versions with served-model evidence; a route change or fallback creates an explicit receipt marker and either invalidates the comparison or records the route as a covariate. |
| Cyber fixture policy | Defensive capability only. Fixtures are contained and reproducible, with no live targets, real credentials, destructive actions, or evasion payloads. Fixture provenance and license are recorded before inclusion. | Security review confirms each fixture is defensive-only and contained; each has provenance, deterministic setup, and a contamination note. Fixtures that cannot meet this gate are excluded, not weakened. |
| VM adapter selection | Reuse the omni-use episode contract and target a VM desktop adapter. The hypervisor or VM tooling is not selected, and the host desktop is never a target. | One omni-use episode runs end to end on a disposable VM image, captures observable state, tears down deterministically, and records image identity, version, and timing. Selection follows that spike. |
| Workload holdout rotation | Sample real day-to-day tasks with contamination control. Do not freeze a secret test set and do not publish evaluated task content without explicit clearance. Rotation uses documented time windows; published material defaults to methodology and sanitized aggregates. | A sampling frame, exclusion policy, and rotation cadence exist; an audit shows evaluated tasks are not published or reused for tuning before rotation, and that new samples enter through the documented process. |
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
