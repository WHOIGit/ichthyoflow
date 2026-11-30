# Proposal

## Why

The pipeline diagrams describe three connected image-processing processes, but
they do not yet have durable contracts for identifiers, object storage,
catalogue history, human review, orchestration, or ownership across Improv's
SQL/OLTP and columnar stores. Defining those contracts now prevents
incompatible implementations of ingestion, masking, morphology, and review
workflows.

## What Changes

- Define stable slide section, fullframe, ROI, object, coordinate, and
  content-hash identifiers.
- Establish immutable S3 paths for fullframes, ROI chips, and mask products.
- Add Pydantic contracts for ingestion, masks/features, morphotype inference,
  human revisions, provenance, and catalogue records.
- Store mask geometry losslessly in the catalogue as COCO RLE over a tight
  box in fullframe coordinates, in a content-addressed `mask_geometry` table;
  derive `mask_hash` from that geometry and treat mask PNGs and heightmap
  arrays as derived products. Convert Label Studio brush RLE to COCO RLE on
  import.
- Store recipes, not staging keys, in the catalogue: treat `roi_staging/` as a
  rebuildable cache, have targets reference ROI states and `mask_sha256`, and
  materialize staged products in per-`ffid` batches before pixel-reading
  tasks. Record canonical publications in the catalogue.
- Define append-only ROI and mask history using `roi_mark` and
  `roi_mask_mark`, including human-created, corrected, deleted, and
  multi-object ROI cases.
- Integrate the catalogue with Improv image records, Improv provenance
  envelopes (one `kind` per record type), and one Improv plugin index table
  per kind.
- Define SQL/OLTP ownership for sites, samples, slide sections, fullframe
  registration, instrument context, and operational ingest/review ledgers.
- Keep scientific revisions and lineage append-only in Improv's provenance
  log, including human correction and split events.
- Define Prefect flow and task input/output contracts, including asynchronous
  Label Studio task creation and export-import workflows.
- Define versioned tooth and denticle multi-head taxonomy contracts, including
  embeddings and human corrections seeded by inference.

## Capabilities

### New Capabilities

- `pipeline-data-contracts`: Defines identifiers, immutable S3 asset paths,
  append-only catalogue revisions, and object/ROI lineage.
- `pipeline-orchestration-contracts`: Defines Prefect and Label Studio
  workflow boundaries and durable task handoffs for the three pipeline
  processes.
- `morphotype-taxonomy-contracts`: Defines versioned tooth and denticle
  multi-head morphology records and queryable outputs.
- `mask-geometry-contracts`: Defines fullframe-anchored COCO RLE mask
  geometry, geometry-derived mask identity, the `mask_geometry` table, and
  exact Label Studio brush-mask conversion.

### Modified Capabilities

None.

## Impact

- New `schemas/` Pydantic modules and generated taxonomy modules.
- Pipeline implementations for ingestion, masking/features, and morphotype
  classification.
- S3-compatible storage producers and readers.
- Improv columnar-store integration and index-table plugins.
- Improv SQL/OLTP metadata and workflow-state integration.
- Prefect and Label Studio integrations.
