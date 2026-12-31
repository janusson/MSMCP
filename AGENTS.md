# MSMCP Development Instructions

## Project
Mass spectrometry data MCP server.

## Coordination contract
This file binds every coding agent working in this repository — Delta, Claude,
Codex, Zed models, Hermes, and any future agent. The engineering rules below are
not agent-specific; behaviour that genuinely differs per agent is confined to
[Agent-specific notes](#agent-specific-notes).

### Existing work comes first
Before substantial edits:
- inspect the current branch, working tree, recent history, and the relevant
  branches, PRs and issues;
- do not overwrite, duplicate or independently reimplement active work;
- preserve unrelated user or agent changes;
- write a short plan for multi-file or risky work;
- use an isolated worktree for substantial parallel work
  (see [Isolated worktrees](#isolated-worktrees)).

Coordinate before editing paths another agent may be touching, and run the gate
on the combined tree after any merge.

### Act, don't only audit
When asked to improve, fix or develop the repository, do worthwhile verified
implementation work rather than stopping at a review or backlog. Reproduce
defects where practical, add regression tests, implement the smallest robust
fix, and verify it. A review or audit is appropriate only when explicitly
requested, or when implementation would be unsafe without one.

### Scientific claim discipline
Distinguish measured values, calculations, assumptions, rankings, validation
evidence and unsupported inference. Passing unit or integration tests does not
establish scientific validation. Do not strengthen a scientific claim beyond the
evidence recorded in the repository. When prose conflicts with executable
behaviour, investigate and record the discrepancy rather than silently choosing
whichever is convenient.

### Stop rule
Do not manufacture work. Stop autonomous improvement when the remaining findings
are speculative, cosmetic, already covered elsewhere, or low expected value.
Report the single highest-value remaining task instead.

### Owner boundaries
Never merge to the default branch, publish or tag a release, deploy, open or
close issues/PRs, delete important branches, or make consequential repository or
project-management decisions without explicit owner approval. Push a task branch
only when the current task authorizes it.

## Python
- Python 3.13+ (`.python-version`, `pyproject.toml` `requires-python`)
- pytest, ruff, mypy, basedpyright, uv

## Engineering
- Prefer typed interfaces.
- Preserve public APIs unless explicitly changing them.
- Add tests for behavioural changes.
- Do not silently change mzML/MGF semantics.
- Do not invent mzML metadata.
- Validate external data at boundaries.

## Report rendering
Tool reports are Markdown read by an LLM host, so any value that came out of a
file the caller supplied — compound names, formulas, paths, digests — is
untrusted text. Route it through `msmcp.reporting` before it enters a report.
See `skills/untrusted-report-text/` for the helpers, the anti-patterns and the
regression tests; the short version is that a raw f-string is only safe when
every interpolated value is a constant, a number you formatted, or an enum.

## Isolated worktrees
Risky or parallel work happens in a linked worktree, never in a checkout that
holds someone else's uncommitted changes. Each worktree has its own `.venv`,
must be synced before running tools, and has its import resolution enforced by
`tests/conftest.py`. Use the procedure in
[DEVELOPING.md](DEVELOPING.md#isolated-worktrees).

## Gate and pushing
- Gate: `make lint` -> `make test` -> `make eval`, mirrored by
  `.github/workflows/ci.yml`; `make format` writes. Full detail is in
  `README.md` and [DEVELOPING.md](DEVELOPING.md#gate-and-pushing).
- `make validate-similarity` is opt-in scientific validation, not part of the
  gate; see `SCIENTIFIC_VALIDATION.md` and `VALIDATION_SIMILARITY.md`. Passing
  the unit suite is not scientific validation.
- Credential details for pushing over HTTPS are in
  [DEVELOPING.md](DEVELOPING.md#gate-and-pushing).

## Completion reporting
When you finish, state:
- what you actually changed;
- the commits and branch involved;
- the tests and checks you actually ran, with exact outcomes;
- checks you did not run and why;
- unresolved risks or uncertainties;
- existing work you deliberately did not duplicate.

Delegated sub-agents are not a verification lane; they share the parent's blind
spots.

## Agent-specific notes
- **Hermes** reads `AGENTS.md` from the working directory only, so run it from
  the repository root for these rules to bind.
- **Zed** keeps its conversation in the editor. The user-typed `/review` lane is
  an independent review, not a verification step; it does not replace the gate.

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
