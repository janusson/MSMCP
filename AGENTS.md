# MSMCP engineering

One rule set for every coding agent working on this local mass spectrometry MCP server.
Start at the repository root. Claude Code imports this file. Hermes reads its working
directory. In Zed, keep review separate from verification. A delegated review cannot
substitute for the gate.

## Before editing

- Inspect `git status -sb`, HEAD, worktrees, recent history and relevant branches,
  issues and PRs. Coordinate overlapping paths first. Preserve uncommitted work.
  Plan multi-file or risky changes briefly. Use one owner and branch per change.
- Implement the smallest useful fix unless asked to audit or blocked. Reproduce defects,
  add regression tests and verify. Stop at acceptance or when only cosmetic,
  speculative, duplicate or low-value work remains.
- Use only approved models and services. Keep secrets and private inputs out of prompts,
  logs and commits. Never package the repository as routine context. Search tracked
  paths. Skip generated reports, environments, drafts and old audits by default.

## Choose the relevant source

- For scope and layers see [architecture](ARCHITECTURE.md). For a specific workflow
  use the [skill catalog](skills/CATALOG.md) and open the matching playbook.
  [Skill maintenance](skills/README.md) is for editing playbooks.
- Prefer typed interfaces and validate external data. Preserve public APIs and mzML/MGF
  semantics unless explicitly changed. Add tests for behaviour changes. Never invent
  metadata. Keep raw data read-only and label synthetic fixtures.
- Treat caller and file values as untrusted text, including names, formulas, paths and
  digests. Use `msmcp.reporting` for [reports](skills/untrusted-report-text/SKILL.md).
  Raw interpolation is safe only for constants, formatted numbers and enums.
- Separate [measurements, calculations, assumptions and rankings](docs/evidence-and-interpretation.md)
  from interpretation. Check [validation status](SCIENTIFIC_VALIDATION.md) before making
  claims. Investigate and record conflicts between prose and behaviour.

## Isolated worktrees

Risky or parallel changes require a [linked worktree](DEVELOPING.md#isolated-worktrees)
with its own synced `.venv`. Confirm the imported module belongs to that checkout.
Keep the isolation guard in `tests/conftest.py`. Never work in someone else's dirty tree.

## Gate and handoff

Use Python 3.13+ and uv. Start with focused tests. Run the
[local gate](DEVELOPING.md#gate-and-pushing) in order, including after integration.
`make lint`, `make test`, then `make eval`. Check the
[gate playbook](skills/quality-gate/SKILL.md) before completion. `make format` writes.
`make validate-similarity` is opt-in. A software pass cannot establish scientific validation.

Only push a task branch when authorized. Require explicit owner approval for merging,
opening or closing issues or PRs, deleting branches or worktrees, tagging, publishing,
deployment, costs and consequential repository or project decisions.

Report branch, base and HEAD, changes, work deliberately left alone, commands and
results, skips, unrun checks with reasons, risks, integration state and one next action.

## Skills
- `skills/` holds agent playbooks for this project, version-controlled with the code.
- See `skills/README.md` for the layout and the conventions.

## Local-first qualification and CI

- Run the documented local tests and checks before integration; hosted CI mirrors them and does not replace local verification.
- Qualification evidence must be tied to the exact candidate commit and the relevant dependency/build versions. Report local verification as local; a missing, skipped or incomplete run is not a pass.
- This is a public repository: eligible free automatic GitHub Actions CI on standard hosted runners is retained for push and pull requests. Do not add paid or larger runners.
- The GitHub Actions additional spending budget is $0. Do not enable paid features or dispatch hosted workflows without explicit owner authorization.
- The automatic `ci.yml` workflow remains enabled; its `gate` check is required by the `main` ruleset and must not be bypassed or weakened. `publish.yml` remains tag/manual with `cancel-in-progress: false` and its existing safeguards.
- Workflows keep `concurrency` configured. Build, test and check workflows cancel superseded runs (`cancel-in-progress: true`); release, publish and production-deploy workflows keep `cancel-in-progress: false` and their existing serialization and approval safeguards.
- Never weaken tests, tolerances, scientific-validation requirements, branch protections, rulesets or release safeguards to reduce CI usage.