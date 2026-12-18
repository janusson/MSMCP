# Security policy

## Supported versions

`1.0.4` is the current release on PyPI. `1.1.0` is the hardening release
candidate in review; security fixes ship in a new release and earlier tags are
not patched. If you are running from a source checkout, report against the commit
you built from and say which one it is.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for this repository:

**https://github.com/janusson/MSMCP/security/advisories/new**

That channel is enabled for this repository, and a report stays private between
you and the maintainer until an advisory is published. There is no separate
security email address, so please do not wait for one to appear.

Do not open a public issue, pull request or discussion for a suspected
vulnerability, and do not put a working exploit, real instrument data or
credentials into a public thread. If private reporting is unavailable to you for
some reason, open a public issue that says only that you have a security report
and asks for a private channel — with no details attached.

## What to include

- The version or commit you tested, the platform, and the Python version.
- The tool or module involved, and the smallest input that triggers the problem.
  A synthetic `.mzML`/`.mgf`/`.msp` fixture is enough; redact real sample data.
- What you expected, what happened, and the exact error text.
- Your assessment of impact, and whether you want credit in the advisory.

## What is in scope

MSMCP is a local MCP server that speaks JSON-RPC over stdio and reads
caller-supplied files, so the attack surface is the files it parses and the
boundary that confines them — not a network listener, because there is none.

- **Untrusted file parsing** — the mzML/MGF readers (`src/msmcp/mzml.py`,
  `src/msmcp/mgf.py`), MSP/NIST library text (`src/msmcp/library.py`), and the
  optional imzML path (`src/msmcp/massflow_io.py`). Crashes that leak a stack
  trace or a filesystem path, unbounded memory or CPU growth, and compressed
  input that defeats the inflated-byte budget are all reportable.
- **The filesystem boundary** — `src/msmcp/security.py`: any path that reaches a
  file outside `MSMCP_ALLOWED_ROOT`, including through a symlink or a paired
  imzML `.ibd` payload, and any way to exceed `MSMCP_MAX_FILE_SIZE_BYTES` or
  `MSMCP_MAX_SPECTRA`.
- **Report rendering** — file-derived text (compound names, formulae, paths,
  digests) that reaches a report an LLM host reads and can inject Markdown
  structure or instructions into it. The dedicated escaping layer for this text,
  `msmcp.reporting`, is on `main` and not yet in a release; `1.0.2` does not
  contain it.
- **Protocol error contract** — a failed tool call must not echo raw caller
  values, filesystem paths, tracebacks or implementation exception text;
  invalid arguments must not return `isError: false`; unknown arguments must be
  rejected. The contract is documented in
  [`docs/protocol-error-contract.md`](docs/protocol-error-contract.md).
- **Container/deployment hardening** — the image must run non-root with
  non-writable application code and without runtime dependency resolution; see
  [`docs/deployment-hardening.md`](docs/deployment-hardening.md). Optional ML
  backends must disclose network weight downloads and support pre-provisioned
  local checkpoints (`MSMCP_DREAMS_CKPT` / `MSMCP_LSM_MS2_CKPT`).
- **ImzML pairing and unreadable content** — paired `.ibd` payloads must stay
  inside the allowed root and within the pixel/file-size ceiling; a missing
  optional backend must fail closed with actionable guidance.
- **Packaging and supply chain** — a reachable vulnerability in a pinned
  dependency, or a defect in the published metadata or lockfile that makes an
  install resolve to something other than what the lock names.

## What is out of scope

- The scientific correctness of a result, a similarity score or a reported
  significance. Those are stated limitations with their own documents, not
  vulnerabilities: see [`SCIENTIFIC_VALIDATION.md`](SCIENTIFIC_VALIDATION.md) and
  [`VALIDATION_SIGNIFICANCE.md`](VALIDATION_SIGNIFICANCE.md).
- Anything that requires the attacker to already control `MSMCP_ALLOWED_ROOT`,
  the MCP host's configuration, or the operator's machine — by design, anyone
  who can drive the host LLM can drive the server.
- Instrument control and hardware actuation. Neither is implemented in this
  repository.
- Scanner output with no demonstrated impact, and reports against an unreleased
  working tree that the tag does not contain.

## What happens next

Reports are triaged in the private advisory: you get an acknowledgement, a
question if something is missing, and a clear accepted-or-not decision. An
accepted report is fixed on a branch, released, and published as a GitHub
security advisory that credits you if you asked for it.

This is a single-maintainer project, so no response time is promised here, and
nothing in this file is a service-level commitment. A slow reply is not a
decision either way.

[`SECURITY-REVIEW.md`](SECURITY-REVIEW.md) is a review of this codebase kept in
the repository for readers. It is not a policy and not a disclosure channel.
