# Design

## Context

See [proposal.md](proposal.md) for motivation. The detailed pipeline diagrams
identify three process boundaries: fullframe ingestion and ROI detection,
masking plus feature extraction, and tooth/denticle morphotype
classification. The implementation needs immutable image products, an
append-only scientific history, and human review that may occur long after an
automated run completes.

## Goals / Non-Goals

**Goals:**

- Place Pydantic contracts under `schemas/`, organized by ingestion,
  masks/features, morphotype, and shared catalogue concerns.
- Use S3 keys that are reproducible from identifiers, crop geometry, and mask
  content.
- Use Improv image/provenance records plus purpose-built index tables for
  columnar queries.
- Make Prefect task boundaries durable, idempotent, and compatible with
  asynchronous Label Studio review.

**Non-Goals:**

- Implement the pipeline, provision S3, or migrate historical data.
- Model physical slide identity beyond the existing sample and slide section
  context.
- Define a stable wide table for mask-derived features before their feature
  vocabulary is settled.
- Add a vector-search service for morphology embeddings.

## Decisions

### Identity separates observation from physical object

`ssid` identifies one slide section of a sample; `ffid` identifies one image
version; `roiid` identifies a crop in that image; and `objid` identifies the
physical fossil across FFID versions. The usual association is one ROI to one
object. The catalogue permits the rare exceptional association of multiple
objects to one ROI, preserving their individual mask and morphology links.

This avoids an additional observation identifier while allowing reimaging and
inseparable-object cases. Splitting an ROI into new ROI numbers remains the
preferred correction when feasible.

### S3 products use geometry and content addresses

Fullframes are stored beneath `fullframes/{site}/{ssid}/` and include their
FFID in every filename, allowing image versions to coexist. Canonical object
products are stored directly beneath `rois/{site}/{ssid}/{objid}/`, alongside
the `revisions/` directory, so the path does not embed an additional
`database/` segment. ROI chips are stored under
`revisions/{roiid}/{roi_coords}/`, where `roi_coords` is a 16-character
lossless hexadecimal encoding of `x1`, `y1`, `x2`, and `y2`.

The alternative of including a chronological mark in S3 paths was rejected:
marks describe catalogue history, while coordinate keys describe the chip
asset. Mask assets use `masks/{mask_hash}/`, where `mask_hash` is an
eight-character SHA-256 prefix of the mask PNG and the full checksum remains
in the catalogue.

### Revisions, marks, and assets have distinct roles

Provenance revision IDs are stored in the catalogue, not in chip paths.
`roi_mark` orders ROI states and `roi_mask_mark` orders accepted mask states.
A class-only correction creates a new catalogue revision but keeps the prior
chip reference. A changed bbox creates a new coordinate-addressed chip. A
deletion is a new catalogue action with no new image product.

### Improv retains history and indexes query fields

Improv's append-only provenance table stores typed pipeline payloads,
configuration, checksums, and execution provenance. Image records represent
fullframes and image-backed ROI products. Index tables project frequently
queried ROI state, object associations, mask state, canonical-object
selection, and morphology head winners. Feature dictionaries remain in
provenance until their vocabulary stabilizes.

### Prefect runs automation; revisions describe science

Prefect flow and task run identifiers are execution provenance only. They do
not identify scientific revisions or S3 keys. Flow tasks accept and return
Pydantic records of IDs and asset references, write arrays to object storage,
and persist revisions before releasing downstream work.

Human review is asynchronous: an automated flow creates a Label Studio task
and ends; a later import flow parses an export, appends a human revision, and
creates products only when needed.

### Morphotype contracts are taxonomy-specific and versioned

Dedicated tooth and denticle taxonomy modules are generated from the existing
coding references. Query indexes use stable per-head columns such as
`tooth_Z1` and `tooth_Z1_conf`, while full inference JSON and the embedding
array remain available for audit and future analysis. Human revisions use the
same label fields, null confidence fields, and a parent revision when seeded
from inference.

## Risks / Trade-offs

- [Eight-character mask hash collision] → Retain and verify the complete
  SHA-256 checksum before writing or reusing an object key.
- [Coordinate rounding produces inconsistent chip keys] → Validate one
  inclusive/exclusive coordinate convention and canonical fixed-width
  hexadecimal encoder.
- [A multi-object ROI cannot be represented by the common mapping] → Retain
  the exceptional one-to-many catalogue association and link masks directly
  to `objid`.
- [Human review is delayed or unavailable] → Persist inference revisions
  immediately and allow downstream policies to distinguish unverified from
  validated outputs.
- [Taxonomy references evolve] → Version generated taxonomy modules and store
  taxonomy version on every morphology revision.

## Migration Plan

1. Add schemas, taxonomy definitions, and storage-key helpers without moving
   historical products.
2. Implement catalogue writers and readers that support append-only records.
3. Implement Prefect flows with inference-only paths, then enable Label Studio
   imports.
4. Backfill or migrate existing data only after validating sample S3 and
   catalogue records; retain old keys as immutable historical references.
5. Roll back by disabling new flow deployments and preserving written records
   and objects for audit; do not delete append-only products.
