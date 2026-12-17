# MSMCP Development Instructions

## Project
Mass spectrometry data MCP server.

## Coordination contract
This file binds every coding agent working in this repository — Delta, Claude,
Codex, Zed models, Hermes, OpenCode, and any future agent. The engineering rules below are
not agent-specific; behaviour that genuinely differs per agent is confined to
[Agent-specific notes](#agent-specific-notes).

### Existing work comes first
Before substantial edits:
- inspect the current branch, working tree, recent history, and the relevant
  branches, PRs and issues;
- do not overwrite, duplicate or independently reimplement active work;
- preserve unrelated user or agent changes;
- write a short plan for multi-file or risky work;
- use an isolated worktree for substantial parallel work (see
  [Isolated worktrees](#isolated-worktrees)).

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
- pytest
- ruff
- mypy
- basedpyright
- uv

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
holds someone else's uncommitted changes. Each worktree is an independent
checkout with its own environment.

- Create one per task, based on the integration branch:

  ```
  git worktree add .worktrees/<name> -b <branch> origin/main
  ```

- **Sync its environment before running any tool.** Each worktree gets its own
  `.venv`; without this step `uv run pytest` (and ruff/mypy) can fall back to the
  active environment from another checkout and import the wrong `msmcp`:

  ```
  uv sync --extra dev --offline
  ```

- Confirm the import resolves to this worktree, not another checkout:

  ```
  uv run python -c "import msmcp; print(msmcp.__file__)"
  ```

  It must print the worktree's own `src/msmcp/__init__.py`.

- **This is enforced, not just advised.** `tests/conftest.py` fails the whole
  run at import time if `msmcp`, `pytest`, or the running interpreter
  (`sys.prefix`) resolve outside this checkout's `.venv`. A test run that
  exercises one revision while importing another is a reproducibility hazard, so
  it is a hard error with an actionable message rather than a silent pass. The
  three must agree:

  ```
  uv run python -c "import msmcp, pytest, sys; print(msmcp.__file__); print(pytest.__file__); print(sys.prefix)"
  ```

  `sys.prefix` (not `sys.executable`) is checked: uv symlinks
  `.venv/bin/python` to its managed interpreter, so `sys.executable` can report
  the base path even when the venv is active.

- If the shell exports `VIRTUAL_ENV` from the primary checkout, `uv run` reports
  that it "does not match the project environment path" and ignores it — that is
  expected. `unset VIRTUAL_ENV` if a tool still resolves to the wrong checkout.

- Remove when done: `git worktree remove .worktrees/<name>`, then delete the
  branch. `.worktrees/` is gitignored.

These two commands are the whole procedure. A `make` target was considered and
deliberately not added: the real failure mode is environment resolution, not
worktree creation, so the sync step should stay visible rather than be hidden
behind a target.

## Gate and pushing

- Gate: `make lint` -> `make test` -> `make eval`, mirrored by `.github/workflows/ci.yml`.
  `make test` is the fast unit loop; `make eval` runs the evaluation notebook end to end and is
  the slow one. `make all` chains the whole pipeline, and `make format` is the one that writes.
  Full detail is in `README.md`.
- `make validate-similarity` is the **opt-in** scientific validation (it needs an external
  MassBank dataset via `MSMCP_VALIDATION_DATA` and supplies `matchms` for that one command). It is
  deliberately **not** part of the gate, keeps both the runtime and the fast suite free of
  `matchms`, and skips cleanly when the dataset is absent. See `SCIENTIFIC_VALIDATION.md` and
  `VALIDATION_SIMILARITY.md`; a passing unit suite is not scientific validation.
- If `git push` fails with `could not read Username`, the credential helper is not wired up for a
  non-interactive shell. Supply it explicitly for that one command:

  ```
  git -c credential.helper= -c credential.helper='!gh auth git-credential' push origin <branch>
  ```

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
- **OpenCode** reads `AGENTS.md` from the repository root and uses isolated
  worktrees for substantial work. Delegated sub-agents and background sessions
  are not a verification lane; independent review remains a user-initiated
  review step, not a substitute for the gate.

## Skills
- `skills/` holds agent playbooks for this project, version-controlled with the code.
- See `skills/README.md` for the layout and the conventions.
