# LSM-MS2 upstream availability check — issue #9

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`.

## Authoritative upstream check

GitHub API queries against the official upstream repository
`https://github.com/matterworksbio/LSM1-MS2` on 2026-12-18 returned:

- repository exists, default branch `main`, last push `2024-05-28T16:16:49Z`,
  not archived, license `null`;
- repository tree (recursive, 24 entries) contains `environment.yml` and
  `lsm/` research/training/evaluation code (`pretrain_MAE.py`,
  `train_spectral.py`, notebooks, evaluation scripts, model utility modules);
  there are **no weight/checkpoint files** (`.pt`, `.pth`, `.ckpt`, `.bin`,
  `.safetensors`, `.h5`) and no published releases (`releases` count 0);
- the repository has no LICENSE/COPYING file and no published model card or
  inference package interface.

## Assessment

The blocker is unchanged: real LSM-MS2 inference cannot be enabled without
unofficial models or unlicensed checkpoints. The existing bring-your-own-
checkpoint path remains fail-closed with `EmbeddingBackendUnavailable` and the
`MSMCP_LSM_MS2_ALLOW_UNSAFE=1` opt-in for unsafe pickle loading. Existing
conditions/acceptance criteria are already documented in `README.md`,
`ARCHITECTURE.md` and `tests/test_embedding*.py`.

## Decision

**DEFER — UPSTREAM BLOCKER.** Stop here; do not substitute unofficial or
unlicensed weights or add mock learned output. Revisit only if authoritative
upstream publishes licensed weights and a documented inference interface.
