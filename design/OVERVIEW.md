# Ichthyoflow design overview

Ichthyoflow turns microscope fullframes of ichthyolith slides into catalogued
ROIs (teeth, denticles, fragments), object masks, features and morphotype
codes. Every scientific result keeps its provenance, and human review always
takes precedence over inference.

![Pipeline overview](diagrams/flows_overview.png)

## Sections

| Document | Covers |
| --- | --- |
| [`FLOWS.md`](FLOWS.md) | the four processes (ingestion and ROIs, masks, feature extraction, morphotype classification), their diagrams and task contracts |
| [`feature_extractor_interface.py`](feature_extractor_interface.py) | the interface handed to the external feature-extractor library |
| [`SCHEMAS.md`](SCHEMAS.md) | class diagrams of the Pydantic contracts in `src/ichthyoflow/schemas/` |
| [`ROI-DB.md`](ROI-DB.md) | the catalogue: SQL registrations, the Improv provenance log, and one index table per kind |
| [`S3-STRUCTURE.md`](S3-STRUCTURE.md) | object-store layout: fullframes, canonical ROI products, `roi_staging/`, dataset exports |
| [`openspec/changes/define-pipeline-data-contracts/`](../openspec/changes/define-pipeline-data-contracts/) | the authoritative requirements and scenarios these documents summarise |

## Identifiers

```text
site ─ sample ─ ssid (slide section) ─ ffid = {ssid}[_fa{n}]_{zoom} ─ roiid = {ffid}__roi{n:05}
                                    └─ objid = {ssid}__obj{n:05}   (the physical fossil, across ffids)
```

ROI numbers follow sweep-line reading order on new fullframes, keep historic
AutoMorph object numbers, are matched across re-imagings by chip placement,
and are never reused within a slide section.

## Where data lives

![ROI data DB](diagrams/roi-db.png)

Source: [`diagrams/roi-db.d2`](diagrams/roi-db.d2) (render command in its
header). Tables in the SQL box are SQL/OLTP; every other table is an Improv
columnar table. The purple `provenance` table is the authoritative log; each
record-type block is that kind's index table and also carries the green
common columns.

- **SQL** is split. The `ichthyolith-db` service's database holds
  reference state: sites, samples, slide sections, fullframe registrations,
  and the rare `object_link` exceptions (ROI `n` otherwise depicts `obj{n}`,
  with no record). ichthyoflow's own database keeps only operational ledgers
  (operations, the Label Studio review ledger).
- **The Improv columnar store** holds append-only scientific history in
  Improv's `provenance` log, one envelope per record with `kind` = record
  type, plus one queryable index table per kind (`roi_state`, `mask_state`,
  `mask_features`, `morphotype_tooth`, `morphotype_denticle`,
  `canonical_publication`) and the content-addressed `mask_geometry` table
  (each RLE stored once). All of it sits behind the `ichthyolith-db`
  service.
  Fullframes and ROIs are Improv image records.
- **S3** holds binary assets only: fullframe products, canonical ROI products
  (a margin crop around each ROI), and `roi_staging/`.

## Key ideas

- **Recipes, not files.** The catalogue stores ROI boxes and mask geometry
  hashes. `roi_staging/v{renderer_version}/` is a rebuildable cache rendered
  from them, and the renderer version increments whenever rendering changes.
- **Append-only marks.** ROI and mask states are ordered by marks and never
  overwritten; human states outrank inference states.
- **Canonical publication is recorded.** Each write of canonical ROI products
  appends a `canonical_publication` record with the published states, crop
  and file checksums.
- **Asynchronous review.** Flows persist inference, optionally create Label
  Studio tasks, and end; separate import flows append the human revisions.
