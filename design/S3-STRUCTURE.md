# ichthyolith_imagery storage structure

Authoritative rules: `openspec/changes/define-pipeline-data-contracts/specs/`
(`pipeline-data-contracts` and `pipeline-storage-contracts`).
This file is the quick human-readable map. Live copy: `/srv/paleofishes/ichthyolith_imagery/`
(VM `dove`, NFS) = VAST `paleofishes/ichthyolith_imagery/`.


## Bucket `paleofishes` beside the imagery

| Prefix | Holds |
|---|---|
| `ichthyolith_imagery/` | everything below (fullframes, canonical ROI products, `roi_staging/`) |
| `models/` | model files (single files, eg `.pt`), registered in `ichthyolith-db`'s `model` table |
| `ichthyoflow_inbox/` | raw, not-yet-standardized fullframes (`.tif`/`.png` + optional heightmap `.csv`/`.npy`, original names), plus one `{stem}.ingest-config.yaml` per fullframe written by `prepare_inbox_ingest` for review; `ingest_inbox` ingests one config at a time |
| `ichthyoflow_inbox_done/` | raw files and their per-fullframe config moved here once ingested (same relative path) |

## Identifiers

`site  = {site_type}-{site_number}`
  - eg: `IODP-U1553`, `ODP-886`, `DSDP-386`
  - specials: `TN449-3GC`, `Methods-2026`

`sample = {core_hole}_{core_type}_{core_section}{core_half}_{core_interval}`
  - eg: `C_7H_5W_65-68cm` 
  - `core_section` is numerical or `CC` (core catcher)
  - `core_half` is `W` (working), `A` (archive) or empty, eg: `CC`, `CCW`, `CCA`
  - alternate form: `core_hole` omitted when unknown, eg. `3H_4W_45-48cm`

`internal_id` is a per-site serial (3 digit, zero padded), eg: `002`
  - optional series prefix letter, eg `L001`, `M001`; a site with several internal-id
    series gives each its own letter, eg ODP-1209 `C025` (slide CP07) vs `D025B` (slide DP55)
  - optional suffix letter `A`-`E` for siblings of one number: legacy `-n` becomes the nth
    letter (`015-1`..`015-5` -> `015A`..`015E`), an unsuffixed sibling becomes `A`,
    a lone suffix is dropped (`006F` -> `006`)

`ssid  = {internal_id}__{site}__{sample}__{Nof}`
  - slide-section id: the part of a slide filled by a sample (or part of a sample)
  - eg: `105__ODP-886__C_7H_5W_65-68cm__N2of3`     
  - `N-of-` is ordinal per sample, overflowing hole to hole
  - note: non-drilling sites may forego having an internal_id, eg: `TN449-3GC__104-106cm__N1of1`

`ffid  = {ssid}[_fa{n}]_{zoom}`
  - one image of a slide section; `zoom = Z###`, or legacy `X5` for Yale Hull-lab frames
  - eg: `105__ODP-886__C_7H_5W_65-68cm__N2of3_Z200`
  - `_fa{n}` marks a focus area: a one-off re-image of part of a slide section
    (eg one big tooth), numbered per ssid across all zooms (`fa1_X5`, then `fa2_Z500`)
  - eg: `069__DSDP-596__3H_3W_80-83cm__N1of2_fa1_X5`
  - the ssid prefix is untouched, so a focus area's objects keep the slide section's
    `objid`s (`...__N1of2__obj00003`)
  
`roiid = {ffid}__roi{n:05}`
  - region within an ffid image
  - the number is assigned only once a person validates the box (review, or force-validation),
    then never changes or is reused

`draft = {ffid}__draft_{roi_coords}`
  - an ROI box nobody has validated yet: no number, no roiid, no objid, never published
  - eg: `TN449-3GC__104-106cm__N1of1_Z200__draft_265603c027d50508`
  - re-detection on an FFID with validated ROIs drafts only boxes that match no validated ROI
 
`objid = {ssid}__obj{n:05}`
  - physical fossil identifier
  - the numerical values of `obj{n:05}` and `roi{n:05}` match for a given item

`slide_id`s (e.g. `NP073`) were formerly part of some filename and filepath conventions, 
but now is recorded as database metadata only, and not part of any id. 
Legacy filename tokens (_picked, _na, ...) are similarly relegated to database metadata,
stored under the `ff_original_file` column.

`roi_coords` is a representation of a roi's (`x1`,`y1`,`x2`,`y2`) bbox coordinates as 4-digit hexes,
  - eg: (`9814`, `960`, `10197`, `1288`) -> (`0x2656`, `0x03c0`, `0x27d5`, `0x0508`) -> `"265603c027d50508"`
  - x1/y1 inclusive, x2/y2 exclusive
  - used in `roi_staging` to identify different bbox "cuts" of a roi object
  - a cut may be the roi's tight box (what inference reads), its padded canonical crop,
    or any other requested crop; only the tight box is stored in the catalogue

canonical ROI products cover the canonical margin crop. Default: margin `0.1`
  in `box_hwavg_fraction`, i.e. the tight box grown by `q = 0.1 * (w + h) / 4` px per side
  (rounded, halves up), clipped to the fullframe, so width and height grow by the average
  of 10% of each. When the roi has a `verified` mask, the crop may instead be the mask's
  tight box `mbox` grown in `mask_hwavg_fraction` mode (`q = f * (w_m + h_m) / 4` per side)
  - eg: (`100`,`60`,`200`,`120`) -> q = 4 -> (`96`,`56`,`204`,`124`)

`mask_hash` is the first 8 hex of `mask_sha256`, the SHA-256 of the mask's catalogue geometry
  (COCO RLE over its tight box in fullframe coords, see `mask-geometry-contracts`), not of PNG bytes
  - the full digest is kept in catalogue
  - used in `roi_staging` to identify different mask variations of a roi object


## Canonical vs staging: who reads what

| | canonical (`roi_chips/`, `roi_masks/`, ...) | staging (`roi_staging/`) |
|---|---|---|
| audience | people, external consumers, dataset exports | pipeline processes |
| addressed by | `roiid` (stable, human-findable) | recipe: renderer version + ffid + roi number + `roi_coords` [+ `mask_hash`] |
| crop | margin crop (default `box_hwavg_fraction` 0.1; or `mask_hwavg_fraction` around a verified mask) | any; inference reads the tight box (segmentation reads the fullframe) |
| content at a key | replaced on republish (`canonical_publication` record + SHA-256 tracks it) | never changes; wiped and rebuilt identically |
| catalogue | `canonical_publication` lists keys + checksums | no keys stored, recipes only |

Rule: canonical products are pipeline *outputs*, never pipeline *inputs*. A process that
reads a ROI image renders/reads it from staging, because a canonical key can change content
under it and holds the padded crop, not the box the catalogue describes.


## Layout

Every key contains the `ffid` it derives from. 

Fullframe products are flat under `{site}/`; 

ROI products are flat under `{site}/{ssid}/`;
`roi <-> objid` association is a catalogue record.

```
# Fullframe products
fullframe_fullres/{site}/{ffid}.png                       authoritative fullframe
fullframe_heightmaps/{site}/{ffid}.heightmap.npz          float32 array "heightmap", -1 = no data
fullframe_labelstudio/{site}/{ffid}.labelstudio.webp      1/2 size, Lanczos, WebP q90
fullframe_annotated/{site}/{ffid}.annotated.jpg           1/4 size, Lanczos, JPEG q90 4:4:4,
                                                          per current ROI, in class colour: canonical cut solid +
                                                          "001-T" label, tight box dotted, mask outline dotted
                                                          Regenerated (replaced) whenever ROI or mask states change
fullframe_zarr/                                           RESERVED for future development 
                                                          (chunked image+heightmap multiscale arrays)

# Canonical ROI products
roi_chips/{site}/{ssid}/{roiid}.chip.png                  canonical ROI products
roi_masks/{site}/{ssid}/{roiid}.mask.png
roi_masked/{site}/{ssid}/{roiid}.masked.png
roi_heightmap_masked/{site}/{ssid}/{roiid}.heightmap_masked.csv  3-decimal CSV, masked area = 0.000
roi_heightmap_arrays/{site}/{ssid}/{roiid}.heightmap.csv         3-decimal CSV, canonical (padded) crop, -1.000 = no data

# ephemeral ROI-product staging area: a cache rendered from catalogue recipes
# (ffid + roi_coords [+ mask_sha256]); never referenced by the DB, may be wiped
# and rebuilt on demand. v{renderer_version} is the renderer version (v1, v2, ... v10, unpadded):
# any rendering-rule change bumps it, keys are never overwritten with different
# content, and an old renderer version is deleted as one prefix once unused
roi_staging/v{renderer_version}/{site}/{ffid}/roi{n:05}/{roi_coords}/
    chip.png
    heightmap.npy
    mask-{mask_hash}/
        mask.png
        masked.png
        heightmap_masked.npy
roi_staging/v{renderer_version}/{site}/{ffid}/roiDRAFTS/{roi_coords}/     drafts (no number yet), same contents

# Frozen Assets
dataset_exports/{dataset_name}/         frozen copies in the canonical folder structure + manifest
                                        (file name, SHA-256); files need not match current canonical;
                                        not group-writable once finalized
```

Example (one ROI):
  - `fullframe_fullres/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200.png`
  - `roi_chips/TN449-3GC/TN449-3GC__104-106cm__N1of1/TN449-3GC__104-106cm__N1of1_Z200__roi00001.chip.png`
  - `roi_masked/TN449-3GC/TN449-3GC__104-106cm__N1of1/TN449-3GC__104-106cm__N1of1_Z200__roi00001.masked.png`
  - `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/chip.png`
  - `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roi00001/265603c027d50508/mask-a1b2c3d4/masked.png`
  - `roi_staging/v1/TN449-3GC/TN449-3GC__104-106cm__N1of1_Z200/roiDRAFTS/265603c027d50508/chip.png` (as a draft)


## Catalogues
Before moving to the append-only provenance database (`ichthyolith-db`),
imagery entries were catalogued with fullframe and ROI CSVs.

`ffids.csv`, `ffids-keila.csv`
 - site 
 - sample 
 - Nof 
 - ssid
 - ffid 
 - ff_original_file 
 - ff_path 
 - heightmap_path
 - site_type 
 - site_number 
 - internal_id 
 - core_hole 
 - core_type
 - core_section_half
 - core_topbottom_depth
 - slide_id
 - zoom

`rois.csv`, `rois-keila.csv`
  - ...
  - objid
  - roiid 
  - roi_path
  - x1, y1, x2, y2 
  - class_label


## NOTES

NOTE 1: heightmaps
    Keyence height exports are float32 values in thousandths, measured on a ~half-resolution grid
    and 2x linearly upsampled. The valid block is 4k+1 rows/cols at the top-left; the bottom 1-4
    rows and right 1-4 cols are -1 (margin = ((size - 2) mod 4) + 1). Heightmap and image are
    normally the same pixel size, but undesired anomalies do occur.
    Details: SCRATCH/heightmap-analysis/README.md
    Canonical ROI heightmaps (`{roiid}.heightmap.csv`, `{roiid}.heightmap_masked.csv`) are written
    in the instrument's CSV form: no header, one line per row, values to 3 decimals; the masked
    variant sets every pixel outside the mask to 0.000.
    Staged ROI heightmaps (`heightmap.npy`, `heightmap_masked.npy`) are float32 arrays with the
    same values as the CSVs: -1 = no data, 0 = outside the mask.

NOTE 2: image versions
    Multiple images of one slide section coexist under the same {site}/, distinguished by ffid
    (e.g. Z150 and Z200). Same slide imaged on different instruments (e.g. DSDP-596 Yale Hull
    lab vs Harvard Keyence) shares the ssid; how their ffids differ beyond zoom is still open
    (see SCRATCH/ichthyolith_imagery_migration_v2/needs_review_v6.md).
    Later/one-day: good exercise for obj matching and for finding missing teeth after
    cross-country travel.

NOTE 3: physical slides
    A physical slide may hold multiple samples and images. 
    We don't track slides here (though slide_id is sometimes stored in the catalogue as a column entry). 
    For a given sample we do track "slide sections", e.g. N1of2, N2of2 when the sample uses two holes of a slide. 
    Another sample on the same slide may be N1of1 without conflict because its sample differs.

NOTE 4: not yet defined
    - One-off high-resolution object scans (formerly special/{objid}/highres.png) are now
      focus-area fullframes (`{ssid}_fa{n}_{zoom}`) under the ordinary prefixes; their ROIs adopt
      object numbers through cross-image object matching.
    - Canonical-object and special-object keys (objid-addressed products) have no key yet.
    - Re-imagings of a slide-section at a same zoom-level get no distinct ffid. The new image
      replaces the ffid through an explicit replace-fullframe flow (never a silent overwrite),
      which purges `roi_staging/*/{site}/{ffid}/` (every renderer version, since staging keys
      are recipes over the fullframe) and reprocesses downstream imagery; its old ROI boxes no
      longer describe the image. Anything published was already frozen in `dataset_exports/`.
