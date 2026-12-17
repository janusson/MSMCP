# Evidence and interpretation in MSMCP

MSMCP is a computation server, not an identification engine. Every number it returns is a deterministic measurement over the spectra and parameters you supplied. This page states what each result means, what it does not mean, and how to trace it back to its inputs.

## Scores

- **Classical similarity** returns a value in `[0, 1]` over the supplied query and candidate spectra. It ranks candidates; it is not a probability of correct identification and carries no calibrated false-discovery rate.
- **Embedding similarity** returns a cosine over model embeddings. Depending on the encoder, raw cosines may be signed; MSMCP currently requires a finite value in `[0, 1]` and fails closed if a candidate violates that contract (see issue #103 for the open policy decision). Do not treat any raw similarity as a calibrated error rate.
- **No p-values / q-values / FDR** are reported in production search. Significance machinery (`msmcp.models.null_model`) remains available for offline research only.

## Quality control (QC)

QC metrics are descriptive summaries over the provided spectra. They describe the acquisition as measured; they do not certify instrument performance or method validity.

## Provenance

Every derived object carries an immutable record: operation, parameters, source file (with reader backend and digest), parent references, software and model versions. Use it to reproduce a result or audit a claim.

## Limitations

- Search is exhaustive and linear in library size; large libraries take time.
  Displayed hits are bounded to the top 20, while report, summary and provenance
  retain the full ranked candidate count.
- Library search ranks candidates; it does not identify compounds.
- Synthetic decoy permutations cannot establish wrong-compound calibration.
- Optional imaging (imzML) requires the `imaging` extra; MS-Numpress decoding
  requires the `numpress` extra.

## Where the science is documented

- `VALIDATION_SIGNIFICANCE.md` — why significance was withdrawn and what would restore it.
- `SCIENTIFIC_VALIDATION.md` — opt-in validation harness and external datasets.
- `ARCHITECTURE.md` — acceptance criteria for v1.0 and v1.1.

*Software tests verify behaviour; they do not establish analytical correctness. Keep the two separate.*