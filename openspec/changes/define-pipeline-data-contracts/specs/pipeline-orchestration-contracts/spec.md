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
the products they read.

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
