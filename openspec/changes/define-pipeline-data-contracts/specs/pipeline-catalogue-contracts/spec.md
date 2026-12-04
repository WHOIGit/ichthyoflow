# Spec Delta

## Purpose

Defines how `ichthyoflow` interacts with the `ichthyolith-db` catalogue
service's SQL reference tables, append-only Improv provenance records,
precedence rules, and exceptional ROI-object links. Service-internal
provisioning, routing, and storage details are owned by `ichthyolith-db`'s
`stand-up-ichthyolith-db` specs.

## ADDED Requirements

### Requirement: SQL registers reference and acquisition metadata
The `ichthyolith-db` service's own SQL database SHALL be the authority for
sites, samples, slide sections, instruments, imaging configurations, models,
fullframe registrations, and `object_link`; `ichthyoflow` SHALL reach it
through `IchthyolithImprovClient`. A fullframe registration SHALL bind one
`ffid` to one `ssid` and its acquisition context, including `zoom` and
`instrument`. Columnar records SHALL retain their registered identifiers for
query filtering.

#### Scenario: ichthyoflow keeps only its operational ledgers
- **WHEN** `ichthyoflow` records a running operation or a Label Studio dispatch
  or import
- **THEN** it SHALL write its own operational ledger, while registrations and
  object links SHALL be written to the `ichthyolith-db` service

#### Scenario: Fullframe registration establishes lineage
- **WHEN** a fullframe is accepted for ingestion
- **THEN** the system SHALL register its `ffid` with its parent `ssid` before
  writing scientific products
- **AND** the registered identifiers SHALL be present on its columnar image
  records and index rows as provenance

### Requirement: Registrations record each sample part separately
The normalized SQL registrations (`site`, `sample`, `slide_section`, and
`fullframe`) SHALL store `site_type`, `site_number`, `internal_id`,
`core_hole`, `core_type`, `core_section_half`, `core_topbottom_depth`, and
`slide_id` as separate queryable fields.

#### Scenario: Slide sections are filterable by sample part
- **WHEN** a user queries slide sections from hole `C` of site `IODP-U1553`
- **THEN** the system SHALL resolve them from the registered `site` and
  `core_hole` fields without parsing `ssid` strings

### Requirement: Scientific lineage is append-only in the columnar store
The system SHALL retain ROI, mask, and morphotype states as append-only
Improv provenance records and their per-kind index tables. SQL/OLTP records
SHALL NOT overwrite or become the authority for those scientific states or
their lineage. The exceptional object links are the one SQL-held scientific
record; they are append-only too.

#### Scenario: ROI split retains its predecessor and successors
- **WHEN** human review splits one ROI into two new ROIs
- **THEN** the columnar store SHALL retain the original ROI state and the two
  new ROI states, each new state naming the original as its parent revision
  with action `split`

### Requirement: Scientific records are Improv provenance envelopes
The system SHALL write each scientific record as an append-only Improv
provenance envelope: `kind` = record type, `image_id` = the ROI's id (`roiid`,
or the draft id), `source` = producer id, `timestamp` = event time
(`recorded_at`), and `data` = the full typed payload with its configuration
and checksums. The envelope SHALL be the authoritative record of its revision.

#### Scenario: ROI state is an envelope on the ROI image
- **WHEN** an inferred `roi_state` is committed for `roi00007`
- **THEN** the system SHALL append a provenance envelope with `kind`
  `roi_state` and `image_id` equal to that `roiid`
- **AND** the ROI SHALL have an image record whose `parent_image_id` is its
  `ffid`

### Requirement: Every ROI has an image record
Every ROI, drafts included, SHALL be an Improv image record whose
`parent_image_id` is its `ffid`. A numbered ROI's `roi_index` SHALL be its ROI
number; a draft's image record has no `roi_index`.

#### Scenario: A draft has an image record
- **WHEN** detection appends a draft ROI state
- **THEN** an image record with the draft id and the FFID as parent SHALL exist

### Requirement: Envelopes are deterministic so retries deduplicate
A writer SHALL fix every payload field except the mark, including
`revision_id` and `recorded_at`, before the first write attempt. The service
SHALL allocate the mark for that `revision_id`, so a retried write receives
the same mark and resends byte-identical `data`. Readers SHALL deduplicate
envelopes on Improv's identity (`image_id`, `kind`, `source`, `data_hash`)
and index rows on their full column tuple.

#### Scenario: Retried commit does not duplicate a revision
- **WHEN** a commit task writes an `roi_state`, fails afterwards, and is
  retried by the orchestrator
- **THEN** a reader SHALL see exactly one envelope and one index row for that
  revision

### Requirement: Each record kind has an index table
The `ichthyolith-db` service SHALL maintain one append-only index table per
indexed record kind, named after its kind and owned by one of its Improv
provenance plugins. Each index row SHALL be a deterministic projection of one
envelope carrying the kind's queryable fields, the common columns, and the
envelope's `data_hash`. `ichthyoflow` SHALL never write index rows directly.

#### Scenario: Indexed kinds now and later
- **WHEN** the catalogue is provisioned
- **THEN** `roi_state`, `mask_state`, and `canonical_publication` SHALL have
  index tables, while `mask_features`, `morphotype_tooth`, and
  `morphotype_denticle` envelopes are stored without one until their flows are
  built

#### Scenario: Records of one type are read from one index table
- **WHEN** a reader requests every mask state of one `ffid`
- **THEN** it SHALL read the `mask_state` index table without inspecting
  payload contents or any other table

#### Scenario: Mask geometry is not a provenance kind
- **WHEN** a new mask is recorded
- **THEN** its geometry SHALL be written to `mask_geometry` (see
  `mask-geometry-contracts`), not as a provenance envelope

#### Scenario: Index row leads back to its payload
- **WHEN** a reader holds a `roi_state` index row
- **THEN** it SHALL retrieve the full payload from the provenance envelope
  with that row's `roiid`, kind, and `data_hash`

### Requirement: Index tables share common columns
Each index table SHALL hold only its own kind and SHALL carry the common
identity (`site`, `ssid`, `ffid`, `roiid`, `objid`), revision, and provenance
columns. Prefect execution logs SHALL stay in Prefect; rows SHALL reference
them only by `prefect_flow_run_id` and `prefect_task_run_id`.

#### Scenario: Tooth and denticle heads stay in separate tables
- **WHEN** tooth and denticle morphotype records are indexed
- **THEN** tooth head columns SHALL exist only in `morphotype_tooth` and
  denticle head columns only in `morphotype_denticle`

#### Scenario: Current ROI state is read from its index table
- **WHEN** a reader needs the current state of an `roiid`
- **THEN** it SHALL select the `roi_state` row that takes precedence for that
  `roiid`: the highest `roi_mark` among human states, or the highest
  `roi_mark` overall when it has no human state

### Requirement: ROI states retain optional detection confidence
An ROI state SHALL record the detector's confidence when one is supplied.
Human-produced ROI states SHALL have no confidence.

#### Scenario: Inferred ROI keeps detector confidence
- **WHEN** a detected ROI with confidence `0.87` is committed
- **THEN** its `roi_state` row SHALL hold `confidence` `0.87`

### Requirement: Catalogue history is append-only and marked
The system SHALL retain every ROI state, mask state, and canonical publication
as an append-only catalogue record. `roi_mark` orders ROI states per
`entity_id`, `roi_mask_mark` orders mask states per `(entity_id, objid)` (with
`objid` null for drafts), and `publication_mark` orders canonical publications
per `roiid`. Current state derives from marks (human outranking inference),
excluding `deleted` and `retired` ROI states from active listings.

#### Scenario: Class-only human correction reuses a chip
- **WHEN** a human changes an ROI class without changing its bounding box
- **THEN** the system SHALL append a new ROI record with a higher `roi_mark`
  and the same box, so it derives the same `roi_coords` and staging chip key
  and requires no new chip

### Requirement: Human states outrank inference states
The current ROI state of an `entity_id` and the current mask state of an
`(entity_id, objid)` pair SHALL be the human state with the highest mark when
any human state exists, and otherwise the inference state with the highest
mark. An inference state appended after a human state SHALL be retained but
SHALL NOT become current; it becomes current only through a later human state
that validates it.

#### Scenario: Re-inference does not override review
- **WHEN** an ROI has a human state at `roi_mark` 3 and re-inference
  appends an inference state at `roi_mark` 4
- **THEN** the current state SHALL remain the human state at `roi_mark` 3

#### Scenario: Validated re-inference becomes current
- **WHEN** a reviewer accepts that inference state and the import appends a
  human state at `roi_mark` 5 with it as parent
- **THEN** the current state SHALL be the human state at `roi_mark` 5

### Requirement: An ROI's object follows from its number
The `objid` of an ROI numbered `n` SHALL be `{ssid}__obj{n:05}` unless an
object link says otherwise. The system SHALL NOT write a record for this
default association. ROIs of different FFIDs of one slide section that share
`n` SHALL therefore depict the same object.

#### Scenario: Re-imaged ROIs share an object without a link
- **WHEN** `TN449-3GC__104-106cm__N1of1_Z200__roi00290` and
  `TN449-3GC__104-106cm__N1of1_Z100__roi00290` exist and no object link
  names either ROI
- **THEN** both SHALL resolve to `TN449-3GC__104-106cm__N1of1__obj00290`
- **AND** no association record SHALL exist for either ROI

### Requirement: Object links record exceptions in SQL
The service SHALL keep exceptions to the default association in an
append-only SQL `object_link` table. A link SHALL be of one kind:
`additional_object` (a further `objid` in an ROI holding inseparable
objects), `reassigned` (a published ROI found to depict another object), or
`canonical` (the ROI chosen as the canonical ROI of its object). A link SHALL
record who decided it, when, and the review it came from.

#### Scenario: A late correspondence does not renumber an ROI
- **WHEN** a reviewer finds that published `..._Z100__roi01241` depicts
  `obj00290`
- **THEN** the system SHALL append a `reassigned` link from that ROI to
  `obj00290` and SHALL NOT change its `roiid`

### Requirement: Object links are constrained in SQL
A changed decision SHALL append a link that supersedes the earlier one, which
SHALL be kept. Current (non-superseded) `object_link` rows SHALL enforce:
`objid` belongs to the ROI's `ssid`, unique `(roiid, objid, kind)`, at most
one `reassigned` per `roiid`, and at most one `canonical` per `objid`. Queries
by `objid` SHALL resolve mapped `roiid`s through `object_link` first.

#### Scenario: Reassigned ROI can also be canonical
- **WHEN** `..._Z100__roi01241` has a current `reassigned` link to `obj00290`
  and a `canonical` link is written for the same `(roiid, obj00290)`
- **THEN** both current links SHALL be accepted because their `kind` differs

#### Scenario: A second canonical link is rejected
- **WHEN** `obj00290` has a current `canonical` link and another one is
  written without superseding it
- **THEN** the write SHALL fail

#### Scenario: A second reassigned link for one ROI is rejected
- **WHEN** a `roiid` has a current `reassigned` link and another `reassigned`
  link is written for that `roiid` without superseding it
- **THEN** the write SHALL fail

### Requirement: The canonical ROI of an object has a default
The canonical ROI of an object SHALL be the ROI selected by its current
`canonical` link. Without one, it SHALL be the object's ROI with a canonical
publication whose FFID was registered most recently.

#### Scenario: A newer imaging becomes canonical by default
- **WHEN** `obj00290` has published ROIs on a `Z200` FFID and a later `Z100`
  FFID, and no `canonical` link
- **THEN** its canonical ROI SHALL be the one on the `Z100` FFID

### Requirement: Exceptional multi-object ROIs retain separate identities
The system SHALL support more than one `objid` for an ROI when objects cannot
be separated into distinct ROI records, through `additional_object` links.
Each mask and morphotype record of such an ROI SHALL name its `objid`.
Splitting the ROI into new ROI numbers remains the preferred correction.

#### Scenario: Two inseparable objects are independently masked
- **WHEN** a human assigns two object identities to one ROI
- **THEN** the ROI SHALL keep its default `objid`, an `additional_object` link
  SHALL name the second, and each mask SHALL name exactly one of them
