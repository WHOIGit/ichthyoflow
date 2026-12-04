# Spec Delta

## Purpose

Defines durable identity, numbering, draft lifecycle, and cross-image matching
contracts shared by the image-ingestion, masking, and morphotype pipeline
processes. S3 storage layout and catalogue persistence rules live in
`pipeline-storage-contracts` and `pipeline-catalogue-contracts`.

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
- **WHEN** an import submits ROIs numbered 3, 17, and 290 for one FFID
- **THEN** their `roiid`s SHALL end in `__roi00003`, `__roi00017`, and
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
The system SHALL number a batch of newly validated ROIs of one fullframe
consecutively from the slide section's next free number, in ROI reading order
(reference: `order_localizations`, ported to `core/numbering.py`). Reading
order sweeps the boxes by top edge `y1`. A box starting above the current row
band's bottom edge joins the band and extends it downward; otherwise it starts
a new band. Each band is ordered left to right by `x1`. Ties keep input order.
Zero-height boxes SHALL be rejected.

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
draft has no ROI number, `roiid`, or `objid`, and is identified as
`{ffid}__draft_{roi_coords}`. Superseding an earlier detection's drafts SHALL
append a `system` `roi_state` row with action `retired` on each superseded
draft id; human rejection SHALL append `deleted` and human validation SHALL
append `retired` on the draft id.

#### Scenario: Detection on a new fullframe produces drafts
- **WHEN** detection finds 5 boxes on an FFID with no numbered ROIs
- **THEN** it SHALL append 5 draft ROI states and assign no ROI numbers

#### Scenario: A later detection supersedes earlier drafts
- **WHEN** detection runs again on an FFID that still has unreviewed drafts
- **THEN** superseded drafts SHALL receive a `retired` `roi_state` row, leaving
  only the new run's unmatched boxes as active drafts in `current_roi_states`

#### Scenario: Human-rejected draft stays excluded on re-detection
- **WHEN** a human rejects a draft with `action = deleted` and a later
  detection proposes the exact same box
- **THEN** the human `deleted` state SHALL still outrank the new inference
  state, keeping that draft excluded from `current_roi_states`

### Requirement: Drafts are numbered when validated
Drafts SHALL be numbered only when validated, by a review import or by
force-validation (a person accepting an FFID's current drafts as they are), as
one batch per FFID. Validating a draft SHALL append a `human` `roi_state` row
with action `retired` on the draft id so it no longer appears alongside its
new `roiid`.

#### Scenario: Deleted detections leave no number gaps
- **WHEN** a reviewer deletes 2 of those 5 drafts and adds 1 box
- **THEN** the 4 validated ROIs SHALL be numbered 1 to 4 in reading order
- **AND** the 5 draft ids SHALL be `retired` or `deleted` and absent from
  `current_roi_states`

#### Scenario: Force-validation numbers drafts as they are
- **WHEN** a person force-validates an FFID with 3 current drafts
- **THEN** the 3 boxes SHALL be numbered as one batch, unchanged

### Requirement: Detection keeps numbered ROIs and drafts only new boxes
When detection runs on an FFID with numbered ROIs, a box matching exactly one
numbered ROI at IoU >= 0.5, with that ROI matching no other box, SHALL be
appended as an inference state of that `roiid`. Every other box, including
ambiguous matches, SHALL become a draft. Only drafts need validation.

#### Scenario: Re-detection drafts only the new box
- **WHEN** an FFID has numbered ROIs 1 to 8 and detection finds 9 boxes, 8 of
  which each match one of them
- **THEN** the 8 SHALL be appended as inference states of ROIs 1 to 8
- **AND** only the ninth SHALL become a draft

#### Scenario: A box matching two numbered ROIs becomes a draft
- **WHEN** a detected box overlaps numbered ROIs 3 and 4 at IoU >= 0.5
- **THEN** it SHALL become a draft and SHALL NOT be appended to either ROI

### Requirement: Validation carries draft states to the roiid
When a draft is numbered, the system SHALL register the `roiid`'s image record,
append its validated ROI state under the new `roiid` with the draft state as
parent, append a `retired` `roi_state` row on the draft id, and re-append the
draft's current mask state under `(roiid, objid)` with the same `mask_sha256`.

#### Scenario: A draft's mask survives numbering
- **WHEN** a draft with an inferred mask is validated as ROI 4
- **THEN** `(roi00004, obj00004)` SHALL have a mask state with that mask's
  `mask_sha256`
- **AND** no new `mask_geometry` row SHALL be appended
- **AND** the draft id SHALL be retired

### Requirement: ROI numbers are never reused
A slide section's next free ROI number SHALL be one more than the highest ROI
or object number ever assigned in it, including deleted ROIs and import tokens.
An assigned ROI number SHALL NOT change and SHALL NOT be reused, even after
the ROI is deleted or split; ROIs created later, including the products of a
split, SHALL be numbered as a new batch.

#### Scenario: Later ROIs continue after the highest assigned number
- **WHEN** a fullframe's ROIs were numbered 1 to 12, ROI 12 was deleted, and
  human review adds two ROIs
- **THEN** the new ROIs SHALL be numbered 13 and 14 in ROI reading order

#### Scenario: Numbers are unique across a slide section's FFIDs
- **WHEN** a slide section's `Z200` FFID has ROI numbers up to 1240 and its
  `Z100` FFID has an import token numbered 900
- **THEN** the next new ROI on either FFID SHALL be numbered 1241

### Requirement: ichthyoflow computes ROI numbers
`ichthyoflow` SHALL compute the next free number itself. One operator is
expected to number a slide section at a time; numbering is not guarded
against concurrent runs.

#### Scenario: A validation batch reads the current highest number
- **WHEN** a review import validates drafts on a slide section whose highest
  assigned number is 40
- **THEN** `ichthyoflow` SHALL number the batch from 41

### Requirement: Reimaged ROIs adopt matched object numbers
When an FFID is added to a slide section that already has objects, each of
its ROIs that corresponds to an existing object SHALL take that object's
number as its ROI number `n` and SHALL be associated with that `objid`
instead of starting a new object, without needing validation. Its other ROIs
SHALL be drafts, numbered as new ROIs that start new objects with the same
`n` once validated. Until an FFID's cross-image correspondences are decided,
its `roiid`s SHALL NOT be published.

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
The system SHALL place each existing object's staged ROI chip (from
`roi_staging/` or cropped from its fullframe, never from `roi_chips/`) on the
new fullframe, rescaled by pixel-size ratio, via normalized cross-correlation
(reference: `localize_approx`). It SHALL fit a similarity transform with
outlier rejection, map every object's box through it, and match new ROIs at
IoU >= 0.5.

#### Scenario: Chips are rescaled across zoom levels
- **WHEN** objects from a `Z200` FFID are matched against a new `Z100` FFID
- **THEN** their staged chips SHALL be scaled to the `Z100` pixel size before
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
