# Spec Delta

## Purpose

Defines S3 imagery layout, inbox delivery, heightmap and rendition formats,
frozen dataset exports, crop margins, the rebuildable `roi_staging/` cache,
and canonical ROI publication.

## ADDED Requirements

### Requirement: Imagery storage is partitioned by product type
The system SHALL store imagery beneath top-level product-type prefixes
followed by `{site}/`: `fullframe_fullres/`, `fullframe_labelstudio/`,
`fullframe_annotated/`, `fullframe_heightmaps/`, `roi_chips/`, `roi_masks/`,
`roi_masked/`, `roi_heightmap_masked/`, `roi_heightmap_arrays/`, and
`roi_staging/` (whose `{site}/` follows a renderer-version segment). Every
product key SHALL contain the `ffid` it derives from. The `fullframe_zarr/`
prefix is reserved and not defined by this change.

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
`s3://paleofishes/ichthyoflow_inbox/`, outside the imagery prefix, as a `.tif`
or `.png` image and, when acquired, its instrument height export (`.csv` or
`.npy`), under their original file names. Inbox objects SHALL be inputs only,
never canonical products.

#### Scenario: A raw delivery
- **WHEN** an imaging session produces `scan_0042.tif` and its height export
- **THEN** both files SHALL be placed in `ichthyoflow_inbox/` under those names

### Requirement: Ingested raw files move to the done prefix
Once a fullframe is ingested, its raw files and its per-fullframe ingest config
SHALL be moved to `s3://paleofishes/ichthyoflow_inbox_done/` under the same
relative path, and its registration SHALL record their done keys and SHA-256s.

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

### Requirement: Existing fullframe keys are never overwritten by ordinary ingestion
Ordinary ingestion SHALL refuse to overwrite an existing fullframe key with a
different image. Same-zoom fullframe replacement and `ffid` versioning are
deferred to a later change.

#### Scenario: Ingesting a different image at an existing ffid fails
- **WHEN** ingestion finds a different image already stored at `F`'s
  `fullframe_fullres/` key
- **THEN** ingestion SHALL fail rather than overwrite it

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
its files SHALL NOT be modified or deleted; on the POSIX/NFS view of the
bucket, group write permission SHALL be removed.

#### Scenario: Finalized export is protected from change
- **WHEN** a dataset export is finalized
- **THEN** later changes to the source products SHALL NOT alter the export
- **AND** on the NFS/filesystem view its directory and files SHALL have group
  write permission removed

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
Canonical ROI products SHALL cover the ROI's canonical crop: its box or
verified mask grown by a margin, then clipped to the fullframe. The default
SHALL be margin `0.1` in mode `box_hwavg_fraction` (`q = 0.1 * (w + h) / 4`
per side). When the ROI has a `verified` mask state, the crop MAY instead use
mode `mask_hwavg_fraction` around the mask's tight box `mbox`. The catalogue
SHALL keep the tight box; non-segmentation inference reads the unpadded box.

#### Scenario: The default margin grows average side by 10%
- **WHEN** a box is grown by margin `0.1` in mode `box_hwavg_fraction`
- **THEN** its per-side padding SHALL equal `0.1 * (w + h) / 4` before rounding

#### Scenario: Default padding of a box
- **WHEN** an ROI's box is `(100, 60, 200, 120)`, so `w` is 100 and `h` is 60
- **THEN** `q` SHALL be 4 and its canonical crop SHALL be `(96, 56, 204, 124)`

#### Scenario: Padding is clipped at the fullframe edge
- **WHEN** an ROI's box is `(2, 10, 102, 70)`
- **THEN** its canonical crop SHALL be `(0, 6, 106, 74)`

#### Scenario: A mask-based canonical crop
- **WHEN** an ROI has a `verified` mask state and its canonical products are
  published with mode `mask_hwavg_fraction`
- **THEN** the canonical crop SHALL be the mask's `mbox` padded per side by
  `round(f * (w_m + h_m) / 4)` and clipped to the fullframe

#### Scenario: An unverified mask is not used for the canonical crop
- **WHEN** an ROI's only mask state is `inferred` (not `verified`)
- **THEN** its canonical crop SHALL NOT use `mask_hwavg_fraction` and SHALL use
  `box_hwavg_fraction` instead

#### Scenario: Inference reads the tight box
- **WHEN** a morphotype target is materialized for an ROI with box
  `(100, 60, 200, 120)`
- **THEN** its staged chip SHALL be the `(100, 60, 200, 120)` crop, not the
  canonical crop

### Requirement: Margins are a value with an explicit mode
A margin SHALL be a value `margin` with a `margin_mode`: `pixels` (a whole
number per side), `box_hwavg_fraction`, or `mask_hwavg_fraction`. In both
fraction modes, per-side pixel offset SHALL be `q = f * (w + h) / 4` (so total
width and height growth is `f * (w + h) / 2`, giving new average side
`(1 + f) * (w + h) / 2`), using the ROI box for `box_hwavg_fraction` and the
mask's tight `mbox` for `mask_hwavg_fraction`.

#### Scenario: Mask fraction dilates outward by the mbox hw-average offset
- **WHEN** a mask with tight box `mbox` of width `w_m` and height `h_m` is
  given margin `f` in mode `mask_hwavg_fraction`
- **THEN** its outward dilation radius (or crop padding per side) SHALL be
  `f * (w_m + h_m) / 4` pixels before rounding

#### Scenario: Box fraction pads every side
- **WHEN** a box of width `w` and height `h` is given margin `f` in mode
  `box_hwavg_fraction`
- **THEN** each side SHALL be padded by `f * (w + h) / 4` pixels before
  rounding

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
The system SHALL encode an ROI crop as `roi_coords`, four zero-padded
four-digit lowercase hex coordinates (`x1`, `y1`, `x2`, `y2`; top-left
inclusive, bottom-right exclusive). Staged crops SHALL live beneath
`roi_staging/v{renderer_version}/{site}/{ffid}/roi{n:05}/{roi_coords}/`
(or `{ffid}/roiDRAFTS/{roi_coords}/` for drafts), holding `chip.png` and
unmasked `heightmap.npy`.

#### Scenario: Equivalent crop resolves to one staging key
- **WHEN** the same FFID and canonical bounding-box coordinates are supplied
- **THEN** the system SHALL derive the same `roi_coords` and staging chip key

#### Scenario: Staging key is derived from an ROI and its coordinates
- **WHEN** ROI `TN449-3GC__104-106cm__N1of1_Z200__roi00001` has bounding box
  `(9814, 960, 10197, 1288)`
- **THEN** its staging chip key SHALL be
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/chip.png`
- **AND** its unmasked staged heightmap key SHALL be
  `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/heightmap.npy`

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
fullframe (as segmentation does), and SHALL NOT read a canonical ROI key,
because a canonical key is replaced on republication and holds the padded crop
rather than the catalogue box.

#### Scenario: Inference reads staging, not the canonical chip
- **WHEN** a feature or morphotype process needs the chip of an ROI that has a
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
`canonical_publication` record carrying a service-allocated `publication_mark`,
`action` (`created` or `updated`), `roiid`, `roi_mark`, optional
(`roi_mask_mark`, `mask_sha256`), crop `margin`, `margin_mode`, resolved
pixels, final crop box, and the key and SHA-256 of every file written (also
stored as S3 object metadata).

#### Scenario: Publishing a later state or new margin appends a marked record
- **WHEN** a verified ROI state or updated margin parameters replace the
  canonical products of an `roiid`
- **THEN** the system SHALL append a new `canonical_publication` record with a
  higher `publication_mark` and action `updated`, retaining the earlier one

#### Scenario: Holder of an older copy detects a change
- **WHEN** someone holds a copy of a canonical chip and its SHA-256 differs
  from the one in the latest `canonical_publication` record for its `roiid`
- **THEN** they SHALL be able to tell that the canonical chip has changed
  without downloading it

### Requirement: Mask products are content-addressed
The system SHALL take `mask_hash` and `mask_sha256` from the mask's catalogue
geometry, as defined by `mask-geometry-contracts`, not from PNG bytes. Staged
mask products SHALL be stored in a `mask-{mask_hash}/` directory beneath the
ROI's staging crop directory as `mask.png` and its mask-dependent derivatives
(`masked.png`, `heightmap_masked.npy`), rendered from that geometry. Unmasked
`heightmap.npy` SHALL stay beside `chip.png` under `{roi_coords}/`.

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
The system SHALL store staged ROI heightmaps (`heightmap.npy` beside
`chip.png`, and `heightmap_masked.npy` inside `mask-{mask_hash}/`) as 2-D
float32 NPY arrays covering their staged crop of the fullframe heightmap,
holding the same values as their canonical CSV counterparts: `-1` for pixels
without height data and, in `heightmap_masked.npy`, `0` for every pixel
outside the mask.

#### Scenario: Staged array and canonical CSV agree
- **WHEN** a staged ROI heightmap is promoted to its canonical CSV
- **THEN** every CSV value SHALL equal the matching NPY value rounded to
  three decimals, with `-1` written as `-1.000` and `0` as `0.000`
