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
- Add Pydantic contracts for ingestion, masks, features, morphotype inference,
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
- Define SQL ownership: sites, samples, slide sections, fullframe
  registration, instrument context, and object links in the
  `ichthyolith-db` service's database; operational ingest/review ledgers
  in ichthyoflow.
- Keep scientific revisions and lineage append-only in Improv's provenance
  log, including human correction and split events.
- Define Prefect flow and task input/output contracts, including asynchronous
  Label Studio task creation and export-import workflows.
- Define versioned tooth and denticle multi-head taxonomy contracts, including
  embeddings and human corrections seeded by inference.
- Segment ROIs on a sam2plus window of the canonical fullframe, batched per
  fullframe, with one SAM2 mask per prompt.
- Identify models by file name and content hash, and inference options by
  the SHA-256 of their RFC 8785 canonical JSON (tool versions excluded and
  recorded in provenance; a recipe identity combines all three).
- Express margins as a value plus an explicit mode (`pixels`,
  `box_hwavg_fraction`, `mask_hwavg_fraction`) for mask postprocessing and box
  padding; the canonical crop defaults to `box_hwavg_fraction` margin `0.1`
  (formerly `avg10`, `q = f * (w + h) / 4` per side) and may use
  `mask_hwavg_fraction` around a verified mask (with an opt-in `auto_verify`
  inference flag, off by default).
- Reach the catalogue, `mask_geometry`, and the registry through the
  `ichthyolith-db` service and `IchthyolithImprovClient`, which also own
  the persisted-record schemas; the service allocates marks keyed by the
  client's `revision_id`.

## Capabilities

### New Capabilities

- `pipeline-data-contracts`: Defines identifiers, ROI numbering, draft
  lifecycle, and cross-image object matching.
- `pipeline-storage-contracts`: Defines immutable S3 asset paths, inbox
  delivery, heightmaps, renditions, margins, staging cache, and canonical
  publication.
- `pipeline-catalogue-contracts`: Defines SQL reference registrations,
  append-only Improv catalogue revisions, precedence, and object/ROI lineage.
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
- Pipeline implementations for ingestion, masking, feature extraction, and morphotype
  classification.
- S3-compatible storage producers and readers.
- Improv columnar-store integration and index-table plugins, provided by the
  `ichthyolith-db` service; ichthyoflow uses its client.
- Registry access through the service; ichthyoflow's SQL keeps only its
  operational ledgers.
- sam2plus (segmentation) and sati (detection) as optional dependencies.
- Prefect and Label Studio integrations.
