# ROI Data DB

Design summary of the "DB · ROI Data" store drawn in the pipeline diagrams
(`design/diagrams/`).
Authoritative rules live in
`openspec/changes/define-pipeline-data-contracts/` (`pipeline-data-contracts`,
`pipeline-storage-contracts`, `pipeline-catalogue-contracts`,
`mask-geometry-contracts`, `morphotype-taxonomy-contracts`, and `design.md`);
storage keys are summarized in `design/S3-STRUCTURE.md`.

## Where the data lives

| Store | Holds | Authority for |
|---|---|---|
| SQL in the `ichthyolith-db` service (dev: SQLite; prod: Postgres), reached through `IchthyolithImprovClient` | sites, samples, slide sections, instruments, imaging configurations, registered model files, **fullframe (`ffid`) registrations**, **`object_link`** exceptions | reference state; exceptional ROI-object links |
| ichthyoflow's own SQL | ingest and other operations, Label Studio dispatch/import ledger | operational state only |
| Improv columnar store, behind the `ichthyolith-db` service (dev: DuckDB + Parquet on the service's disk, not on S3; prod: VAST Tables) | image records (fullframes, ROIs as child images), the append-only **`provenance`** log (one `kind` per record type), one **index table per kind**, and the `mask_geometry` content table (written through its own route; each RLE stored once) | ROI, mask, feature, and morphotype history |
| S3 | fullframes, canonical ROI products, and the `roi_staging/` cache | image data only (no catalogue tables), addressed by ids, `roi_coords`, and `mask_hash` |

SQL never overwrites scientific state; the columnar store never becomes the
authority for registrations. Columnar rows repeat `site`, `ssid`, and `ffid` so
scientific queries need no SQL join.

## Improv: provenance log plus one index table per kind

Scientific records follow Improv's batch-producer model
([WHOIGit/improv](https://github.com/WHOIGit/improv)):

- **`images`**: one Improv image record per fullframe, and one per ROI as a
  child image (`parent_image_id` = `ffid`, `roi_index` = ROI number). ROI
  boxes are not kept on the image record; they live in `roi_state`. A draft is
  an ROI without a set id: it has an image record under its draft id (no
  `roi_index`), its `roi_state` and `mask_state` envelopes use the draft id,
  and numbering registers the `roiid` image record and re-appends the
  validated state under it with the draft as parent.
- **`provenance`**: one append-only envelope per scientific record. It is the
  authoritative record of its revision.

  | Envelope field | ichthyoflow value |
  |---|---|
  | `image_id` | the `roiid` the record concerns, or `{ffid}__draft_{roi_coords}` for a draft |
  | `kind` | record type: `roi_state`, `mask_state`, `mask_features`, `morphotype_tooth`, `morphotype_denticle`, `canonical_publication` |
  | `source` | `producer_id` (model id, reviewer, or `system`) |
  | `timestamp` | `recorded_at`, the event time, fixed before the first write attempt |
  | `data` | the full typed Pydantic payload, its `config`, and checksums |
  | `data_hash`, `written_at` | stamped by Improv at write |

- **Index tables**: one Improv provenance plugin per kind, with an index
  table named after the kind. Each row is a deterministic projection of one
  envelope: the kind's queryable columns (below), the common columns, and
  the envelope's `data_hash`, which leads back to the payload.

The service appends the envelope and its index row together, stamping the
service-allocated mark; nothing is updated
in place. Readers deduplicate envelopes on (`image_id`, `kind`, `source`,
`data_hash`) and index rows on their full tuple, so a retry that resends
byte-identical data collapses to one record. That is why `revision_id`,
`recorded_at`, and every other payload field are fixed before a write is
first attempted. Marks are allocated by the service, keyed by the client's
`revision_id`, so a retry gets back the mark of its first attempt and
concurrent writers never share one. Prefect keeps its own execution logs; payloads link to them
by `prefect_flow_run_id` / `prefect_task_run_id`.
Current state is read from the index tables: the row with the highest
applicable mark (`roi_mark` per `entity_id`, `roi_mask_mark` per
`(entity_id, objid)`, `publication_mark` per `roiid`), taken among human rows
when any exist so later inference never overrides review (and excluding
`deleted` and `retired` ROI states from active listings), or, for records
without their own mark, the latest row for the revision they target (for
morphotypes, the latest human row when any exists).

Splitting index tables by kind keeps each one dense: the record families share
only the common columns below, and tooth and denticle heads are disjoint column sets.

## Recipes, not staging keys

The DB stores **recipes**; `roi_staging/` is a rebuildable **cache** of what
those recipes render. Every staged product is a fixed function of catalogue
data, and its key spells out the recipe:

| Staged product | Recipe |
|---|---|
| `chip.png`, `heightmap.npy` | `ffid` + ROI number + `roi_coords` (from the `roi_state` box) |
| `mask.png`, `masked.png`, `heightmap_masked.npy` | the above + `mask_sha256` |

No envelope or index row holds a `roi_staging/` key. Staging can be wiped and is
rebuilt on demand. A change to rendering rules bumps the renderer version
(`roi_staging/v{renderer_version}/`), so new renders never share keys with old ones
and the old renderer version is deleted later as one prefix. Targets for
segmentation, features, and morphotype name their inputs by recipe
(`RoiStateRef`, `mask_sha256`); a `materialize_staging` step in front of each
pixel-reading task except segmentation (which reads a window of the canonical
fullframe directly, cached once per `ffid` batch) checks staging, renders what
is missing in per-`ffid` batches, and hands the task S3 references. Results
record recipe inputs, so they stay valid after a staging wipe.

Canonical products (`roi_chips/`, `roi_masks/`, …) are durable published
copies, recorded in `canonical_publication`. Because marks are retained, an
earlier publication can be re-rendered into staging, which would allow a
rollback.

## Auxiliary `ffid` table (fullframe registration)

Every record-type row references an `ffid` registered in SQL before any scientific
product is written (`site → sample → ssid → ffid`). The registration binds the
`ffid` to its `ssid` and acquisition context (instrument and imaging
configuration). Until the service's registry is populated, the interim catalogues `ffids.csv` / `ffids-keila.csv` play this role:

| Column | Notes |
|---|---|
| `ffid`, `ssid`, `site` | identity; `ffid` = `{ssid}[_fa{n}]_{zoom}` |
| `sample`, `Nof` | slide-section parts of the `ssid` |
| `site_type`, `site_number`, `internal_id`, `core_hole`, `core_type`, `core_section_half`, `core_topbottom_depth` | sample parts, separately filterable |
| `slide_id`, `zoom` | acquisition metadata (not part of any id except `zoom`) |
| `ff_original_file` | legacy filename and tokens |
| `ff_path`, `heightmap_path` | S3 keys of `fullframe_fullres` / `fullframe_heightmaps` |
| `instrument`, `imaging_configuration`, `acquired_at`, `pixel_size_um`, `pixel_size_y_um` | SQL registration fields; `pixel_size_um` defaults from `imaging_configuration` (e.g., WHOI/Yale Keyence VHX-7100 `Z200` = `0.52` µm, Harvard Keyence `Z200` = `0.95` µm, Yale Hull Lab `X5` = `0.95` µm nominal) and may be overridden per fullframe (e.g., from Hull Lab XML sidecars); `pixel_size_y_um` is set only for non-square pixels (`NULL` = square) |

## Common columns (every index table)

| Group | Columns |
|---|---|
| Identity | `site`, `ssid`, `ffid`, `roiid`, `objid` (as applicable) |
| Revision | `revision_id`, `parent_revision_id`, `action` (`inferred`, `accepted`, `corrected`, `created`, `updated`, `deleted`, `retired`, `split`, `merged`) |
| Provenance | `producer_kind` (`inference`, `human`, `system`), `producer_id`, `recorded_at`, `model_name`, `model_sha256`, `inference_parameter_hash` (RFC 8785 canonical JSON, nullable), `tool_versions` (JSON string), `prefect_flow_run_id`, `prefect_task_run_id` |
| Envelope link | `data_hash` of the provenance envelope; the full payload and `config` (json + checksums) live in its `data` |

## ROI ↔ object: implied by the number, exceptions in SQL

ROI `n` depicts `{ssid}__obj{n:05}`, and re-imaged ROIs adopt the matched
object's number, so the usual one-to-one association needs no record. Split
and merge lineage lives in `roi_state` (`action` `split`/`merged` with
`parent_revision_id`). The rare exceptions are append-only rows in the
**`object_link`** table, in the `ichthyolith-db` service's SQL database:

| Columns | Notes |
|---|---|
| `link_id` | key |
| `roiid`, `objid` | `objid` must belong to the ROI's `ssid`; unique per `(roiid, objid, kind)` among current links |
| `kind` | `additional_object` (inseparable objects in one ROI), `reassigned` (published ROI found to depict another object; at most one current per `roiid`), `canonical` (non-default canonical ROI; at most one current per `objid`) |
| `decided_by`, `decided_at`, `review_ref` | who decided it and the review it came from |
| `supersedes_link_id` | earlier link this one replaces; superseded rows are kept |

An ROI's objects are its `reassigned` target (or `obj{n}`) plus any
`additional_object` links. An object's canonical ROI is its current
`canonical` link, otherwise its ROI with a `canonical_publication` on the most
recently registered FFID.

## Index tables (one per provenance kind)

### `roi_state`
Writers: **Process A** detection (inference) and ROI review import (human).
Schema: `RoiRevisionInput` → `RoiCatalogueRecord`.

| Columns | Notes |
|---|---|
| `roi_mark` | orders states of one `roiid` |
| `roi_class` | `tooth`, `denticle`, `fragment`, `other` |
| `x1`, `y1`, `x2`, `y2` | fullframe pixels, top-left inclusive, bottom-right exclusive; null when deleted. The recipe for the staged chip: a class-only edit keeps the box (same chip), a box edit derives a new one |
| `confidence` | detection confidence when included; null for human states |

### `mask_geometry`
Writer: **Process B1** (inference and mask review import), through the
service's geometry route, append-if-absent, deduplicated on `mask_sha256` at
read. Not a provenance kind (each RLE is stored once) and not an index
table: content-addressed, one row per distinct mask, no provenance (that
lives on `mask_state`). See `mask-geometry-contracts`.

| Columns | Notes |
|---|---|
| `mask_sha256` | key; SHA-256 of `coco_rle:v1\|{ffid}\|{x1}\|{y1}\|{x2}\|{y2}\|{rle}` (`x1`…`y2` of the `mbox`) |
| `mask_hash` | first 8 hex; used in `mask-{mask_hash}/` staging keys |
| `site`, `ssid`, `ffid` | denormalized identity |
| `x1`, `y1`, `x2`, `y2` | the `mbox`: tight mask box in fullframe pixels, same convention as `roi_state` |
| `area_px` | set-pixel count |
| `encoding` | `coco_rle:v1` |
| `rle` | compressed COCO RLE string, zstd-compressed string column |

### `mask_state`
Writers: **Process B1** mask inference and mask review import.
Schemas: `MaskInferenceResult` / `MaskCandidate`, `MaskRevisionInput` / `ObjectMask`.

| Columns | Notes |
|---|---|
| `roi_mask_mark` | orders mask states per `(entity_id, objid)` (`objid` null for drafts); one envelope and index row per `(entity_id, objid)` |
| `mask_sha256` | reference to `mask_geometry`; geometry is never copied |
| `roi_revision_id`, `roi_mark` | ROI state the mask was made for |
| review status, source | inferred / verified, model / human |
| `confidence` | inference only |

A reviewer accepting an unchanged mask appends a `mask_state` row pointing at
the existing `mask_sha256`; no geometry is duplicated.

### `mask_features`
Writer: **Process B3** feature extraction. Schema: `FeatureExtractionResult`.

| Columns | Notes |
|---|---|
| `mask_revision_id`, `mask_sha256` | mask state and geometry the features were derived from |
| `features` | open dictionary; kept in `payload` until the feature vocabulary settles, then projected into stable columns |
| `warnings`, `options` | extractor warnings and the resolved options it reported (hashed as `inference_parameter_hash`; extractor version is in `tool_versions`) |

### `morphotype_tooth` and `morphotype_denticle`
Writers: **Process B2** classification (inference) and morphotype review
import (human). Schemas: `MorphotypeInferenceResult`, `HumanMorphotypeAnnotation`.

| Columns | Notes |
|---|---|
| `roi_revision_id`, `roi_mark` | ROI state classified |
| `mask_sha256` | mask used, when the classifier read a masked image |
| `taxonomy_version` | version of the tooth or denticle taxonomy module |
| `{taxon}_{head}`, `{taxon}_{head}_conf` | one pair per head, e.g. `tooth_Z1`, `tooth_Z1_conf`; `_conf` null for human rows |
| `parent_morphotype_revision_id` | inference seed of a human revision |
| `full_inference` | full output JSON (inference only) |
| `embedding`, `embedding_model_ref`, `embedding_dtype` | pre-classification embedding (inference only) |

### `canonical_publication`
Writer: the canonical publishing step (`publish_canonical`). Schema:
`CanonicalPublication`.

| Columns | Notes |
|---|---|
| `publication_mark` | orders canonical publications of one `roiid` (`action` `created` / `updated`) |
| `roiid` | ROI whose canonical products were written |
| `roi_mark` | published ROI state |
| `roi_mask_mark`, `mask_sha256` | published mask state, when mask products were published or the crop is mask-based (both or neither) |
| `margin`, `margin_mode`, resolved pixels, final crop box | the margin crop the canonical files cover (default `box_hwavg_fraction` margin `0.1`; `mask_hwavg_fraction` only around a `verified` mask) |
| product checksums | key and SHA-256 of every canonical file written (also set as S3 object metadata) |

## Open items

- `object_link` has no Pydantic/SQL model yet; it is implemented in
  `ichthyolith-db`, and ichthyoflow reads it through the client (task 1.4).
- `mask_features` columns stay inside the provenance payload until the
  feature vocabulary is settled.
- Batched materialization (per `ffid`, and later over chunked
  `fullframe_zarr/`) is specified but its implementation is open.
