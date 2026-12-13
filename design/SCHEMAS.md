# Schemas

Class diagrams of the Pydantic contracts in `src/ichthyoflow/schemas/`, grouped
by module. All models are frozen. Field types are abbreviated: `Identifier` is
a path-safe id string, `Checksum` a lowercase SHA-256 hex digest, `?` marks an
optional field. Validators are not shown; see the source.

Storage layout: `S3-STRUCTURE.md`. Catalogue tables: `ROI-DB.md`.
Task boundaries using these models: `FLOWS.md`.

Diagram sources are in `diagrams/schemas_*.mmd`. Re-render one with
`mmdc -i schemas_<name>.mmd -o schemas_<name>.png -s 4 -b white`.

## Shared catalogue (`catalogue.py`)

Identity, provenance and the append-only revision base used by every process.

![Shared catalogue schemas](diagrams/schemas_catalogue.png)

Source: [`diagrams/schemas_catalogue.mmd`](diagrams/schemas_catalogue.mmd)

`CanonicalPublication` does not yet carry the canonical crop (`margin`,
`margin_mode`, resolved pixels, final crop box, and the mask used if any) or per-file checksums that the spec now requires (task
4b.3).

## Ingestion and ROI review (`ingestion.py`)

Process A: fullframe products, detection, ROI revisions and Label Studio review.

![Ingestion and ROI review schemas](diagrams/schemas_ingestion.png)

Source: [`diagrams/schemas_ingestion.mmd`](diagrams/schemas_ingestion.mmd)

## Masks and features (`masks_features.py`)

Process B1: segmentation, accepted mask revisions and mask review. Process B3:
the persisted `mask_features` payload (`FeatureExtractionResult`); the worker
calls the external extractor via
[`feature_extractor_interface.py`](feature_extractor_interface.py) directly
without internal request schemas.
Masks are referenced by `mask_sha256` of their catalogue geometry; the
eight-character `mask_hash` names staging directories.

![Masks and features schemas](diagrams/schemas_mask-features.png)

Source: [`diagrams/schemas_mask-features.mmd`](diagrams/schemas_mask-features.mmd)

## Morphotype classification (`morphotype.py`, `morphology/`)

Process B2: tooth and denticle multi-head classifiers and human labels. The
generated `morphology/` modules hold the versioned taxonomies and the columnar
index rows (`ToothMorphotypeIndex`, `DenticleMorphotypeIndex`) with one
`{taxon}_{head}` / `{taxon}_{head}_conf` pair per head.

![Morphotype classification schemas](diagrams/schemas_morphotypes.png)

Source: [`diagrams/schemas_morphotypes.mmd`](diagrams/schemas_morphotypes.mmd)

## Staging materialization (`staging.py`)

The shared step in front of every pixel-reading task. Recipes name catalogue
state; results are S3 references into `roi_staging/v{renderer_version}/`.

![Staging materialization schemas](diagrams/schemas_staging.png)

Source: [`diagrams/schemas_staging.mmd`](diagrams/schemas_staging.mmd)
