# Design

## Context

See [proposal.md](proposal.md) for motivation. The detailed pipeline diagrams
in `design/diagrams/` identify four process boundaries: fullframe ingestion
and ROI detection, masking, feature extraction, and tooth/denticle
morphotype classification. The implementation needs immutable image products, an
append-only scientific history, and human review that may occur long after an
automated run completes.

## Goals / Non-Goals

**Goals:**

- Place Pydantic contracts under `schemas/`, organized by ingestion,
  masks/features, morphotype, and shared catalogue concerns.
- Use S3 keys that are reproducible from identifiers, crop geometry, and mask
  content.
- Use Improv image records, Improv provenance envelopes, and one Improv
  plugin index table per record kind for scientific history and queries.
- Define clear ownership boundaries between SQL/OLTP reference data, columnar
  scientific history, and S3 binary assets.
- Make Prefect task boundaries durable, idempotent, and compatible with
  asynchronous Label Studio review.

**Non-Goals:**

- Provision production S3 buckets or migrate historical data.
- Model physical slide identity beyond the existing sample and slide section
  context.
- Define a stable wide table for mask-derived features before their feature
  vocabulary is settled.
- Add a vector-search service for morphology embeddings.
- Mirror Label Studio's internal task lifecycle in Ichthyoflow.
- Same-zoom fullframe replacement / `ffid` versioning (deferred).

## Decisions

### Identity separates observation from physical object

`ssid` identifies one slide section of a sample; `ffid` identifies one image
version; `roiid` identifies a crop in that image; and `objid` identifies the
physical fossil across FFID versions. The usual association is one ROI to one
object, and it is implied by the number: ROI `n` depicts `obj{n}`, and
re-imaged ROIs adopt the matched object's number. No record is written for
it. The rare exceptions (an ROI holding inseparable objects, a published ROI
later found to depict another object, a non-default canonical ROI) are
append-only rows in an SQL `object_link` table, kept in the
`ichthyolith-db` service's database with the rest of the registry.

A columnar `object_association` index with one row per ROI was rejected: it
would double the rows per ROI to restate what the number already says. SQL
suits the exceptions because they are few reviewer decisions and need
constraints the columnar log cannot enforce (unique `(roiid, objid, kind)`
among current links, one current `reassigned` link per ROI, one current
`canonical` ROI per object). Splitting an ROI into new ROI numbers remains the
preferred correction when feasible; split lineage lives in `roi_state` parent
revisions.

### S3 products are partitioned by product type

Every key starts with a product-type prefix, then `{site}/`, and every key
contains the `ffid` it derives from (full layout in `design/S3-STRUCTURE.md`):

- Fullframe products are flat beneath the site:
  `fullframe_fullres/{site}/{ffid}.png`,
  `fullframe_heightmaps/{site}/{ffid}.heightmap.npz`,
  `fullframe_labelstudio/{site}/{ffid}.labelstudio.webp`, and
  `fullframe_annotated/{site}/{ffid}.annotated.jpg`. Image versions of one
  slide section (e.g. `Z150`, `Z200`) coexist under distinct `ffid`s.
  `fullframe_zarr/` is reserved for chunked image and heightmap arrays.
- Canonical ROI products are flat beneath the slide section as
  `{roiid}.{product}.{ext}` under `roi_chips/`, `roi_masks/`, `roi_masked/`,
  `roi_heightmap_masked/`, and `roi_heightmap_arrays/`, each followed by
  `{site}/{ssid}/`. The `objid` and the choice of canonical ROI are catalogue
  records, not path segments.
- Staged ROI products live in the `roi_staging/` cache at
  `roi_staging/v{renderer_version}/{site}/{ffid}/roi{n:05}/{roi_coords}/chip.png`, with mask
  products beneath `mask-{mask_hash}/`. `roi_coords` is the 16-character
  hexadecimal encoding of `x1`, `y1`, `x2`, and `y2`; `mask_hash` is the
  eight-character prefix of the mask geometry's SHA-256, whose full value
  stays in the catalogue.
- `dataset_exports/{dataset_name}/` holds frozen copies with a manifest.

Grouping by product type lets a reader derive any key from the prefix,
`site`, `ssid` or `ffid`, and `roiid` without listing, and lets each product
type carry its own lifecycle: the staging cache can be wiped while canonical
products and fullframes stay. Earlier layouts that nested products under
`fullframes/{site}/{ssid}/` and `rois/{site}/{ssid}/{objid}/` with a
`revisions/` directory were replaced by this one; putting `objid` in paths
was dropped because object association can change after review. Including a
chronological mark in paths was rejected: marks describe catalogue history,
while coordinate and mask keys describe the asset.

### Mask geometry lives in the catalogue as fullframe-anchored COCO RLE

Masks are stored in the columnar catalogue, not only as `mask.png`. Each mask
is a bitmap over its tight box in fullframe pixel coordinates
(the `mbox`, stored as `x1, y1, x2, y2` with the same convention as ROI boxes), encoded as COCO
compressed RLE. Polygons were rejected as lossy. On 3,649 SAM2 masks from
U1553, the compressed COCO RLE string had a median of 508 bytes (1,274 for the
existing PNGs, 5,565 for raw packed bits). In Parquet, a zstd-compressed
string column of these strings measured about 300 bytes per mask, versus about
670 for `list<int32>` integer runs and 335 for pre-zlib'd blobs, so the `rle` column
is pinned to the compressed string and every input is normalized to it.

Fullframe anchoring was chosen over crop-relative storage. Crop-relative
masks would change identity whenever an ROI box is edited, could not hold
pixels outside the crop, and would complicate overlap checks between
neighbouring or multi-object ROIs. The cost is a translation when rendering a
chip-aligned product. RLE over the whole fullframe was rejected because its
counts and decode canvas scale with the 20k+ pixel image.

`mask_sha256` hashes a canonical string of encoding version, `ffid`, box, and
RLE string, so identity does not depend on PNG encoder settings and does not
change with bounding-box edits. Geometry is written once per `mask_sha256` to
a `mask_geometry` table; mask state rows reference it, so a reviewer
accepting an unchanged mask appends only a small state row. Mask PNGs and
ROI heightmap products are derived from geometry and can be regenerated.

Label Studio brush masks use their own row-major RGBA RLE over the task
image. Imports decode the alpha channel, offset by the task's fullframe
origin, and re-encode as COCO RLE; review tasks use full-resolution images so
no resampling is needed.

### Revisions, marks, and assets have distinct roles

Provenance revision IDs are stored in the catalogue, not in chip paths.
`roi_mark` orders ROI states and `roi_mask_mark` orders accepted mask states.
A class-only correction creates a new catalogue revision with the same box, so
it derives the same staged chip. A changed bbox derives a new
coordinate-addressed chip. A deletion is a new catalogue action with no new
image product.

### Staged products are a cache of catalogue recipes

Every staged ROI product is a fixed function of catalogue data: a chip of
`(ffid, roi_coords)`, mask products of `(ffid, roi_coords, mask_sha256)`, and
heightmap arrays of the fullframe heightmap over the same crop. The staging
key `roi_staging/v{renderer_version}/{site}/{ffid}/roi{n:05}/{roi_coords}/mask-{mask_hash}/`
already spells out that recipe (the ROI number is kept for browsing). The
catalogue therefore stores recipes (ROI state, box, `mask_sha256`) and never
staging keys, and `roi_staging/` can be wiped and rebuilt.

A rendering-rule change bumps a single global renderer version, the
`v{renderer_version}` segment after `roi_staging/`. This was chosen over wiping
staging in place, per-product renderer versions in the key, and version
metadata on unchanged keys. Wiping in place lets an in-flight workflow lose
or re-read a product rendered by different rules, and mixed deployments write
different content to one key. Per-product versions add key structure and
bump discipline for changes expected to be rare. Metadata keeps overwriting
keys in place. With renderer versions, a key always holds the same content, so
concurrent renders need no locking, an old renderer version stays readable until
its workflows finish, and it is deleted later as one prefix. The cost is a
full re-render on each bump, as wiping already required.

Targets for segmentation, features, and morphotype carry recipe references.
A materialization step in front of each pixel-reading task except
segmentation (see below) checks staging,
renders what is missing, and passes S3 references to the task, so task
inputs stay simple `S3ObjectRef`s while results record durable recipe
inputs. A union of S3 and database references on targets was rejected because
every consumer would have to handle both. Materialization is batched by
`ffid` because rendering one chip from a 20k-pixel PNG means decoding the
whole image; the reserved chunked `fullframe_zarr/` store should make crops
cheaper, and batching applies there too. The batching implementation is
still open.

Canonical products under `roi_chips/` and the other `roi_*` prefixes are
durable published copies, not a cache. Each publication is recorded as a
`canonical_publication` catalogue record naming the published `roi_mark` and
mask. Because marks are retained, any earlier publication can be re-rendered
into staging, which keeps canonical copies reproducible without keeping them
as inputs.

### Improv's provenance log is authoritative; index tables serve queries

Scientific records follow Improv's batch-producer model
(https://github.com/WHOIGit/improv). Each record is an append-only
provenance envelope in Improv's `provenance` table: `kind` is the record type
(`roi_state`, `mask_state`, `mask_features`, `morphotype_tooth`,
`morphotype_denticle`, `canonical_publication`), `image_id` is the `roiid`,
`source` is the producer id, `timestamp` is the event time (`recorded_at`),
and `data` is the full typed payload with its configuration and checksums.
Fullframes are Improv image records, and every ROI is a child image record
(`parent_image_id` = `ffid`, `roi_index` = ROI number); ROI boxes stay in
`roi_state`, not on the image record, because review can change them.

Each kind has an Improv provenance plugin whose index table, named after the
kind, holds a deterministic projection of the envelope: the queryable
fields, the common identity, revision, and provenance columns, and the
envelope's `data_hash`. The service writes the envelope and its index row
in one request; clients send only the record. `roi_state`, `mask_state` and
`canonical_publication` are indexed first; features and morphotypes get index
tables when their flows are built. Queries and current-state resolution read index tables;
full payloads are fetched by `roiid`, kind, and `data_hash`.

Idempotency follows Improv: writes only append, and readers deduplicate
envelopes on (`image_id`, `kind`, `source`, `data_hash`) and index rows on
their full tuple. A retry therefore collapses only if it resends identical
`data`, so `revision_id`, `recorded_at`, and every other payload field are
fixed before the first write attempt, never stamped at send time.

An earlier draft kept one authoritative table per record type with no
provenance log, rejecting the log because it repeated every row. That was
reversed once Improv's design was known: Improv's read API, deduplication,
REST provenance reads, and plugin registry all hinge on the `provenance`
table, and the repetition costs little at tens of thousands of ROIs. A single
wide index table for all kinds remains rejected: the record families share
only identity and provenance columns, and tooth and denticle heads are
disjoint, so it would be mostly empty.

`mask_geometry` is not a provenance kind. It is content, not an event, and
carries no provenance (that lives on `mask_state`), so it stays a
content-addressed table in the `ichthyolith-db` service, written through
its own geometry route and deduplicated on `mask_sha256` at read. Making it a
provenance kind was rejected because every RLE would be stored twice. Prefect keeps its own execution logs,
which payloads reference by run ID. Feature dictionaries remain in the
payload until their vocabulary stabilizes. Table columns and writers are
summarized in `design/ROI-DB.md`.

### The catalogue is the `ichthyolith-db` service

Improv was first planned as a library that flows open locally. Workers on
other machines and downstream readers also need the catalogue, and
amplify-db-utils' DuckDB/Parquet store is not safe for concurrent writers (its
table registry is read-modified-written without locking). So the catalogue is
an Improv service, packaged with the ichthyolith plugins and a client in the
`ichthyolith-db` repo, and it is the only writer of the columnar store.
Flows and workers write envelopes over HTTP through `IchthyolithImprovClient`,
an `ImprovClient` subclass that adds the provenance, geometry, registry, and
plugin-index routes the bundled client lacks. The client fixes every field of a state except its mark, including
`revision_id`, before writing; the service allocates the mark keyed by
`revision_id` and stamps it into the record, so
a retry gets the same mark back and concurrent writers cannot collide. Development runs the service on SQLite and Parquet on
the service's local disk, so the Parquet store still stays off S3; production
uses VAST Tables and Postgres. Persisted-record schemas and the shared
identifier and box types live in `ichthyolith-db`, so the service never
depends on ichthyoflow; ichthyoflow imports them and keeps the flow and task
contracts and the pure core.

### SQL owns reference and operational state, in two places

The `ichthyolith-db` service's own SQL database is authoritative for the
small, relational hierarchy `site → sample → ssid → fullframe (ffid)`, as
well as instruments, imaging configurations, registered models, and the
exceptional object links, so workers reach it through
`IchthyolithImprovClient`. `ichthyoflow` keeps only its operational ledgers:
ingest and other operations, and Label Studio review dispatch/import records.
A fullframe registration uniquely binds an `ffid` to its `ssid` and
acquisition context before scientific products are written.

Columnar image and record-type rows repeat query-critical identifiers such
as `site`, `ssid`, and `ffid`; this denormalization avoids SQL joins in
scientific queries. SQL does not own or overwrite ROI, mask, or morphotype
scientific state; object links are its only scientific records, and they are
append-only. The service uses SQLite in development and Postgres in
production.

### Label Studio integration uses a bounded operational ledger

ichthyoflow's SQL ledger records each review dispatch and each imported Label Studio export, with
the target revision, external project/task IDs, import checksum, and resulting
provenance event. It does not mirror Label Studio's arbitrary internal task
state. The imported annotation itself is a new columnar scientific revision,
so repeated exports remain auditable and imports can be made idempotent.

### Cross-store writes are reconciled, not distributed transactions

An ingest or review import first creates an SQL operational task, then writes
S3 assets and append-only columnar records. It is marked complete in SQL only
after the scientific write succeeds. Retries use durable identifiers and
checksums; incomplete tasks are reconciled rather than relying on a
transaction across SQL, columnar storage, and S3.

### Prefect runs automation; revisions describe science

Prefect flow and task run identifiers are execution provenance only. They do
not identify scientific revisions or S3 keys. Flow tasks accept and return
Pydantic records of IDs and asset references, write arrays to object storage,
and persist revisions before releasing downstream work.

Human review is asynchronous: an automated flow creates a Label Studio task
and ends; a later import flow parses an export, appends a human revision, and
creates products only when needed.

### Segmentation reads a fullframe window, not a staged chip

sam2plus cuts a window (default 1024 px) of the canonical fullframe around
each box prompt, so SAM sees context and the box is not squeezed against an
image edge. A tight staged chip would lose both, and a padded staging product
would add a second crop rule. Segmentation therefore reads the canonical
fullframe directly, batched by fullframe (one read and one model load per
run), and the window options join the inference configuration. Other
pixel-reading tasks keep reading staged chips of the tight box. SAM2 runs with
`multimask_output=False`; comparing its three candidate masks to flag reviews
may come later.

### Feature extraction is its own flow around an external extractor

Segmentation (`segment-rois`) runs on GPU over the canonical fullframe and
does not need heightmaps or pixel sizes. Feature extraction runs on CPU, reads
staged `mask.png` and unmasked `heightmap.npy` plus fullframe pixel sizes
(`pixel_size_um`, and optional `pixel_size_y_um` for non-square pixels), and
delegates measurement to an external library (`design/feature_extractor_interface.py`)
updated on its own schedule. Running it as a separate flow over accepted masks
lets a new extractor version re-measure existing masks without touching mask
history, and handles human-edited masks the same as inferred ones.

The extractor never reads S3 or the catalogue: the flow materializes staged
products, passes local files or arrays directly via the external library's
`FeatureInput`/`extract_features` interface (no redundant internal request
schemas), and appends one `mask_features` record (`FeatureExtractionResult`)
per measured object. Resolved options are hashed as `inference_parameter_hash`
and the extractor version goes in `tool_versions`; per-batch feature
descriptions (`feature_list`) stay batch-level metadata rather than being
duplicated on every object row. Objects the extractor fails on are reported in
the flow result and not persisted.

### Models and inference parameters are content-identified

Model files live under `s3://paleofishes/models/` with no naming
convention yet, so a model is identified by file name plus content hash
(SHA-256 of a single model file; directory exports are not supported). `inference_parameter_hash` hashes the RFC 8785 canonical JSON of the
fully resolved configuration: defaults filled in so omitted and explicit
defaults agree, sorted keys so order cannot matter, and a hash-format
version. ichthyoflow computes it for every producer from the options the
producer reports as applied; sam2plus and sati do not hash. Tool versions,
models, and input images are excluded: tool versions
go in provenance, and a recipe identity hashes model references, parameter
hash, and tool versions together where one identity is needed. So "did the
settings change?" is answerable on its own. Masks are reproducible only on
the same device type, since GPU kernels are not always bit-identical. RFC 8785 writes `5.0` as `5`, so no option may
take its meaning from a number's type; options state their mode explicitly.

### Margins share one meaning across masks and boxes

`margin` with `margin_mode` (`pixels`, `box_hwavg_fraction`,
`mask_hwavg_fraction`) replaces the Label Studio backend's `dilate`, whose
float meant a radius fraction and whose integer meant pixels. In both fraction
modes, `margin = f` increases width and height by `f * (w + h) / 2` total (new
average side `(1 + f) * (w + h) / 2`), which is `q = f * (w + h) / 4` pixels
per side (rounded halves up, clipped to the fullframe):
- `box_hwavg_fraction` applies this to the ROI box `(w, h)`.
- `mask_hwavg_fraction` applies the same formula to the mask's tight box
  `mbox` `(w_m, h_m)` and uses `q` as the outward mask dilation radius (in
  postprocessing) or `mbox` padding per side (in canonical crops).

The canonical crop defaults to `margin = 0.1` in `box_hwavg_fraction` mode
(the same pixels as the earlier `avg10` rule); when an ROI has a `verified`
mask, it may instead use `mask_hwavg_fraction`. Inference inputs accept
`auto_verify: bool = False` (off by default) to bypass human verification when
explicitly requested. Resolved pixels and boxes are stored because float
rounding at a half could differ between implementations.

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
- [The S3 target does not honour conditional writes: VAST (`paleofishes`
  bucket, probed 2026-12-02 with `scripts/probe_s3.py`) silently ignores
  `If-None-Match: *` and overwrites; RustFS honours it] → Never-overwrite and collision checks SHALL NOT
  depend on them: writers HEAD the key and compare its `x-amz-meta-sha256`
  before a PUT. Content-addressed keys make a lost race harmless (both writers
  write identical bytes). A conditional PUT may be added only as an optional
  extra on endpoints that support it.
- [Label Studio brush RLE is mis-converted, e.g. transposed, thresholded
  differently, or offset] → Test round trips with non-square asymmetric masks,
  binarize with `alpha > 0`, and reject reduced-resolution task images.
- [pycocotools changes its RLE output or stops being packaged; the original
  cocodataset/cocoapi is dormant and PyPI releases come from the
  ppwwyyxx/cocoapi fork] → `mask_sha256` depends on the exact compressed
  string, so golden-value tests pin the encoder's output. The format is small
  (column-major runs, deltas, 6-bit ASCII chunks) and can be ported if needed;
  any port must pass the same golden tests.
- [The catalogue service is a single point of failure for every writer] →
  Writers fix their payloads before the first attempt and retry; envelopes
  deduplicate, so a service outage delays work but cannot duplicate or lose
  history.
- [The improv client and service drift apart] → ichthyoflow and the service
  image build from the same `ichthyolith-db` submodule commit in
  `ichthyoflow-deploy`.
- [A fractional margin rounds differently in two implementations] → Store the
  resolved pixels and boxes, and have readers use them.
- [RFC 8785 makes `5` and `5.0` identical] → Give every numeric option an
  explicit mode or unit; never infer meaning from the number's type.
- [Mask products drift from catalogue geometry] → Treat geometry as the
  authority and regenerate products from it rather than hashing PNG bytes.
- [Coordinate rounding produces inconsistent chip keys] → Validate one
  inclusive/exclusive coordinate convention and canonical fixed-width
  hexadecimal encoder.
- [A multi-object ROI cannot be represented by the common mapping] → Record
  the extra objects as SQL `additional_object` links and have each mask and
  morphotype record name its `objid`.
- [Human review is delayed or unavailable] → Persist inference revisions
  immediately and allow downstream policies to distinguish drafts from
  validated outputs.
- [Taxonomy references evolve] → Version generated taxonomy modules and store
  taxonomy version on every morphology revision.
- [A cross-store write partially fails] → Retain an SQL task record with stable
  identifiers and reconcile it against S3 and columnar provenance.
- [Label Studio lifecycle drifts from local state] → Store dispatches and
  imports only; do not mirror external task status.

## Migration Plan

1. Add SQL reference/operational registrations, schemas, taxonomy definitions,
   and storage-key helpers without moving historical products.
2. Implement catalogue writers and readers that support append-only records.
3. Implement Prefect flows with inference-only paths, then enable Label Studio
   imports.
4. Backfill or migrate existing data only after validating sample S3 and
   catalogue records; retain old keys as immutable historical references.
5. Roll back by disabling new flow deployments and preserving written records
   and objects for audit; do not delete append-only products.
