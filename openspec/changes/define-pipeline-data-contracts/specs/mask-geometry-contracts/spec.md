# Spec Delta

## Purpose

Defines how object masks are stored losslessly in the catalogue as
fullframe-anchored COCO RLE geometry, how mask identity is derived from that
geometry, and how mask-derived image products and Label Studio brush masks
relate to it.

## ADDED Requirements

### Requirement: Mask geometry is anchored to fullframe coordinates
The system SHALL record each mask as a binary bitmap over its tight box in the
full-resolution fullframe pixel grid of one `ffid`. The box, called the
`mbox`, SHALL be stored in columns `x1`, `y1`, `x2`, `y2` with the ROI
convention: top-left inclusive, bottom-right exclusive. Mask geometry SHALL NOT reference an ROI crop or
`roi_coords`.

#### Scenario: Mask box is tight
- **WHEN** a mask is recorded
- **THEN** its first and last rows and columns SHALL each contain at least one
  set pixel

#### Scenario: Bounding-box edit leaves mask geometry unchanged
- **WHEN** a human changes an ROI bounding box but not its mask pixels
- **THEN** the mask geometry, `mask_sha256`, and `mask_hash` SHALL be unchanged

#### Scenario: Mask extends beyond its ROI crop
- **WHEN** set mask pixels fall outside the ROI bounding box
- **THEN** the mask geometry SHALL retain those pixels

### Requirement: Mask geometry is encoded as COCO compressed RLE
The system SHALL encode the mask bitmap within its tight box as COCO
compressed RLE: column-major runs beginning with a background run, serialized
as the pycocotools compressed `counts` string, with size
`[y2 - y1, x2 - x1]` of the `mbox`. An empty mask SHALL NOT be recorded as geometry.

#### Scenario: Geometry decodes losslessly
- **WHEN** a mask bitmap is encoded and then decoded with pycocotools
- **THEN** the decoded bitmap SHALL equal the original pixel for pixel

### Requirement: Mask inputs are normalized to compressed RLE
The system SHALL convert every incoming mask (bitmap, PNG, COCO polygons,
uncompressed COCO RLE with integer-list `counts`, compressed COCO RLE over
another frame, or Label Studio brush RLE) to compressed COCO RLE over its
tight fullframe box before hashing or storing it. COCO polygons SHALL be
rasterized with pycocotools, and a segmentation of several polygons or RLEs
SHALL be merged into one mask.

#### Scenario: COCO polygons are rasterized with pycocotools
- **WHEN** a COCO annotation supplies its mask as a list of two polygons
- **THEN** the stored geometry SHALL be the union of their pycocotools
  rasterizations
- **AND** its `mask_sha256` SHALL equal that of the same pixels supplied as a
  bitmap, so a different rasterizer (e.g. Pillow) cannot change identity

#### Scenario: Uncompressed COCO RLE is normalized
- **WHEN** a COCO annotation supplies `counts` as an integer list
- **THEN** the stored `rle` SHALL be the compressed string for the same
  bitmap and its `mask_sha256` SHALL equal that of the same mask supplied as
  a bitmap

#### Scenario: Full-image COCO RLE is re-boxed
- **WHEN** a COCO RLE covers a whole fullframe or chip rather than the tight box
- **THEN** the system SHALL decode it, compute the tight fullframe box, and
  store the compressed string for that box

### Requirement: Mask identity derives from canonical geometry
The system SHALL compute `mask_sha256` as the SHA-256 of the UTF-8 string
`coco_rle:v1|{ffid}|{x1}|{y1}|{x2}|{y2}|{rle}` over the `mbox`, with decimal integers
and `rle` the compressed COCO RLE string. `mask_hash` SHALL be the first eight
hexadecimal characters of `mask_sha256`.

#### Scenario: Identical masks from different sources share identity
- **WHEN** inference and a Label Studio import yield the same bitmap at the
  same fullframe position
- **THEN** both SHALL resolve to the same `mask_sha256`

#### Scenario: PNG encoding does not affect identity
- **WHEN** two `mask.png` files encode the same bitmap with different bytes
- **THEN** their masks SHALL have the same `mask_sha256`

### Requirement: Mask geometry is a content-addressed columnar table
Mask geometry SHALL live in an append-only `mask_geometry` content table in
the `ichthyolith-db` service, written only through its dedicated geometry
route, one row per `mask_sha256`: `mask_hash`, `site`, `ssid`, `ffid`, `mbox`,
`area_px`, `encoding`, and `rle` (zstd-compressed COCO RLE `counts` string).
Absent keys only are appended; readers collapse duplicate `mask_sha256` rows.
It is not a provenance kind: each RLE is stored once.

#### Scenario: The RLE is stored exactly once
- **WHEN** a mask is recorded with its state
- **THEN** its RLE SHALL be written only to `mask_geometry`, and the mask state
  envelope SHALL carry only the `mask_sha256`

#### Scenario: Integer-list RLE is refused by the table
- **WHEN** a writer submits `rle` as an integer list or binary blob
- **THEN** the `mask_geometry` write SHALL fail validation

#### Scenario: Existing geometry is not rewritten
- **WHEN** a mask whose `mask_sha256` already exists is recorded again
- **THEN** the system SHALL verify the stored canonical string is identical
  and SHALL NOT append a second geometry row

#### Scenario: Concurrent writers append the same geometry
- **WHEN** two writers both find a `mask_sha256` absent and both append it
- **THEN** readers SHALL see one geometry row for that `mask_sha256`

#### Scenario: Hash prefix collision is detected
- **WHEN** two different geometries share a `mask_hash`
- **THEN** the system SHALL distinguish them by `mask_sha256` and SHALL NOT
  reuse either one's staged products for the other

### Requirement: Mask states reference geometry without copying it
Each `mask_state` envelope SHALL cover one `(entity_id, objid)` pair (`objid`
null for drafts), referencing geometry by `mask_sha256` without embedding mask
encodings, and carrying `roi_mask_mark` (scoped per `(entity_id, objid)`),
`review_status`, source, provenance, and parent state when one exists.

#### Scenario: Human verifies an unchanged mask
- **WHEN** a reviewer accepts an inferred mask without edits
- **THEN** the system SHALL append a verified mask state referencing the
  inferred state's `mask_sha256`
- **AND** SHALL NOT append a `mask_geometry` row

#### Scenario: Human edits a mask
- **WHEN** a reviewer changes mask pixels
- **THEN** the system SHALL append the new geometry and a mask state whose
  parent is the reviewed state

#### Scenario: Draft mask state uses null objid
- **WHEN** segmentation runs on a draft ROI `{ffid}__draft_{roi_coords}`
- **THEN** its `mask_state` envelope SHALL use `entity_id` equal to the draft
  id and `objid` null, with `roi_mask_mark` scoped to `(draft_id, "")`

### Requirement: Inferred masks are postprocessed before they become geometry
An inferred mask SHALL be postprocessed in this order before it is encoded:
keep connected components of at least `mask_size_threshold` times the largest
component's area, optionally fill holes, then apply its margin. The resolved
postprocessing options SHALL be part of the inference configuration.

#### Scenario: Threshold 1 keeps only the largest component
- **WHEN** a mask has components of 900 and 40 px and `mask_size_threshold` is 1
- **THEN** only the 900 px component SHALL remain

#### Scenario: Margin 0 leaves the mask unchanged
- **WHEN** the margin is 0 in any mode
- **THEN** the postprocessed mask SHALL equal the component-filtered mask

### Requirement: Mask products derive from mask geometry
Mask geometry SHALL be the authority for mask-derived products (`mask.png`,
`masked.png`, ROI heightmap arrays, and their canonical copies). Products for
an ROI crop SHALL be rendered by shifting the geometry by `(mbox.x1 - crop.x1, mbox.y1 - crop.y1)`
and clipping it to the crop, and SHALL be regenerable from the catalogue.

#### Scenario: Regenerated mask PNG matches geometry
- **WHEN** `mask.png` is regenerated for an ROI crop
- **THEN** each of its pixels SHALL equal the decoded geometry at the same
  fullframe position

### Requirement: Label Studio brush masks convert exactly to COCO geometry
Label Studio brush RLE is row-major RGBA over the whole task image and is not
COCO RLE. Mask imports SHALL decode it, binarize the alpha channel with
`alpha > 0`, offset by the task image's fullframe origin (recorded on the
dispatched review task in `review_dispatch`), and re-encode as COCO geometry.
Mask review tasks SHALL use task images at 1:1 full-resolution fullframe pixel
scale (either a full-resolution crop or the fullframe itself, never a
downsampled rendition).

#### Scenario: Brush mask round-trips through Label Studio
- **WHEN** stored geometry is exported as a brush mask and imported unchanged
- **THEN** the imported geometry SHALL have the same `mask_sha256`

#### Scenario: Axis order is preserved
- **WHEN** a non-square, asymmetric brush mask is imported
- **THEN** its COCO geometry SHALL decode to the same pixels, not their
  transpose

#### Scenario: Reduced-resolution task image is rejected
- **WHEN** a mask import references a downsampled task image whose pixel scale
  does not match the full-resolution fullframe 1:1
- **THEN** the import SHALL fail rather than resample the mask
