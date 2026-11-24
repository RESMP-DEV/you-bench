# you-bench agent instructions

<purpose_and_scope>
you-bench is a public, evolving benchmark that measures models against the operator's live tooling. It constructs lanes from that tooling dynamically, so every new model is compared with the existing infrastructure instead of a frozen harness.

This file is the only instruction authority for the repository. `CLAUDE.md` must remain a relative symlink whose target is exactly `AGENTS.md`.

Current state (2026-11-22): documentation standup only. All four lanes are proposed, no lane has run, and no model score exists. Use the status vocabulary strictly:

| Status | Meaning |
| --- | --- |
| proposed | Design or specification only; no lane code. |
| implemented | Code exists and its tests pass at the current revision. |
| exercised | The lane has completed an end-to-end run without a published comparison. |
| measured | A scored run exists with a sanitized receipt and an identified served model. |

Four lanes are in scope:

| Lane | Purpose |
| --- | --- |
| toolbelt | Wraps the existing toolbelt-bench project and measures tool use through the operator's real tooling. |
| cyber | Defensive-capability comparison, initially GLM-5.4 against GLM-5.3, using contained fixtures. |
| computer-use | Reuses the omni-use episode contract and targets a VM desktop adapter. |
| workload | Samples real day-to-day tasks with contamination control, so the benchmark improves without leaking or freezing a secret test set. |

A documentation, audit, or investigation task is not authorization to implement every lane, wire features, or run models. Keep mocks labeled until replaced, and never describe proposed behavior as implemented or measured.
</purpose_and_scope>

<architecture_boundaries>
- **Lane adapters** translate one lane's cases into provider calls and observations. Each lane owns exactly one adapter surface. Adapters do not score, sanitize, or publish.
- **Providers** resolve a requested model to a live route and record both the requested and served model. Credentials and private route configuration stay outside the repository. Provider kinds are `openai` (raw chat endpoint, the control arm), `agy` (Antigravity CLI for the Gemini 4 tiers), and `claude-code` (Claude Code CLI for the Opus and Sonnet tiers); the last two are harness arms and must carry `provider_kind` plus the harness non-claims in every receipt.
- **Cases** define public-safe inputs, fixtures, and contamination controls. Cyber fixtures are defensive-only and contained; workload cases follow the sampling and rotation policy. No secret frozen test set is distributed in the repository.
- **Scoring** consumes saved observations and produces scores with recorded uncertainty. Scoring must be reproducible without calling a provider.
- **Receipts** record each run: recorded_at, source revision and dirty state, command, exit code, elapsed time, log reference, per-check results, and a scope sentence stating what the run does not prove. Machine receipts live under `build/reports/<mode>/receipt.json`; only sanitized, human-authored evidence is tracked under `evidence/`.

Lane code must not bypass these boundaries. A shortcut that lets an adapter score its own run, or a provider wrapper that silently substitutes a different served model, is a measurement defect, not an ergonomics win.
</architecture_boundaries>

<work_areas_and_handoffs>
| Work area | Owned surface | Handoff contract |
| --- | --- | --- |
| Toolbelt lane | `lanes/toolbelt/` plus colocated tests | Observation schema version, sample observations, adapter test receipt, non-claims. |
| Cyber lane | `lanes/cyber/` plus contained fixtures and tests | Fixture provenance, defensive-only review note, GLM-5.4 and GLM-5.3 route plus served-model evidence. |
| Computer-use lane | `lanes/computer_use/` plus adapter tests | Episode-contract version, disposable VM image identity, teardown evidence, observation samples. |
| Workload lane | `lanes/workload/` plus sampler tests | Sampling frame, exclusion list, rotation window, contamination audit, sanitized aggregate evidence. |
| Provider boundary | `providers/` | Route-resolution tests and a sanitized receipt showing requested and served model per provider kind. |
| Case boundary | `cases/<lane>/` | Case IDs, license and provenance, public-safety review, contamination rationale. |
| Scoring boundary | `scoring/` | Score schema, uncertainty method, fixture-based tests, observation-only reproduction. |
| Receipts and publication | `evidence/`, receipt writers | Sanitized receipt, non-claims, publication review outcome. |
| Documentation and instructions | `AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `docs/architecture.md` | Behavior and boundary changes land with the docs that define them. |

One agent owns one work area at a time. Commit the shared scaffold before creating worktrees. A worker's green tests are evidence, never integration acceptance; the receiving work-area owner runs the named acceptance command and records it. Cross-area changes need an explicit handoff naming the files, the observation or score schema version, and the acceptance evidence.
</work_areas_and_handoffs>

<verification>
Run checks at the current revision and record the actual command, exit code, and receipt:

```bash
uv sync
uv run pytest
just quality
```

`just quality` is the aggregate local gate for structure, lint, format, typing, and public-repo hygiene once the scaffold lands. Until then, a documentation-only change is verified by structure checks only: required files present, `CLAUDE.md` resolving to `AGENTS.md`, JSON evidence parsing, no workflow files, and no credentials, private data, or absolute home paths.

Never report a skipped, unavailable, or stale check as green. A pass requires exit 0 at the tested revision. Reuse rules live in `CONTRIBUTING.md`.
</verification>

<public_repo_confidentiality>
This repository is public. The following are hard rules:

- Never commit credentials, tokens, cookies, API keys, private keys, authorization headers, or environment-file contents.
- Never commit absolute home paths or machine-specific paths in documentation, code, receipts, logs, or evidence. Use repository-relative paths or fixed redacted placeholders.
- Never commit private tool manifests, private provider or route configuration, internal hostnames, usernames, or case content not cleared for publication.
- Sanitize every receipt before it leaves the run directory: strip environment dumps, auth data, absolute paths, host identifiers, and raw provider error bodies that may embed secrets.
- Withhold anything whose publication safety is uncertain and record the omission as a non-claim.

Sanitization is part of the measurement contract, not cleanup after it. An unsanitized receipt is not evidence.
</public_repo_confidentiality>

<no_github_actions>
No GitHub Actions, ever. Do not create workflow files under `.github/workflows` and do not depend on hosted CI. Verification runs locally with the commands above, and the command and result are recorded in the receipt.
</no_github_actions>

<work_receipts>
Every non-trivial state-changing unit leaves a durable receipt with:

- Claim: what was done or found.
- Command: what was actually run, with arguments.
- Exit code: the observed result.
- Non-claims: what the work does not prove.

Include recorded_at, source revision plus dirty flag, receipt path, and any reused result with its original receipt path. Parent and integrating work areas consolidate worker outputs into one receipt; a worker self-report is input, not the receipt.
</work_receipts>
