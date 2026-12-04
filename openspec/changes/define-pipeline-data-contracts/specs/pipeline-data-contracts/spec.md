# Spec Delta

## Purpose

Defines durable identity, storage, and append-only catalogue contracts shared
by the image-ingestion, masking, and morphotype pipeline processes.

## ADDED Requirements

### Requirement: Pipeline identifiers preserve image and object lineage
The system SHALL represent a slide-section identifier (`ssid`), fullframe
identifier (`ffid`), ROI identifier (`roiid`), and physical object identifier
(`objid`). An `ffid` SHALL identify an image version of one slide section, an
`roiid` SHALL identify an ROI within one FFID, and an `objid` SHALL identify
the physical fossil across FFID versions in the same slide section.

#### Scenario: Reimaged slide section retains object identity
- **WHEN** two FFIDs depict the same slide section at different imaging versions
- **THEN** their ROI records MAY have different `roiid` values and SHALL be
  able to reference the same `objid`

### Requirement: Site identifiers name the drilling site without its hole
For drilling-program samples, the system SHALL form `site` as
`{site_type}-{site_number}`, where `site_type` is one of `IODP`, `ODP`, or
`DSDP`, and `site_number` is the program's site number (including the `U`
prefix for IODP sites). The `site` SHALL NOT contain the lab internal
identifier or the core hole letter. Non-drilling sites SHALL use a registered
hyphenated site name; the registered names are `TN449-3GC` and
`Methods-2026`.

#### Scenario: Legacy site folder name is normalized
- **WHEN** a legacy sample is recorded as site `33_U1553B`
- **THEN** its `site` SHALL be `IODP-U1553`
- **AND** `033` SHALL be recorded as its `internal_id` and `B` as its
  `core_hole`

#### Scenario: Non-drilling sites use registered names
- **WHEN** legacy sites `TN449_3GC` and `Methods_1` are registered
- **THEN** their `site` values SHALL be `TN449-3GC` and `Methods-2026`

### Requirement: Slide-section identifiers follow a fixed grammar
For drilling-program samples the system SHALL form
`ssid = {internal_id}__{site}__{sample}__{Nof}`, where `Nof` is the slide
section ordinal (`N{k}of{n}`) and
`sample = {core_hole}_{core_type}_{core_section_half}_{core_topbottom_depth}`.
When a sample has no core hole, `sample` SHALL omit the `core_hole` segment
and its separator. For non-drilling sites, `ssid` SHALL omit the
`internal_id` segment and `sample` SHALL be the site's registered sample
label.

#### Scenario: Drilling-program identifiers are assembled from sample parts
- **WHEN** internal ID `105`, site `ODP-886`, hole `C`, core `7H`, section
  `5W`, depth `65-68cm`, section `N2of3`, and 200x imaging are registered
- **THEN** the `ssid` SHALL be `105__ODP-886__C_7H_5W_65-68cm__N2of3`
- **AND** the `ffid` SHALL be `105__ODP-886__C_7H_5W_65-68cm__N2of3_Z200`

#### Scenario: Sample without a core hole omits the hole segment
- **WHEN** internal ID `090`, site `DSDP-596`, no hole, core `3H`, section
  `4W`, depth `45-48cm`, section `N1of1`, and 200x imaging are registered
- **THEN** the `ffid` SHALL be `090__DSDP-596__3H_4W_45-48cm__N1of1_Z200`

#### Scenario: Non-drilling identifiers omit the internal ID
- **WHEN** sample `104-106cm`, section `N1of1` at site `TN449-3GC` is imaged
  at 200x
- **THEN** the `ssid` SHALL be `TN449-3GC__104-106cm__N1of1`
- **AND** the `ffid` SHALL be `TN449-3GC__104-106cm__N1of1_Z200`

### Requirement: Internal identifiers are formatted per-site serials
The system SHALL format `internal_id` as an optional series prefix (an
uppercase letter), the serial number zero-padded to three digits, and an
optional suffix letter `A`-`E`. An `internal_id` SHALL be unique within its
site and series and MAY repeat across sites.

#### Scenario: Internal identifier variants are normalized
- **WHEN** legacy internal identifiers `2` and `L1` are registered
- **THEN** their `internal_id` values SHALL be `002` and `L001`

#### Scenario: Malformed internal identifiers are rejected
- **WHEN** an internal identifier `A1x`, `L1-2`, or `16-9` is registered
- **THEN** registration SHALL fail

#### Scenario: Internal identifiers repeat across sites
- **WHEN** internal ID `002` is registered at both `DSDP-386` and `IODP-U1337`
- **THEN** both registrations SHALL be accepted

### Requirement: Internal-id series and legacy suffixes become letters
`L` and `M` are series prefixes. Where a site has more than one internal-id
series (told apart by slide id, or a site revisited later), each series SHALL
receive its own prefix letter so the series stay distinct. Internal IDs of one
number within one series that are told apart by a legacy suffix SHALL carry a
suffix letter: a legacy `-n` becomes the nth letter, an unsuffixed one beside
lettered ones becomes `A`, existing letters are kept, and a suffix with no
sibling is dropped.

#### Scenario: Legacy suffixes become letters
- **WHEN** ODP-1209 DP-series internal identifiers `14`, `14B`, `14C`;
  `15-1` to `15-5`; `16`, `16-2`; `25B`, `25C`; and a lone `6F` are registered
- **THEN** their `internal_id` values SHALL be `D014A`, `D014B`, `D014C`;
  `D015A` to `D015E`; `D016A`, `D016B`; `D025B`, `D025C`; and `D006`

#### Scenario: A site with two internal-id series prefixes each series
- **WHEN** ODP-1209 slide `CP07` internal ID `25` and slide `DP55` internal ID
  `25B` are registered
- **THEN** their `internal_id` values SHALL be `C025` and `D025B`

### Requirement: Image, ROI, and object identifiers extend the slide section
The system SHALL form `ffid = {ssid}_{zoom}`, where `zoom` is `Z` followed by
the integer magnification, with no lowercase `z` and no trailing `x`; Yale
Hull-lab frames keep their legacy zoom `X{n}`. A focused re-image of an area
of a slide section (a focus area) SHALL keep the slide section's `ssid` and
insert `_fa{n}` before the zoom: `ffid = {ssid}_fa{n}_{zoom}`, with `n` numbered
per `ssid` across all zooms. The system SHALL form
`roiid = {ffid}__roi{n:05}` and `objid = {ssid}__obj{n:05}`.

#### Scenario: A focus area shares its slide section's ssid
- **WHEN** the big tooth of slide section `069__DSDP-596__3H_3W_80-83cm__N1of2`
  is re-imaged at X5 as focus area 1
- **THEN** its `ffid` SHALL be `069__DSDP-596__3H_3W_80-83cm__N1of2_fa1_X5`
- **AND** its objects SHALL share `objid` values with that slide section's
  other FFIDs

#### Scenario: Focus areas are numbered per slide section
- **WHEN** slide section `069__DSDP-596__3H_3W_80-83cm__N1of2` already has
  focus area `fa1_X5` and a second area is imaged at `Z500`
- **THEN** the new `ffid` SHALL end in `__N1of2_fa2_Z500`

#### Scenario: Yale Hull-lab frames keep the X zoom
- **WHEN** a Yale Hull-lab frame with legacy zoom `X5` is registered
- **THEN** its `zoom` SHALL be `X5`
- **AND** a Yale Hull-lab legacy zoom typo `X6` to `X10` SHALL normalize to `X5`

#### Scenario: ROI and object identifiers share an ordinal
- **WHEN** ROI number 1 is detected in `TN449-3GC__104-106cm__N1of1_Z200`
- **THEN** its `roiid` SHALL be `TN449-3GC__104-106cm__N1of1_Z200__roi00001`
- **AND** its initial `objid` SHALL be `TN449-3GC__104-106cm__N1of1__obj00001`

#### Scenario: Legacy zoom spellings normalize to one form
- **WHEN** a legacy FFID ends in `_z200x`, `_Z200x`, or `_Z200`
- **THEN** the normalized `zoom` SHALL be `Z200`

### Requirement: Imported ROI sets keep their numbers
An import MAY submit an initial set of numbered ROIs for a fullframe, for
example hand-verified ROIs that keep their historic AutoMorph object numbers.
The catalogue SHALL accept those ROI numbers as given, gaps included. Matching
ROIs to AutoMorph objects is the importing process's job and is out of scope
here. Other new ROIs, and fullframes with no import, SHALL be numbered from
the slide section's next free number in ROI reading order, which is 1 for a
new slide section.

#### Scenario: Imported numbers are kept with their gaps
- **WHEN** an import submits ROIs numbered 3, 17 and 290 for one FFID
- **THEN** their `roiid`s SHALL end in `__roi00003`, `__roi00017` and
  `__roi00290`

### Requirement: A token ROI can reserve an AutoMorph series
To reserve the numbers of a fullframe's AutoMorph series, an import MAY
include a token ROI carrying the series' last number, followed at once by a
`deleted` state with no box. The token SHALL count as an assigned ROI number
but SHALL be excluded from current-state queries and from materialization.

#### Scenario: Numbering continues after the token
- **WHEN** an import includes token ROI 1178 followed by its `deleted` state,
  and a hand-drawn ROI is validated later on that slide section
- **THEN** the token SHALL NOT be returned as a current ROI or materialized
- **AND** the new ROI SHALL be numbered 1179

### Requirement: New ROI numbers follow sweep-line reading order
The system SHALL number a batch of newly validated ROIs of one fullframe consecutively
from the slide section's next free number, in ROI reading order (reference: `order_localizations`, ported to
`core/numbering.py`). Reading order sweeps the boxes
by top edge `y1`. A box starting above the current row band's bottom edge
joins the band and extends it downward; otherwise it starts a new band. Each
band is ordered left to right by `x1`. Ties keep input order. Zero-height
boxes SHALL be rejected.

#### Scenario: Row bands are numbered left to right, top to bottom
- **WHEN** a fullframe with no AutoMorph history has ROIs validated with boxes
  (`x1`, `y1`, height) A (70, 0, 20), B (10, 5, 10), C (80, 50, 10), and
  D (20, 45, 10)
- **THEN** B, A, D, and C SHALL be numbered 1, 2, 3, and 4

#### Scenario: Vertically chained overlaps share one row band
- **WHEN** boxes A (10, 0, 10), B (50, 8, 10), and C (90, 16, 10) each
  overlap the next vertically and box D (0, 26, 5) starts below them
- **THEN** A, B, C, and D SHALL be numbered in that order, even though C does
  not overlap A

#### Scenario: Touching boxes start a new row band
- **WHEN** box A (90, 0, 10) ends at row 10 and box B (0, 10, 10) starts there
- **THEN** A SHALL be numbered before B

### Requirement: ROIs start as drafts
A new ROI box SHALL be a draft until a person validates it, unless it takes a
matched object's number (see "Reimaged ROIs adopt matched object numbers"). A
draft is an ROI without a set id: it has no ROI number, `roiid`, or `objid`,
and is identified as `{ffid}__draft_{roi_coords}`, which is also the id of its
image record. An FFID's current drafts are the unmatched boxes of its latest
detection.

#### Scenario: Detection on a new fullframe produces drafts
- **WHEN** detection finds 5 boxes on an FFID with no validated ROIs
- **THEN** it SHALL append 5 draft ROI states and assign no ROI numbers

#### Scenario: A later detection supersedes earlier drafts
- **WHEN** detection runs again on an FFID that still has drafts
- **THEN** the new run's unmatched boxes SHALL be the FFID's current drafts

### Requirement: Drafts are numbered when validated
Drafts SHALL be numbered only when validated, by a review import or by
force-validation (a person accepting an FFID's current drafts as they are), as
one batch per FFID.

#### Scenario: Deleted detections leave no number gaps
- **WHEN** a reviewer deletes 2 of those 5 drafts and adds 1 box
- **THEN** the 4 validated ROIs SHALL be numbered 1 to 4 in reading order

#### Scenario: Force-validation numbers drafts as they are
- **WHEN** a person force-validates an FFID with 3 current drafts
- **THEN** the 3 boxes SHALL be numbered as one batch, unchanged

### Requirement: Detection keeps validated ROIs and drafts only new boxes
When detection runs on an FFID with validated ROIs, a box matching exactly one
validated ROI at IoU >= 0.5, with that ROI matching no other box, SHALL be
appended as an inference state of that `roiid`. Every other box, including
ambiguous matches, SHALL become a draft. Only drafts need validation.

#### Scenario: Re-detection drafts only the new box
- **WHEN** an FFID has validated ROIs 1 to 8 and detection finds 9 boxes, 8 of
  which each match one of them
- **THEN** the 8 SHALL be appended as inference states of ROIs 1 to 8
- **AND** only the ninth SHALL become a draft

#### Scenario: A box matching two validated ROIs becomes a draft
- **WHEN** a detected box overlaps validated ROIs 3 and 4 at IoU >= 0.5
- **THEN** it SHALL become a draft and SHALL NOT be appended to either ROI

### Requirement: Validation carries draft states to the roiid
When a draft is numbered, the system SHALL register the `roiid`'s image record
and append its validated ROI state under the new `roiid` with the draft state
as parent, and SHALL append the
draft's current mask state under the `roiid` with the same `mask_sha256`.

#### Scenario: A draft's mask survives numbering
- **WHEN** a draft with an inferred mask is validated as ROI 4
- **THEN** ROI 4 SHALL have a mask state with that mask's `mask_sha256`
- **AND** no new `mask_geometry` row SHALL be appended

### Requirement: ROI numbers are never reused
A slide section's next free ROI number SHALL be one more than the highest ROI
number or `objid` number ever assigned in it, including deleted ROIs and
import tokens. An assigned ROI number SHALL NOT change and SHALL NOT be
reused, even after the ROI is deleted or split; ROIs created later, including
the products of a split, SHALL be numbered as a new batch.

#### Scenario: Later ROIs continue after the highest assigned number
- **WHEN** a fullframe's ROIs were numbered 1 to 12, ROI 12 was deleted, and
  human review adds two ROIs
- **THEN** the new ROIs SHALL be numbered 13 and 14 in ROI reading order

#### Scenario: Numbers are unique across a slide section's FFIDs
- **WHEN** a slide section's `Z200` FFID has ROI numbers up to 1240 and its
  `Z100` FFID has an import token numbered 900
- **THEN** the next new ROI on either FFID SHALL be numbered 1241


### Requirement: ichthyoflow computes ROI numbers
ichthyoflow SHALL compute the next free number itself. One operator is
expected to number a slide section at a time; numbering is not guarded
against concurrent runs.

#### Scenario: A validation batch reads the current highest number
- **WHEN** a review import validates drafts on a slide section whose highest
  assigned number is 40
- **THEN** ichthyoflow SHALL number the batch from 41

### Requirement: Reimaged ROIs adopt matched object numbers
When an FFID is added to a slide section that already has objects, each of
its ROIs that corresponds to an existing object SHALL take that object's
number as its ROI number `n` and SHALL be associated with that `objid`
instead of starting a new object, without needing validation. Its other ROIs
SHALL be drafts, numbered as new ROIs that start new objects with the same
`n` once validated. Until an FFID's cross-image
correspondences are decided, its `roiid`s SHALL NOT be published.

#### Scenario: Matched ROI keeps the object's number
- **WHEN** an ROI of `TN449-3GC__104-106cm__N1of1_Z100` corresponds to
  `TN449-3GC__104-106cm__N1of1__obj00290`
- **THEN** its `roiid` SHALL be `TN449-3GC__104-106cm__N1of1_Z100__roi00290`
- **AND** it SHALL be associated with `obj00290` and SHALL NOT start a new
  object

#### Scenario: Unmatched ROI starts a new object
- **WHEN** the slide section's next free number is 1241 and an ROI of the new
  FFID corresponds to no existing object
- **THEN** it SHALL be a draft until validated
- **AND** once validated its ROI number SHALL be 1241 and its initial `objid`
  SHALL end in `__obj01241`

### Requirement: Cross-image correspondence uses chip placement
The system SHALL place each existing object's canonical ROI chip on the new
fullframe, rescaled by the images' pixel-size ratio, by normalized
cross-correlation (reference implementation: `localize_approx` in
`reverse-localization/src/reverse_localization/approx_localize.py`). It SHALL
fit one similarity transform to the confident placements, rejecting
outliers, map every object's box through it, and match each new ROI to an
object box at IoU >= 0.5.

#### Scenario: Chips are rescaled across zoom levels
- **WHEN** objects from a `Z200` FFID are matched against a new `Z100` FFID
- **THEN** their chips SHALL be scaled to the `Z100` pixel size before
  placement

#### Scenario: Poorly placed objects are mapped by the fitted transform
- **WHEN** most chips place confidently but one object's chip does not
- **THEN** that object's box SHALL still be mapped into the new FFID through
  the transform fitted to the confident placements

### Requirement: Ambiguous cross-image matches block the FFID
A cross-image correspondence is ambiguous when its chip placement is
uncertain or disagrees with the fitted transform, or when one ROI and object
match several of the other. An ambiguous correspondence SHALL block its FFID,
which is reported with the competing candidates and not numbered until a
person resolves it. A decided correspondence SHALL be applied by giving the
ROI the object's number, with no separate association record.

#### Scenario: One object matching two ROIs blocks the FFID
- **WHEN** one existing object's mapped box overlaps two new ROIs at
  IoU >= 0.5
- **THEN** the FFID SHALL be reported as blocked naming the object and both ROIs
- **AND** none of its ROIs SHALL be numbered until the correspondence is resolved

#### Scenario: An object missing from the new image is flagged
- **WHEN** an existing object's mapped box matches no new ROI
- **THEN** the object SHALL be listed as a potentially missed ROI
- **AND** the FFID SHALL NOT be blocked by it

### Requirement: Legacy sample names decompose into sample parts
When registering legacy imagery, the system SHALL derive the sample-part
fields from the legacy site and sample names. A legacy site is either
`{internal_id}_{site_number}{core_hole}` (IODP U1553) or
`{site_type}-{site_number}{core_hole}`. A program-site legacy sample is
`{slide_id}-{internal_id}-{core_type}-{core_section_half}-{core_topbottom_depth}`.
Other legacy filename tokens SHALL be retained only in `ff_original_file`.

#### Scenario: Legacy U1553 fullframe is decomposed
- **WHEN** legacy fullframe `33_U1553B_12H_2W_97-101cm_N1of2_Z200x.png` is
  registered
- **THEN** its fields SHALL be `site_type` `IODP`, `site_number` `U1553`,
  `internal_id` `033`, `core_hole` `B`, `core_type` `12H`,
  `core_section_half` `2W`, `core_topbottom_depth` `97-101cm`, and an empty
  `slide_id`

#### Scenario: Legacy program-site fullframe is decomposed
- **WHEN** legacy fullframe
  `ODP-1209C-DP37-16-2-11H-3W-130-132cm_picked_N1of2_z200x_2d.png` is
  registered
- **THEN** its fields SHALL be `site_type` `ODP`, `site_number` `1209`,
  `core_hole` `C`, `slide_id` `DP37`, `internal_id` `D016B`, `core_type`
  `11H`, `core_section_half` `3W`, and `core_topbottom_depth` `130-132cm`
- **AND** its `ffid` SHALL be `D016B__ODP-1209__C_11H_3W_130-132cm__N1of2_Z200`
- **AND** `picked` SHALL be retained only in `ff_original_file`

#### Scenario: Legacy site without a hole and a lettered internal ID
- **WHEN** legacy fullframe `DSDP-522-SA01-L1-14H-1W-55-57cm_N1of2_z200x_2d.png`
  is registered
- **THEN** `core_hole` SHALL be empty, `slide_id` SHALL be `SA01`, and
  `internal_id` SHALL be `L001`
- **AND** its `ffid` SHALL be `L001__DSDP-522__14H_1W_55-57cm__N1of2_Z200`

#### Scenario: Legacy non-drilling fullframes are decomposed
- **WHEN** legacy fullframes `TN449_3GC_4-6cm_N1of2_z200x.png` and
  `Methods_1_DI_water_z150x.png` (section `N1of1`) are registered
- **THEN** their `ffid` values SHALL be `TN449-3GC__4-6cm__N1of2_Z200` and
  `Methods-2026__1_DI_water__N1of1_Z150`
- **AND** the TN449 `core_topbottom_depth` SHALL be `4-6cm`

### Requirement: SQL registers reference and acquisition metadata
The `ichthyolith-db` service's own SQL database SHALL be the authority
for sites, samples, slide sections, instruments, imaging configurations,
fullframe registrations, and `object_link`; ichthyoflow SHALL reach it through
`IchthyolithImprovClient`. A fullframe registration SHALL bind one `ffid` to
one `ssid` and its acquisition context, including `zoom`. Columnar records
SHALL retain their registered identifiers for query filtering.

#### Scenario: ichthyoflow keeps only its operational ledgers
- **WHEN** ichthyoflow records a running operation or a Label Studio dispatch
  or import
- **THEN** it SHALL write its own ledger, while registrations and object links
  SHALL be written to the service

#### Scenario: Fullframe registration establishes lineage
- **WHEN** a fullframe is accepted for ingestion
- **THEN** the system SHALL register its `ffid` with its parent `ssid` before
  writing scientific products
- **AND** the registered identifiers SHALL be present on its columnar image
  records and index rows as provenance

### Requirement: Sample registrations record each sample part
A sample registration SHALL record `site_type`, `site_number`,
`internal_id`, `core_hole`, `core_type`, `core_section_half`,
`core_topbottom_depth`, and `slide_id` as separate fields.

#### Scenario: Slide sections are filterable by sample part
- **WHEN** a user queries slide sections from hole `C` of site `IODP-U1553`
- **THEN** the system SHALL resolve them from the registered `site` and
  `core_hole` fields without parsing `ssid` strings

### Requirement: Scientific lineage is append-only in the columnar store
The system SHALL retain ROI, mask, and morphotype states as append-only
Improv provenance records and their per-kind index tables. SQL/OLTP records SHALL NOT overwrite
or become the authority for those scientific states or their lineage. The
exceptional object links are the one SQL-held scientific record; they are
append-only too.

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
the same mark and resends byte-identical `data`. Readers SHALL deduplicate envelopes on Improv's
identity (`image_id`, `kind`, `source`, `data_hash`) and index rows on their
full column tuple.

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
envelope's `data_hash`. ichthyoflow SHALL never write index rows.

#### Scenario: Indexed kinds now and later
- **WHEN** the catalogue is provisioned
- **THEN** `roi_state`, `mask_state` and `canonical_publication` SHALL have
  index tables, while `mask_features`, `morphotype_tooth` and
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

### Requirement: Imagery storage is partitioned by product type
The system SHALL store imagery beneath top-level product-type prefixes
followed by `{site}/`: `fullframe_fullres/`, `fullframe_labelstudio/`,
`fullframe_annotated/`, `fullframe_heightmaps/`, `roi_chips/`, `roi_masks/`,
`roi_masked/`, `roi_heightmap_masked/`, `roi_heightmap_arrays/`, and
`roi_staging/` (whose `{site}/` follows a renderer-version segment). Every product
key SHALL contain the `ffid` it derives from.
The `fullframe_zarr/` prefix is reserved and not defined by this change.

#### Scenario: Products of one ROI are found by type
- **WHEN** a reader needs the chip and masked image of one ROI
- **THEN** it SHALL derive each key from the product-type prefix, `site`,
  `ssid`, and `roiid` without listing any directory

#### Scenario: Every product key carries its FFID
- **WHEN** a canonical chip and a staged chip exist for one ROI
- **THEN** the canonical file name SHALL begin with the `roiid`, which
  begins with the `ffid`
- **AND** the staged chip key SHALL have the `ffid` as the directory after
  `roi_staging/v{renderer_version}/{site}/`

### Requirement: Raw fullframes arrive in the inbox
Fullframes that are not yet standardized SHALL be delivered to
`s3://paleofishes/ichthyoflow_inbox/`, outside the imagery prefix, as a
`.tif` image and, when acquired, its instrument height export `.csv`, under
their original file names. Inbox objects SHALL be inputs only, never
canonical products.

#### Scenario: A raw delivery
- **WHEN** an imaging session produces `scan_0042.tif` and its height export
- **THEN** both files SHALL be placed in `ichthyoflow_inbox/` under those names

### Requirement: Ingested raw files move to the done prefix
Once a fullframe is ingested, its raw files SHALL be moved to
`s3://paleofishes/ichthyoflow_inbox_done/` under the same relative path, and
its registration SHALL record their keys there and their SHA-256s.

#### Scenario: Ingested files move to the done prefix
- **WHEN** a fullframe is ingested from `ichthyoflow_inbox/scan_0042.tif`
- **THEN** the file SHALL be at `ichthyoflow_inbox_done/scan_0042.tif` and no
  longer in the inbox, and the registration SHALL record that key and its
  SHA-256

#### Scenario: A move never overwrites
- **WHEN** the done prefix already holds a different object at the target key
- **THEN** the move SHALL fail as a conflict, and the inbox file SHALL stay

### Requirement: Object writes never rely on conditional PUT
VAST S3 does not support `If-None-Match`, so the system SHALL NOT use
conditional PUTs. Before writing an immutable key, a writer SHALL HEAD it and
compare its `x-amz-meta-sha256`: a missing key is written, the same SHA-256 is
a no-op, and a different SHA-256 is a conflict that overwrites nothing. A lost
race on a content- or recipe-addressed key SHALL be harmless because both
writers write identical bytes.

#### Scenario: Rewriting the same content is a no-op
- **WHEN** a retried task writes a mask PNG whose key already holds an object
  with the same `x-amz-meta-sha256`
- **THEN** the writer SHALL skip the PUT and report success

#### Scenario: Different content under an immutable key is a conflict
- **WHEN** a writer finds an existing object with a different
  `x-amz-meta-sha256` under an immutable key
- **THEN** it SHALL raise a conflict and SHALL NOT overwrite the object

### Requirement: Fullframe keys are flat beneath the site
The system SHALL store fullframe products directly beneath
`{fullframe prefix}/{site}/` without an `ssid` directory. The full-resolution
key SHALL be `fullframe_fullres/{site}/{ffid}.png`, the Label Studio
rendition key SHALL be `fullframe_labelstudio/{site}/{ffid}.labelstudio.webp`,
and the heightmap key SHALL be
`fullframe_heightmaps/{site}/{ffid}.heightmap.npz`. Multiple image versions
of one slide section SHALL coexist beneath the same site directory,
distinguished by their `ffid`.

#### Scenario: Two image versions of one slide section coexist
- **WHEN** a slide section is imaged at `Z150` and `Z200`
- **THEN** both full-resolution images SHALL be stored in
  `fullframe_fullres/{site}/` under their distinct `ffid` file names

### Requirement: Fullframe heightmaps are lossless float32 NPZ
The system SHALL store each fullframe heightmap as a compressed NPZ holding
one 2-D float32 array named `heightmap`, bit-identical to the instrument's
height export, with `-1` marking pixels without data. A fullframe without
height data SHALL have no heightmap key. The heightmap grid SHALL NOT be
assumed to match the fullframe pixel grid; consumers SHALL compare shapes.

#### Scenario: Heightmap round-trips exactly
- **WHEN** a Keyence height export is packaged and reloaded
- **THEN** every `heightmap` value SHALL equal the source float32 bit for bit

#### Scenario: Heightmap grid differs from its fullframe
- **WHEN** `TN449-3GC__4-6cm__N1of2_Z200` has a 11250 x 11652 fullframe and a
  22501 x 23304 heightmap
- **THEN** both SHALL be stored unchanged under the same `ffid`

### Requirement: ROI heightmaps require a matching heightmap grid
The system SHALL produce ROI heightmap products (canonical CSVs and staged
NPY arrays) only when the fullframe heightmap has the same shape as the
full-resolution fullframe. Otherwise it SHALL log an error naming the `ffid`
and both shapes and SHALL skip that FFID's ROI heightmap products, while still
producing its other ROI products.

#### Scenario: Mismatched heightmap is skipped with an error
- **WHEN** ROI products are rendered for an FFID with a 11250 x 11652
  fullframe and a 22501 x 23304 heightmap
- **THEN** the system SHALL log an error naming the `ffid` and both shapes
- **AND** SHALL write no `heightmap.csv`, `heightmap_masked.csv`,
  `heightmap.npy`, or `heightmap_masked.npy` for its ROIs
- **AND** SHALL still produce their chips and mask products

#### Scenario: Fullframe without height data
- **WHEN** a fullframe was acquired without a height export
- **THEN** `fullframe_heightmaps/{site}/` SHALL hold no key for its `ffid`

### Requirement: Label Studio fullframes are half-resolution WebP
The system SHALL render each Label Studio fullframe from the full-resolution
image at half its width and height, rounded down, using Lanczos resampling,
and SHALL encode it as lossy WebP at quality 90.

#### Scenario: Label Studio rendition halves the fullframe
- **WHEN** a 19990 x 18242 fullframe is rendered for Label Studio
- **THEN** its `.labelstudio.webp` SHALL be 9995 x 9121 pixels

### Requirement: Label Studio boxes convert through full-resolution size
The system SHALL convert between fullframe pixel boxes and Label Studio
percentage boxes using the full-resolution width and height, never the
WebP rendition's size, rounding imported edges to the nearest pixel with
halves rounded up. An imported box whose every edge is within 2 pixels of
the dispatched ROI state's box SHALL keep the dispatched box exactly.

#### Scenario: Odd-sized fullframe round-trips exactly
- **WHEN** a box with `x1` 10001 on a 19991-pixel-wide fullframe is exported
  to Label Studio and imported unchanged
- **THEN** the imported `x1` SHALL be 10001

#### Scenario: Sub-pixel drift keeps the original box
- **WHEN** a reviewer changes only an ROI's class and the imported box differs
  from the dispatched box by at most 2 pixels on each edge
- **THEN** the new ROI state SHALL carry the dispatched box, so its
  `roi_coords` and staging key are unchanged

#### Scenario: A real box edit is kept
- **WHEN** an imported box moves one edge by 3 pixels or more
- **THEN** the new ROI state SHALL carry the imported box

### Requirement: Annotated fullframes are derived review renditions
The system SHALL store annotated fullframes at
`fullframe_annotated/{site}/{ffid}.annotated.jpg`: the full-resolution image
at one quarter size (rounded down, Lanczos), JPEG quality 90 without chroma
subsampling, with each numbered ROI's current state drawn after resampling
in its class colour. They SHALL be regenerable from the catalogue and SHALL
NOT be an authority for ROI state.

#### Scenario: Annotated rendition quarters the fullframe
- **WHEN** a 21106 x 19799 fullframe is annotated
- **THEN** its `.annotated.jpg` SHALL be 5276 x 4949 pixels
- **AND** each ROI box SHALL be drawn at one quarter of its catalogue
  coordinates

#### Scenario: Annotated rendition shows the cut, the box, and the mask
- **WHEN** ROI 7, a tooth with a current mask, is annotated
- **THEN** its padded canonical cut SHALL be drawn as a solid box labelled
  `007-T` (`{n:03}-{class letter}`)
- **AND** its tight box SHALL be drawn as a dotted box
- **AND** its current mask's outline SHALL be drawn as a dotted line; an ROI
  without a mask SHALL show only its cut and box

### Requirement: Annotated ROI boxes use fixed class styling
Each ROI SHALL be drawn as a 2-pixel box in its class colour: lime for tooth,
cyan for denticle, orange for fragment, and magenta for other. It SHALL be
labelled `{n:03}-{class_letter}` above its top-left corner, outside the box,
in 16-point class-coloured text on a translucent dark background, where
`class_letter` is `T`, `D`, `F`, or `O` respectively.

#### Scenario: First ROI is labelled with number and class
- **WHEN** ROI number 1 of an FFID is a denticle
- **THEN** its annotated fullframe SHALL show its box in the denticle colour
  with the label `001-D`

#### Scenario: Each class has its own letter
- **WHEN** ROIs 2, 3, and 4 of an FFID are a tooth, a fragment, and an other
- **THEN** their labels SHALL be `002-T`, `003-F`, and `004-O`

#### Scenario: Annotated fullframe is redrawn after ROI changes
- **WHEN** an ROI of an FFID is corrected
- **THEN** the system MAY replace that FFID's annotated fullframe
- **AND** the catalogue SHALL remain the record of the ROI change

### Requirement: Dataset exports are frozen copies
The system SHALL materialize a dataset as copies of imagery products beneath
`dataset_exports/{dataset_name}/`, together with a manifest listing each
copied file's source key and SHA-256 checksum. Once an export is finalized,
its files SHALL NOT be modified or deleted, and it SHALL NOT be
group-writable.

#### Scenario: Finalized export is protected from change
- **WHEN** a dataset export is finalized
- **THEN** its directory and files SHALL have group write permission removed
- **AND** later changes to the source products SHALL NOT alter the export

### Requirement: Canonical ROI products are flat beneath the slide section
The system SHALL store canonical ROI products directly beneath
`{roi prefix}/{site}/{ssid}/` as `{roiid}.{product}.{ext}`, with no `objid`
or revision directory. The `objid` of an ROI, and the canonical ROI of an
object, SHALL be resolved from ROI numbers and object links, not path
segments.

#### Scenario: Canonical products of one ROI use fixed suffixes
- **WHEN** the system writes all canonical products for one ROI
- **THEN** the keys SHALL be `roi_chips/{site}/{ssid}/{roiid}.chip.png`,
  `roi_masks/{site}/{ssid}/{roiid}.mask.png`,
  `roi_masked/{site}/{ssid}/{roiid}.masked.png`,
  `roi_heightmap_masked/{site}/{ssid}/{roiid}.heightmap_masked.csv`, and
  `roi_heightmap_arrays/{site}/{ssid}/{roiid}.heightmap.csv`

#### Scenario: Canonical chip key omits the object identifier
- **WHEN** the system writes the canonical chip for
  `TN449-3GC__104-106cm__N1of1_Z200__roi00001`
- **THEN** its key SHALL be
  `roi_chips/TN449-3GC/TN449-3GC__104-106cm__N1of1/TN449-3GC__104-106cm__N1of1_Z200__roi00001.chip.png`
- **AND** its `objid` SHALL be resolved from the catalogue

### Requirement: Canonical ROI products use a margin crop
Canonical ROI products SHALL cover the ROI's canonical crop: its box or mask
grown by a margin, then clipped to the fullframe. The default SHALL be margin
0.21 in mode `box_area_fraction` (`q = (0.1 * w + 0.1 * h) / 4` per side).
When the ROI has a non-draft mask state, the crop MAY instead use mode
`mask_area_fraction`: the bounding box of the mask grown by the margin. The
catalogue SHALL keep the tight box; pixel-reading tasks other than
segmentation SHALL read the unpadded box.

#### Scenario: The default margin grows width and height by 10% on average
- **WHEN** a box is grown by margin 0.21 in mode `box_area_fraction`
- **THEN** its per-side padding SHALL equal `(0.1 * w + 0.1 * h) / 4` before
  rounding

#### Scenario: Default padding of a box
- **WHEN** an ROI's box is `(100, 60, 200, 120)`, so `w` is 100 and `h` is 60
- **THEN** `q` SHALL be 4 and its canonical crop SHALL be `(96, 56, 204, 124)`

#### Scenario: Padding is clipped at the fullframe edge
- **WHEN** an ROI's box is `(2, 10, 102, 70)`
- **THEN** its canonical crop SHALL be `(0, 6, 106, 74)`

#### Scenario: A mask-based canonical crop
- **WHEN** an ROI has a validated mask state and its canonical products are
  published with mode `mask_area_fraction`
- **THEN** the canonical crop SHALL be the bounding box of that mask grown by
  the margin and clipped to the fullframe

#### Scenario: A draft mask is not used for the canonical crop
- **WHEN** an ROI's only mask state is a draft
- **THEN** its canonical crop SHALL use mode `box_area_fraction`

#### Scenario: Inference reads the tight box
- **WHEN** a morphotype target is materialized for an ROI with box
  `(100, 60, 200, 120)`
- **THEN** its staged chip SHALL be the `(100, 60, 200, 120)` crop, not the
  canonical crop

### Requirement: Margins are a value with an explicit mode
A margin SHALL be a value `margin` with a `margin_mode`: `pixels` (an integer
per side), `mask_area_fraction`, or `box_area_fraction`. In both fraction
modes `margin` SHALL be the fractional growth in area, applied on every side.
Margins SHALL apply to masks (postprocessing) and boxes (crops and padding).

#### Scenario: Mask area fraction grows the mask outward
- **WHEN** a mask of area `A` is given margin `f` in mode `mask_area_fraction`
- **THEN** it SHALL be dilated by `sqrt(A / pi) * (sqrt(1 + f) - 1)` pixels

#### Scenario: Box area fraction pads every side
- **WHEN** a box of width `w` and height `h` is given margin `f` in mode
  `box_area_fraction`
- **THEN** each side SHALL be padded by `((w + h) / 2) * (sqrt(1 + f) - 1) / 2`
  pixels

#### Scenario: The two fraction modes agree on a disc
- **WHEN** a disc-shaped mask and its bounding box are given the same margin
  `f` in the two fraction modes
- **THEN** the dilated mask's bounding box and the padded box SHALL agree to
  within one pixel per side (exactly, for an ideal disc)

#### Scenario: Pixel margins are integers
- **WHEN** a margin in mode `pixels` is not a whole number
- **THEN** validation SHALL reject it

### Requirement: Margins resolve to stored whole pixels
A fractional margin SHALL be rounded to whole pixels with halves rounded up,
and a padded box SHALL be clipped to the fullframe. Records SHALL store
`margin`, `margin_mode`, and the resolved pixels, and a box margin SHALL also
store the final box. Readers SHALL use the stored values, never recompute them.

#### Scenario: Resolved pixels are reused
- **WHEN** a canonical publication is re-rendered into staging
- **THEN** the renderer SHALL use the publication's stored crop, not a crop
  recomputed from `margin`

#### Scenario: Clipping makes padding uneven at the edge
- **WHEN** a padded box would extend past the fullframe's left edge
- **THEN** the stored final box SHALL be clipped at 0 and its other sides SHALL
  keep their full padding

### Requirement: Canonical ROI heightmaps are three-decimal CSV
The system SHALL write canonical ROI heightmap products as plain-text CSV in
the same form as the instrument height export: one line per pixel row, one
comma-separated value per pixel column, no header, every value formatted to
exactly three decimal places. Each CSV SHALL cover the ROI's canonical crop of
the fullframe heightmap.

#### Scenario: ROI heightmap preserves source precision
- **WHEN** a fullframe heightmap pixel inside an ROI holds the float32 nearest
  to `412.357`
- **THEN** the matching value in `{roiid}.heightmap.csv` SHALL be written as
  `412.357`

### Requirement: Masked ROI heightmaps zero the background
`{roiid}.heightmap.csv` SHALL carry the heightmap values unchanged, including
`-1.000` for pixels without data. `{roiid}.heightmap_masked.csv` SHALL carry
the same values inside the mask and `0.000` for every pixel outside it.

#### Scenario: Masked ROI heightmap zeroes the background
- **WHEN** a pixel lies inside the ROI bounding box but outside its mask
- **THEN** `{roiid}.heightmap_masked.csv` SHALL hold `0.000` for that pixel
- **AND** `{roiid}.heightmap.csv` SHALL hold that pixel's heightmap value

### Requirement: ROI staging storage is coordinate-addressed
The system SHALL encode an ROI crop as `roi_coords`, a concatenation of four
zero-padded four-digit hexadecimal coordinate values in `x1`, `y1`, `x2`,
`y2` order, top-left inclusive and bottom-right exclusive. Any crop of an ROI (box, canonical, or
requested) SHALL be staged beneath
`roi_staging/v{renderer_version}/{site}/{ffid}/roi{n:05}/{roi_coords}/`, and the
chip key SHALL append `chip.png`. Draft crops SHALL be staged beneath
`{ffid}/roiDRAFTS/{roi_coords}/` instead.

#### Scenario: Equivalent crop resolves to one staging key
- **WHEN** the same FFID and canonical bounding-box coordinates are supplied
- **THEN** the system SHALL derive the same `roi_coords` and staging chip key

#### Scenario: Staging key is derived from an ROI and its coordinates
- **WHEN** ROI `TN449-3GC__104-106cm__N1of1_Z200__roi00001` has bounding box
  `(9814, 960, 10197, 1288)`
- **THEN** its staging chip key SHALL be
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/chip.png`

#### Scenario: A draft is staged without a number
- **WHEN** draft `TN449-3GC__104-106cm__N1of1_Z200__draft_265603c027d50508`
  is staged
- **THEN** its chip key SHALL be
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roiDRAFTS/265603c027d50508/chip.png`

### Requirement: ROI staging is a rebuildable cache of catalogue recipes
The system SHALL treat `roi_staging/` as an ephemeral cache. Every staged
product SHALL be derivable from its key and catalogue data: the fullframe of
its `ffid`, its crop `roi_coords`, and for mask products the geometry of its
`mask_sha256`. The catalogue SHALL NOT store staging keys. Staging MAY be
deleted in whole or in part and SHALL be rebuilt on demand.

#### Scenario: Wiped staging is rebuilt at the same keys
- **WHEN** `roi_staging/` is deleted and a process later needs a staged chip
- **THEN** the system SHALL render it from the catalogue at the key derived
  from the current renderer version, `site`, `ffid`, ROI number, and
  `roi_coords`

#### Scenario: Requested crops are staged without catalogue records
- **WHEN** a user requests an ROI's chips with padding other than the
  canonical rule
- **THEN** each SHALL be staged beneath its own `roi_coords` directory of that
  ROI and no catalogue record SHALL be appended for it

#### Scenario: Catalogue records hold recipes, not staging keys
- **WHEN** an ROI or mask state is appended
- **THEN** it SHALL hold the box and `mask_sha256` needed to derive its staged
  products and SHALL NOT hold a `roi_staging/` key

### Requirement: Canonical products are outputs, never pipeline inputs
Canonical ROI products (`roi_chips/`, `roi_masks/`, `roi_masked/`,
`roi_heightmap_masked/`, `roi_heightmap_arrays/`) are for people, external
consumers, and dataset exports. A pipeline process that needs an ROI image
SHALL read it from `roi_staging/` (rendering it if absent) or from the
fullframe, and SHALL NOT read a canonical ROI key, because a canonical key is
replaced on republication and holds the padded crop rather than the
catalogue box.

#### Scenario: Inference reads staging, not the canonical chip
- **WHEN** a mask or morphotype process needs the chip of an ROI that has a
  canonical chip
- **THEN** it SHALL read the staged chip of the ROI's box
- **AND** it SHALL NOT read the `roi_chips/` key

#### Scenario: Dataset exports are frozen copies
- **WHEN** a dataset is exported
- **THEN** its files SHALL be laid out in the canonical folder structure
  beneath `dataset_exports/{dataset_name}/`, with a manifest of each file's
  name and SHA-256
- **AND** a file MAY differ from the current canonical product of its
  `roiid`, and later republication SHALL NOT change the export

### Requirement: Replacing a fullframe is an explicit operation
A re-image of a slide section at the same zoom MAY replace the image of an
existing `ffid`. The replacement SHALL be performed only by a dedicated
replace-fullframe flow, never by a silent overwrite. That flow SHALL purge
`roi_staging/*/{site}/{ffid}/` for every renderer version before new staged
products are rendered, and SHALL treat the fullframe's existing ROI boxes as
not describing the new image until detection or object matching has run on it.

#### Scenario: Replacing a fullframe purges its staging
- **WHEN** the image of `ffid` `F` is replaced through the replace-fullframe flow
- **THEN** no product staged from the earlier image SHALL remain beneath any
  `roi_staging/v{renderer_version}/{site}/F/` prefix
- **AND** an ingest that finds a different image already stored at `F`'s
  fullframe key SHALL fail rather than overwrite it

### Requirement: Staging keys carry the renderer version
The renderer version SHALL be a positive integer defined once in the
rendering code and written `v{renderer_version}` (e.g. `v1`). Any change
to how any staged product is rendered SHALL increment it, so different
rendering rules never share a key. A staged key SHALL hold only the product
its renderer version renders and SHALL NOT be overwritten with different
content. Earlier versions MAY be deleted as whole prefixes once no running
workflow reads them.

#### Scenario: Rendering rule change starts a new renderer version
- **WHEN** the `masked.png` rendering changes while the renderer version is 1
- **THEN** the renderer version SHALL become 2 and new staged products SHALL be
  written beneath `roi_staging/v2/`
- **AND** products beneath `roi_staging/v1/` SHALL NOT be reused by workflows
  running the new rules

#### Scenario: In-flight workflow keeps its renderer version
- **WHEN** a workflow using renderer version 1 is still reading staged
  products after renderer version 2 is deployed
- **THEN** `roi_staging/v1/` SHALL NOT be deleted until that workflow ends

#### Scenario: Concurrent renders of one key are safe
- **WHEN** two workers of the same renderer version render the same staged key
- **THEN** either write SHALL leave a valid product, with no locking required

### Requirement: Canonical publication is a catalogue record
When canonical ROI products are written, the system SHALL append a
`canonical_publication` record naming the `roiid`, the published `roi_mark`,
and, when mask products are published or the crop is mask-based, the
`roi_mask_mark` and `mask_sha256`, plus the canonical crop's `margin`,
`margin_mode`, resolved pixels and final crop box. The
record SHALL list the key and SHA-256 of every canonical file it wrote, and each canonical S3 object SHALL carry its SHA-256 as object
metadata.

#### Scenario: Publishing a later state appends a record
- **WHEN** a corrected ROI state replaces the canonical products of an `roiid`
- **THEN** the system SHALL append a new `canonical_publication` record and
  SHALL retain the earlier one

#### Scenario: Holder of an older copy detects a change
- **WHEN** someone holds a copy of a canonical chip and its SHA-256 differs
  from the one in the latest `canonical_publication` record for its `roiid`
- **THEN** they SHALL be able to tell that the canonical chip has changed
  without downloading it

### Requirement: Mask products are content-addressed
The system SHALL take `mask_hash` and `mask_sha256` from the mask's catalogue
geometry, as defined by `mask-geometry-contracts`, not from PNG bytes. Staged
mask products SHALL be stored in a `mask-{mask_hash}/` directory beneath the
ROI's staging crop directory as `mask.png` and its derivatives (`masked.png`,
`heightmap_masked.npy`, `heightmap.npy`), rendered from that geometry.

#### Scenario: Distinct masks receive distinct product locations
- **WHEN** two masks have different geometry for the same ROI crop
- **THEN** the system SHALL write their products beneath different
  `mask-{mask_hash}` directories

#### Scenario: One mask staged under two crops
- **WHEN** the same mask geometry is staged for two `roi_coords` crops of an ROI
- **THEN** both crop directories SHALL use the same `mask-{mask_hash}` name
  and SHALL hold products rendered for their own crop

#### Scenario: Mask key extends the staging chip directory
- **WHEN** a mask with `mask_hash` `a1b2c3d4` is staged for the ROI crop at
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/`
- **THEN** its key SHALL be
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/mask-a1b2c3d4/mask.png`

### Requirement: Staged ROI heightmaps are float32 NPY matching the CSV values
The system SHALL store staged ROI heightmaps (`heightmap.npy`,
`heightmap_masked.npy`) as 2-D float32 NPY arrays covering their staged crop
of the fullframe heightmap, holding the same values as their canonical
CSV counterparts: `-1` for pixels without height data and, in
`heightmap_masked.npy`, `0` for every pixel outside the mask.

#### Scenario: Staged array and canonical CSV agree
- **WHEN** a staged ROI heightmap is promoted to its canonical CSV
- **THEN** every CSV value SHALL equal the matching NPY value rounded to
  three decimals, with `-1` written as `-1.000` and `0` as `0.000`

### Requirement: Catalogue history is append-only and marked
The system SHALL retain every ROI and mask state as an append-only catalogue
record. `roi_mark` SHALL order ROI state changes for an `roiid` and
`roi_mask_mark` SHALL order accepted mask states for that ROI. Current state
SHALL be derived from the marks, with human states outranking inference
states, rather than by overwriting prior records.

#### Scenario: Class-only human correction reuses a chip
- **WHEN** a human changes an ROI class without changing its bounding box
- **THEN** the system SHALL append a new ROI record with a higher `roi_mark`
  and the same box, so it derives the same `roi_coords` and staging chip key
  and requires no new chip

### Requirement: Human states outrank inference states
The current ROI state of an `roiid` and its current mask state SHALL be the
human state with the highest mark when any human state exists, and otherwise
the inference state with the highest mark. An inference state appended after
a human state SHALL be retained but SHALL NOT become current; it becomes
current only through a later human state that validates it.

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
SHALL be kept. The `object_link` table SHALL enforce that each current link's `objid`
belongs to the ROI's slide section, that an ROI is linked to an `objid` at
most once, and that an object has at most one current `canonical` link.

#### Scenario: A second canonical link is rejected
- **WHEN** `obj00290` has a current `canonical` link and another one is
  written without superseding it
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
