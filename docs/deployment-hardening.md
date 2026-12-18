# Least-privilege deployment guide

MSMCP is a local stdio MCP server. The core server is offline-capable and does
not need write access to its own code, installed dependencies, or acquisition
inputs. This guide documents the hardened deployment posture added in the
`1.1.0` candidate.

## Core deployment properties

- **Non-root runtime identity.** The `Dockerfile` creates UID/GID
  `10001:10001` (`msmcp`) and declares `USER 10001:10001`.
- **Read-only application tree.** `chmod -R a-w /app` makes application code and
  the installed virtual environment non-writable at runtime;
  `PYTHONDONTWRITEBYTECODE=1` prevents bytecode writes. The container image is
  designed for `--read-only` with a writable `--tmpfs /tmp` only where a
  temporary file is needed (for example optional model adapters).
- **No runtime dependency resolution.** The container entry point is the
  installed `/app/.venv/bin/msmcp` binary, not `uv run` / `uvx`; `UV_NO_SYNC=1`
  and `UV_NO_CACHE=1` are set. The wheel exposes the same
  `msmcp = msmcp.server:main` entry point, so an installed virtual environment
  starts without contacting an index or resolving dependencies.
- **Read-only acquisition mounts.** Mount a specific data directory at `/data`
  (the image's default `MSMCP_ALLOWED_ROOT`) read-only; do not mount the host
  filesystem root or a writable checkout.
- **Disabled networking.** The core server opens no sockets; run the container
  with `--network none` so an accidental or optional network access fails.
- **Dropped capabilities.** Run with `--cap-drop ALL` and
  `--security-opt no-new-privileges`.

Representative hardened invocation:

```bash
docker build -t msmcp:local .
docker run --rm -i \
  --read-only --tmpfs /tmp --network none --cap-drop ALL \
  --security-opt no-new-privileges \
  -e MSMCP_ALLOWED_ROOT=/data \
  -v "$PWD/examples:/data:ro" \
  msmcp:local
```

`validation/container_qualification.py` builds the image, verifies the non-root
identity and read-only application tree, and drives a real stdio JSON-RPC
session (initialize, tools/list, ping, list_spectra, validate_precursor,
load_spectrum) inside that hardened container. It requires a Docker daemon; the
hosted CI `container` job runs it on `ubuntu-latest`.

## Optional ML backends and network disclosure

The core analytical path never accesses the network. The optional
`dreams` / `lsm-ms2` embedding backends do have explicit network behaviour:

- `DreaMSInferenceEmbedder` downloads the pre-trained embedding checkpoint from
  upstream on first use unless `MSMCP_DREAMS_CKPT` points at a pre-provisioned
  local checkpoint file (or DreaMS's own cached checkpoint exists).
- `LSMMS2InferenceEmbedder` never downloads weights; it requires
  `MSMCP_LSM_MS2_CKPT` to name a local checkpoint.

Tools that can invoke these backends (`compute_cosine`, `search_library`) set
`openWorldHint: true`, describe the download behaviour and the checkpoint
environment variables, and return a structured `BACKEND_UNAVAILABLE` error with
actionable recovery when dependencies or checkpoints are missing. Missing or
unreadable checkpoint paths are rejected at availability check time; no
automatic network access is added to the core analytical path.

## Optional extras in hardened environments

- `chem` (RDKit): SMILES conversion fails closed with
  `MISSING_DEPENDENCY` when RDKit is absent; formulas work without it.
- `imaging` (lowercase `massflow`): imzML reading fails closed with
  `MISSING_DEPENDENCY` and install guidance when the extra is absent.
- `numpress` (pinned `pynumpress==0.1.5`): compressed arrays fail closed with
  install guidance when absent.
- `ml` (Torch): required only for optional real embedding inference; see
  checkpoint provisioning above.

## Scientific boundaries

Hardening the protocol and deployment does not change analytical calculations,
evidence semantics or provenance. Searching still returns uncalibrated
similarity rankings without production p-values, q-values or FDR control. QC
evidence, acquisition context, calibration/comparability validation and
interoperability limitations are unchanged from the `1.1.0` candidate record in
`RELEASE_READINESS.md` and `SCIENTIFIC_VALIDATION.md`.
