# Spec Delta

## Purpose

Defines durable Prefect and Label Studio handoffs for ingestion, segmentation,
feature extraction, and morphotype classification without retaining human work
inside a running orchestration flow.

## ADDED Requirements

### Requirement: Automated tasks exchange durable references
The system SHALL use validated task input and output records containing
identifiers, revision references, checksums, and object-store keys. Tasks
SHALL NOT require downstream tasks to receive fullframe imagery, masks, or
heightmap arrays as transient orchestration results.

#### Scenario: Retry reuses a durable inference result
- **WHEN** an inference task is retried after it has persisted its result
- **THEN** downstream work SHALL be able to consume the persisted reference
  without requiring the prior task's in-memory result

### Requirement: Targets reference ROI and mask inputs by catalogue recipe
Segmentation, feature, and morphotype targets SHALL identify their inputs by
catalogue recipe: the ROI state (`roiid`, `roi_mark`, box) and, where a mask
is used, its `mask_sha256`. Targets SHALL NOT carry `roi_staging/` keys, and
results SHALL record these recipe references as their inputs.

#### Scenario: Morphotype result survives a staging wipe
- **WHEN** `roi_staging/` is deleted after a morphotype inference
- **THEN** the inference record SHALL still identify the exact ROI state and
  mask it classified

### Requirement: Pixel-reading tasks are preceded by materialization
Before a task that reads ROI pixels, the workflow SHALL run a materialization
step that checks the current renderer version for each required product,
renders any missing product from its recipe, and passes the resulting S3
references to the task. Task results SHALL record the renderer version of
the products they read. Segmentation is the exception: it reads a window of
the canonical fullframe and needs no staged product.

#### Scenario: Missing chip is rendered before classification
- **WHEN** a morphotype target's staged chip does not exist
- **THEN** the materialization step SHALL render it and pass its S3 reference
  to the classifier

#### Scenario: Existing staged product is reused
- **WHEN** a required staged product already exists
- **THEN** the materialization step SHALL pass its existing S3 reference
  without rendering it again

#### Scenario: Earlier renderer versions are not reused
- **WHEN** a chip exists beneath `roi_staging/v1/` but the current renderer version
  is 2
- **THEN** the materialization step SHALL render the chip beneath
  `roi_staging/v2/` and SHALL NOT pass the `v1` reference

### Requirement: Materialization is batched by fullframe
The materialization step SHALL group missing products by `ffid` where
possible, so each fullframe source is read once per batch. This SHALL apply to
the full-resolution image and heightmap now and to chunked fullframe storage
when it is defined.

#### Scenario: Many chips from one fullframe
- **WHEN** forty missing chips belong to one `ffid`
- **THEN** the materialization step SHALL read that fullframe once to render
  all forty

### Requirement: Segmentation reads a window of the canonical fullframe
Segmentation SHALL prompt SAM2 (through sam2plus) with each ROI's box on a
window cut from the canonical fullframe around that box, not on a staged chip.
The window options (patch size, fullframe resize) SHALL be part of the
inference configuration and therefore of the mask's recipe.

#### Scenario: Context around the box is visible to SAM
- **WHEN** an ROI box of 200 x 150 px is segmented with patch size 1024
- **THEN** SAM SHALL receive a 1024 px window of the fullframe containing the
  box, and the box prompt SHALL be offset into that window

#### Scenario: The resulting mask is in fullframe coordinates
- **WHEN** sam2plus returns a mask for a window
- **THEN** the mask SHALL be recorded as geometry over its tight box in
  fullframe coordinates, independent of the window

#### Scenario: Window options change the recipe
- **WHEN** two runs segment the same ROI state with patch sizes 1024 and 2048
- **THEN** their inference parameter hashes SHALL differ

### Requirement: Segmentation requests are batched by fullframe
A `MaskSegmentationRequest` SHALL carry one canonical fullframe reference, the
ROI states to segment on it, the model reference, and the inference parameter
hash. A run SHALL segment every ROI in the request, loading the model once.

#### Scenario: One run segments a fullframe's ROIs
- **WHEN** a fullframe has forty validated ROI states awaiting masks
- **THEN** one segmentation run SHALL receive all forty states and SHALL read
  the fullframe and load the model once

#### Scenario: Drafts may be segmented
- **WHEN** a request includes draft ROI states
- **THEN** their masks SHALL be recorded under the draft ids, as for drafts in
  general

### Requirement: Segmentation uses one SAM2 mask per prompt
Segmentation SHALL call SAM2 with `multimask_output=False` and record the one
mask with its predicted score. The ichthyoflow defaults SHALL be the
`sam2.1_hiera_large` model, patch size 1024, `mask_size_threshold` 1 (keep
the largest connected component), no hole filling, and margin 0.

#### Scenario: Defaults are recorded in the configuration
- **WHEN** a segmentation run uses the defaults
- **THEN** its resolved inference configuration SHALL list each default value
  explicitly, including `margin` 0 with its `margin_mode`

### Requirement: Models are identified by file name and content hash
Model files usable by flows SHALL live under
`s3://paleofishes/ichthyolith_models/`. A model reference SHALL be the file
name plus the SHA-256 of its bytes; a directory-style export SHALL be
identified by a tree hash of its sorted relative paths and per-file SHA-256s,
as sati's `model_hash` v2. Results SHALL record the model reference.

#### Scenario: A retrained model cannot reuse an identity
- **WHEN** a model file is replaced by a retrained file of the same name
- **THEN** its model reference SHALL differ, because its SHA-256 differs

#### Scenario: A directory export is identified by its contents
- **WHEN** two directory exports hold identical files at identical relative
  paths under different root names
- **THEN** they SHALL have the same model reference hash

#### Scenario: A worker uses a cached copy
- **WHEN** a worker has a local copy of a model file
- **THEN** it SHALL use the copy only if its SHA-256 matches the model
  reference

### Requirement: Inference parameters are identified by a canonical hash
`inference_parameter_hash` SHALL be the SHA-256 of the RFC 8785 canonical
JSON of a hash-format version and the fully resolved inference options, every
default filled in and every mode explicit. Tool and library versions, model
references, and the images being inferred SHALL be excluded. Results SHALL
record tool versions in provenance.

#### Scenario: Key order does not matter
- **WHEN** two configurations contain the same keys and values in different
  orders
- **THEN** their parameter hashes SHALL be equal

#### Scenario: Omitted and explicit defaults are equal
- **WHEN** one configuration omits `patch_size` and another sets it to its
  default 1024
- **THEN** their parameter hashes SHALL be equal

#### Scenario: Integer and float spellings are equal
- **WHEN** one configuration has `margin` 5 and another `margin` 5.0, both with
  `margin_mode` `pixels`
- **THEN** their parameter hashes SHALL be equal, because RFC 8785 writes both
  as `5`, and the meaning SHALL come from `margin_mode`, never from the number's
  type

#### Scenario: The inferred image is not part of the hash
- **WHEN** one configuration is applied to two different fullframes
- **THEN** both runs SHALL record the same parameter hash

#### Scenario: A tool upgrade keeps the parameter hash
- **WHEN** the same options are run before and after a sam2plus upgrade
- **THEN** both runs SHALL record the same parameter hash and different tool
  versions in provenance

### Requirement: Results identify their recipe
Where a result needs one identity for how it was made, its recipe identity
SHALL be the SHA-256 of the RFC 8785 canonical JSON of its model references,
its `inference_parameter_hash`, and its tool versions (for example the
sam2plus version, SAM2 commit, or sati version).

#### Scenario: Recipe identity separates settings from software
- **WHEN** two masks share model references and parameter hash but were made
  by different SAM2 commits
- **THEN** their parameter hashes SHALL be equal and their recipe identities
  SHALL differ

#### Scenario: Masks are reproducible on one device type
- **WHEN** a recipe is rerun on the same device type
- **THEN** it SHALL produce the same masks; across device types masks MAY
  differ, because GPU kernels are not always bit-identical

### Requirement: Catalogue writes go through the catalogue service
Flows and workers SHALL read and write catalogue records, `mask_geometry`,
and the registry (sites, samples, slide sections, fullframes, `object_link`)
through the `ichthyolith-improv` service with `IchthyolithImprovClient`, never
by opening its stores directly. Persisted-record schemas and shared identifier
and box types SHALL come from `ichthyolith-improv`; ichthyoflow SHALL own flow
and task contracts and its operational ledgers.

#### Scenario: Two workers commit at the same time
- **WHEN** two workers commit ROI states concurrently
- **THEN** both SHALL send envelopes to the service, which is the only writer
  of the columnar store

#### Scenario: A retried commit through the service deduplicates
- **WHEN** a worker resends an identical envelope after a timeout
- **THEN** readers SHALL see one envelope and one index row, as for any retried
  write

#### Scenario: A worker resolves an FFID through the registry
- **WHEN** a worker needs a fullframe's registration or an `object_link`
- **THEN** it SHALL read it from the service with `IchthyolithImprovClient`

### Requirement: The service allocates marks from client revision ids
A client SHALL fix a `revision_id` before writing a ROI or mask state. The
service SHALL allocate the state's mark (`roi_mark`, `roi_mask_mark`) keyed
by that `revision_id`, so a retry receives the mark already allocated and
concurrent writers cannot take the same mark.

#### Scenario: A retry gets the same mark
- **WHEN** a client resends a state with the same `revision_id` after a timeout
- **THEN** the service SHALL return the mark allocated to the first attempt and
  SHALL NOT allocate another

#### Scenario: Concurrent writers get distinct marks
- **WHEN** two workers write states for one `roiid` with different
  `revision_id`s at the same time
- **THEN** the service SHALL allocate them different, increasing marks

### Requirement: Ingestion persists inference before review
The ingestion workflow SHALL create canonical fullframe products, persist an
inference ROI revision, and then either commit it for downstream work or
create a human review task.

#### Scenario: Inference is routed for human ROI review
- **WHEN** ROI review is requested
- **THEN** the workflow SHALL persist the inference revision and return a
  durable Label Studio task reference before ending

### Requirement: Inference can optionally skip human-annotated fullframes
Detection, mask, and morphotype inference SHALL run on every requested FFID
by default, including FFIDs with human states. An optional skip flag SHALL
exclude FFIDs that have any human ROI, mask, or morphotype state and report
them as skipped. Detection on an FFID with existing ROIs SHALL append inference
states to the ROIs it matches at IoU >= 0.5 and SHALL append the other boxes
as drafts. Inference states SHALL NOT override human states.

#### Scenario: Human-annotated fullframe is re-inferred by default
- **WHEN** mask inference runs without the skip flag on an ROI with a human
  mask state
- **THEN** the workflow SHALL append the inferred mask state and its geometry
- **AND** the human mask state SHALL remain current

#### Scenario: Skip flag excludes human-annotated fullframes
- **WHEN** detection is requested with the skip flag for an FFID with human
  ROI states
- **THEN** the workflow SHALL NOT run detection on it and SHALL report it as
  skipped

#### Scenario: Skip flag applies to morphotype inference
- **WHEN** morphotype inference is requested with the skip flag for an FFID
  whose only human states are morphotype labels
- **THEN** the workflow SHALL NOT run morphotype inference on its ROIs and
  SHALL report the FFID as skipped

### Requirement: Human review uses a separate import workflow
The system SHALL import Label Studio exports through a later workflow rather
than waiting for a reviewer in the originating automated workflow. The import
SHALL append human-created, accepted, corrected, deleted, or split ROI and
mask states with their parent revision references where applicable.

#### Scenario: Reviewer corrects a bounding box
- **WHEN** a Label Studio export changes an inferred bounding box
- **THEN** the import workflow SHALL append a human ROI state with the new
  box and record the inference revision as its parent
- **AND** its coordinate-addressed chip SHALL be materialized when first
  needed

### Requirement: Review dispatches and imports are operational ledger records
The system SHALL record each Label Studio review dispatch and imported export
in SQL/OLTP state. A dispatch SHALL identify its target scientific revision
by `record_type` and `revision_id`, and its external project/task IDs. An import SHALL retain its export reference and
checksum. The system SHALL NOT mirror Label Studio's internal task lifecycle.

#### Scenario: Repeated Label Studio export is imported safely
- **WHEN** an export whose checksum was already imported is submitted again
- **THEN** the system SHALL identify the prior import and SHALL NOT append a
  duplicate scientific revision

### Requirement: Cross-store workflow writes are reconcilable
The system SHALL create an operational ingest or review-import record before
writing S3 assets and columnar scientific records. It SHALL mark that record
complete only after the scientific write succeeds, and SHALL retain incomplete
records for idempotent retry or reconciliation.

#### Scenario: Pipeline retry follows a partial write
- **WHEN** a flow fails after creating an operational record but before its
  columnar scientific record is persisted
- **THEN** a retry SHALL reuse the durable identifiers and reconcile the
  incomplete record without duplicating scientific history

### Requirement: Mask workflows persist inference before review
The mask workflow SHALL persist mask geometry, mask products, and a mask
revision before creating an optional human mask-review task. A human mask
import SHALL convert Label Studio brush masks to COCO geometry and SHALL
append a new mask revision and mask mark, reusing unchanged geometry and
products when applicable.

#### Scenario: Human corrects one mask
- **WHEN** a reviewer changes one inferred mask
- **THEN** the system SHALL append a new mask revision linked to the seed
  revision and retain the unmodified inferred mask products as historical data

### Requirement: Morphotype workflow routes by ROI class
The morphotype workflow SHALL select each eligible ROI-object association,
route tooth and denticle inputs to their respective classifiers, persist the
inference revision, and optionally create a later human-review task. Drafts
SHALL NOT be classified until they have a `roiid`; mask inference MAY run on
drafts.

#### Scenario: Drafts wait for morphotype inference
- **WHEN** morphotype inference is requested for an FFID with 6 numbered ROIs
  and 2 drafts
- **THEN** it SHALL classify the 6 and report the 2 drafts as waiting for
  validation

#### Scenario: Human morphotype review follows inference
- **WHEN** a reviewer submits labels seeded from a morphotype inference
- **THEN** the imported human revision SHALL reference that inference as its
  parent and SHALL omit confidence values for human-supplied labels
