# Tasks

## 1. Shared data and storage contracts

- [x] 1.1 Create the `schemas/` package and shared catalogue models for `ssid`, `ffid`, `roiid`, `objid`, S3 references, provenance, ROI actions, and marked append-only records; verify validation accepts canonical IDs and rejects malformed IDs.
- [x] 1.2 Implement the canonical `roi_coords` encoder/decoder using fixed-width hexadecimal `x1`, `y1`, `x2`, `y2` coordinates; verify round trips at image bounds and produces the agreed 16-character value.
- [ ] 1.3 Implement fullframe, ROI-chip, hash-addressed mask, canonical-object, and special-object S3-key builders; verify generated keys match the agreed storage structure.
- [x] 1.3b Port `order_localizations` from `../roi_numbering.py` (and its tests from `../test_roi_numbering.py`) into the package and build ROI-number assignment on it (next free number per fullframe, AutoMorph series offset, no reuse after deletion or split); verify the spec's reading-order and continuation scenarios.
- [ ] 1.3c Implement cross-image object matching for a new FFID of an existing slide section: wrap `localize_approx` from `reverse-localization/src/reverse_localization/approx_localize.py` with pixel-size rescaling, fit a similarity transform with outlier rejection, map object boxes, match new ROIs at IoU >= 0.5, report uncertain and many-to-one cases as blockers of the FFID and list missed objects; verify matched ROIs adopt object numbers, unmatched ROIs continue from the slide section's next free number, and a shifted/rotated synthetic reimaging recovers every association.
- [ ] 1.3d Implement the draft stage: detection appends drafts (`{ffid}__draft_{roi_coords}`, staged under `roiDRAFTS/`); re-detection on an FFID with validated ROIs appends inference states to one-to-one IoU >= 0.5 matches and drafts every other box; a review import or force-validation numbers an FFID's validated drafts as one batch and re-appends their ROI and mask states under the new `roiid`s with the drafts as parents; verify deleted drafts leave no number gaps, a box matching two validated ROIs becomes a draft, a draft's mask carries over without a new geometry row, and morphotype inference skips drafts.
- [ ] 1.4 Implement object resolution: `objid` defaults to `obj{n}` of the ROI number, with exceptions read through `IchthyolithImprovClient` from the `ichthyolith-improv` service's `object_link` table (`additional_object`, `reassigned`, `canonical`, append-only with supersession; the table and its constraints are implemented in `ichthyolith-improv`); verify a default ROI writes no record, a multi-object ROI resolves both objects, a late `reassigned` link keeps the `roiid`, a second current canonical link is rejected, and the canonical default picks the most recently registered published FFID.
- [ ] 1.5 Define the development fixture set as a manifest under `tests/fixtures/` (replacing the single ffid 137 ODP-1260 fixture): a handful of fullframes chosen from the Vanadium catalogue and the LS 20 verified frames, some with verified ROIs, some also with AutoMorph ROIs, some with no ROIs determined yet, and at least one big frame, `ODP-1209/D016A__ODP-1209__C_11H_3W_130-132cm__N1of2_Z200`; `ichthyoflow-deploy` seeds it into the development stack; verify every manifest entry resolves to source imagery and covers each category.

## 2. Process schema modules

- [ ] 2.1 Add ingestion schemas for fullframe input, canonical products, detection candidates, ROI revisions, human ROI imports, and deletion actions; verify ROI states carry boxes (not staging keys), class-only edits derive the same coordinate key, and bbox edits derive a new one.
- [ ] 2.2 Add mask and feature schemas with recipe-based targets (ROI state + `mask_sha256`) for mask geometry references, mask revisions, full mask checksums, mask-product references, feature dictionaries, and parent lineage; verify an eight-character S3 hash is checked against the full hash before reuse.
- [x] 2.3 Generate versioned tooth and denticle taxonomy modules from the coding references, including leaf-only Type values; verify every source label validates and an invalid Type label fails validation.
- [ ] 2.4 Add morphotype schemas and columnar index schemas for per-head labels/confidences, full inference JSON, embedding arrays, and human parent lineage; verify human records have null confidences and preserve their seed revision.

## 3. Registry access and operational ledgers

- [ ] 3.1 Read and write sites, samples, slide sections, instruments, imaging configurations, datasets, and fullframe registrations through `IchthyolithImprovClient` (models and migrations live in `ichthyolith-improv`'s own SQL database); verify `site → sample → ssid → ffid` lineage is enforced by the service and visible to a worker.
- [x] 3.2 Implement registration and lookup operations for fullframes and ingest tasks (currently on a local SQL store; fullframe registration moves to the service in 3.5); verify a registered `ffid` is bound to exactly one `ssid` before scientific products are written.
- [x] 3.3 Implement SQL review-dispatch and review-import ledger records containing target revisions, Label Studio IDs, export references, and checksums; verify a repeated export checksum cannot create a duplicate import record.
- [ ] 3.4 Implement incomplete-task reconciliation across SQL, S3, and columnar writes; verify a failed ingest or review import can retry using durable identifiers without duplicating scientific history.
- [ ] 3.5 Move fullframe registration and lookup from ichthyoflow's local SQL store to `IchthyolithImprovClient`, keeping only operations and Label Studio ledgers in ichthyoflow's database; verify a worker resolves an `ffid` registered by the orchestrator.

## 4. Catalogue and Improv integration

- [x] 4.1 Implement append-only catalogue writers and readers (currently on Improv as a local library; moves behind the service in 4.4) for ROI state (including split/merge parent revisions) and mask state; verify current state resolves from the highest applicable mark, with human states outranking later inference states, without mutating prior rows.
- [ ] 4.1b Implement the optional skip flag that excludes FFIDs with human ROI, mask, or morphotype states from detection, mask, and morphotype inference; verify that without it inference on human-annotated FFIDs (including morphotype revisions) is appended but does not become current, and that with it those FFIDs are reported as skipped.
- [ ] 4.1c Skip ROI heightmap products with a logged error when the fullframe heightmap shape differs from the fullframe; verify chips and mask products are still produced.
- [ ] 4.2 Write scientific records, through the `ichthyolith-improv` service and `IchthyolithImprovClient` (not Improv's stores directly), as Improv provenance envelopes (`kind` = record type, `image_id` = `roiid`, full typed payload with config/checksums in `data`), register ROI image records under their `ffid`, and implement one Improv plugin index table per kind (`roi_state`, `mask_state`, `mask_features`, `morphotype_tooth`, `morphotype_denticle`, `canonical_publication`) with common columns, queryable fields, and `data_hash`; verify a round trip preserves the payload, registered `site`/`ssid`/`ffid` identifiers, and queryable fields, that an index row resolves to its envelope, and that a retried write with a fixed payload deduplicates to one envelope and one index row.
- [x] 4.3 Implement full-checksum collision detection for abbreviated mask-hash S3 paths; verify a conflicting eight-character prefix cannot silently overwrite a different mask.
- [ ] 4.4 Move catalogue reads and writes from Improv-as-library to `IchthyolithImprovClient`, and import the persisted-record schemas and shared identifier and box types from `ichthyolith-improv`; fix each state's `revision_id` before writing and take the mark the service allocates for it; verify two concurrent writers get distinct marks, a retry gets the same mark back, and a retried envelope deduplicates.
- [ ] 4.5 Implement `ModelRef` (file name + SHA-256, tree hash for directory exports as sati `model_hash` v2) and replace `model_id` in detection and segmentation contracts; verify a renamed-root directory export keeps its hash and a retrained file of the same name does not.
- [ ] 4.6 Implement `inference_parameter_hash` over RFC 8785 canonical JSON of a hash-format version and the fully resolved options (excluding tool versions, models, and input images), record tool versions in provenance, and implement the recipe identity (model refs + parameter hash + tool versions); verify key order, omitted-vs-explicit defaults, and `5` vs `5.0` give one hash, and that a tool upgrade changes the recipe identity but not the parameter hash.
- [ ] 4.7 Implement margins (`margin` + `margin_mode` in `pixels`, `mask_area_fraction`, `box_area_fraction`; area growth on every side; halves up; boxes clipped) storing resolved pixels and final boxes; verify the disc agreement, that `avg10` equals box margin 0.21 on the spec examples, and that non-integer pixel margins are rejected.

## 4a. Mask geometry

- [x] 4a.1 Implement COCO RLE mask geometry encode/decode over a tight fullframe box (the `mbox`, columns `x1`, `y1`, `x2`, `y2`); verify lossless round trips, tight-box detection, and rejection of empty masks.
- [ ] 4a.1b Normalize all mask inputs (bitmaps, PNGs, COCO polygons rasterized by pycocotools and merged, integer-list COCO RLE, full-image COCO RLE, Label Studio brush RLE) to compressed COCO RLE over the tight box; verify each input form of one mask yields the same `rle` string and `mask_sha256`.
- [x] 4a.2 Implement canonical `mask_sha256` / `mask_hash` derivation from `coco_rle:v1|{ffid}|{x1}|{y1}|{x2}|{y2}|{rle}`; verify identical bitmaps from PNG, inference, and Label Studio sources share one hash and a bbox edit leaves it unchanged.
- [ ] 4a.3 Write mask geometry through `IchthyolithImprovClient` to the service's append-only `mask_geometry` content table (zstd-compressed string `rle`, compressed COCO RLE only, insert-if-absent; the table and its route live in `ichthyolith-improv`), never as a provenance payload; verify an unchanged mask appends a state row but no geometry row, the RLE is stored once, and full-checksum mismatches are rejected.
- [ ] 4a.4 Render `mask.png`, `masked.png`, and ROI heightmap arrays from geometry for a given `roi_coords` crop; verify regenerated products match the decoded geometry pixel for pixel, including clipping of out-of-crop pixels.
- [ ] 4a.5 Implement Label Studio brush RLE ↔ COCO geometry conversion; verify non-square asymmetric masks round-trip to the same `mask_sha256`, axis order is preserved, and reduced-resolution task images are rejected.

## 4b. Staging cache and canonical publication

- [ ] 4b.1 Implement staging-key derivation from recipes (renderer version, `site`, `ffid`, ROI number, `roi_coords`, optional `mask_sha256`, product); verify keys match `design/S3-STRUCTURE.md` and that no catalogue record stores a staging key.
- [ ] 4b.2 Implement the batched materialization step that checks `roi_staging/`, renders missing products grouped by `ffid`, and returns S3 references; verify existing products are reused, each fullframe is read once per batch, a wiped staging area is rebuilt at the same keys, products of an earlier renderer version are never reused, and results record the renderer version they read.
- [ ] 4b.3 Implement `canonical_publication` records and canonical product writes over the `avg10` padded canonical crop (box margin 0.21, i.e. `q = (0.1w + 0.1h)/4` per side, halves up, clipped to the fullframe), recording its `roi_coords`, margin, margin mode, and resolved crop; record the key and SHA-256 of every canonical file and set it as S3 object metadata; verify the spec's padding and edge-clipping examples, that inference still reads the tight box, that republishing appends a record, checksums match the written bytes, and an earlier publication can be re-rendered into staging from its marks.

## 5. Prefect automated flows

- [ ] 5.1 Implement the ingestion flow and tasks for SQL fullframe registration, canonical fullframe products, detection, inference-revision persistence, ROI chip materialization, and downstream references; verify a retry returns durable references rather than image arrays.
- [ ] 5.2 Implement the mask/features flow and tasks for immutable mask-product persistence, mask-revision creation, and feature provenance writes, with segmentation reading a sam2plus window of the canonical fullframe per batch of one fullframe's ROI states (`multimask_output=False`; defaults `sam2.1_hiera_large`, patch 1024, `mask_size_threshold` 1, margin 0); verify unchanged artifacts can be referenced by later mask marks, the model loads once per batch, and masks land in fullframe coordinates.
- [ ] 5.3 Implement the morphotype flow and class routing for tooth and denticle models; verify each inference persists head winners, full output, and an embedding before optional review dispatch.
- [ ] 5.4 Record Prefect flow and task execution identifiers as provenance only; verify rerunning an identical scientific input does not alter S3 identity rules.

## 6. Label Studio review flows

- [ ] 6.1 Implement asynchronous ROI review-task creation and export import through the SQL review ledger; verify accepted, corrected, created, deleted, and multi-object outcomes append the appropriate ROI history.
- [ ] 6.1b Implement Label Studio box conversion through full-resolution width/height with nearest-pixel (halves up) rounding, keeping the dispatched box when every imported edge is within 2 px; verify odd-sized fullframes round-trip exactly, class-only edits keep `roi_coords`, and a 3 px edit is kept.
- [ ] 6.2 Implement asynchronous mask review-task creation and export import through the SQL review ledger; verify a human-corrected mask appends a parent-linked revision and a new mask mark.
- [ ] 6.3 Implement asynchronous morphotype review-task creation and export import through the SQL review ledger; verify the human result links to its inference seed and stores no confidence values.

## 6b. Maintenance flows

- [ ] 6b.1 Implement the `replace_fullframe` flow for a same-zoom re-image of an existing `ffid`; verify it purges `roi_staging/*/{site}/{ffid}/` for every renderer version, that old ROI boxes are not used on the new image until detection or object matching runs, and that ordinary ingestion refuses to overwrite a different image at an existing fullframe key.
- [ ] 6b.2 Implement a development-only `apply_naming_rules` flow that maps old to new IDs after a naming-rule change, moves S3 keys, rewrites catalogue IDs, and purges affected staging; verify a dry run lists every change and a second run is a no-op.

## 7. Integration validation and documentation

- [ ] 7.1 Add end-to-end tests covering inference, human bbox correction, class-only correction, deletion, reimaging with shared object identity, and the exceptional multi-object ROI case; verify S3 keys and catalogue histories match the contracts.
- [ ] 7.2 Add end-to-end tests for SQL registration, incomplete-write reconciliation, review dispatch, duplicate-export detection, and review import; verify SQL operational state does not overwrite columnar scientific history.
- [ ] 7.3 Update the detailed pipeline Mermaid diagrams in `design/diagrams/`, `design/S3-STRUCTURE.md`, `design/ROI-DB.md`, and README to match the implemented contracts; verify the documented paths and flow boundaries agree with generated schema examples.
- [ ] 7.4 Run the project test suite, schema validation tests, and `openspec validate define-pipeline-data-contracts --strict`; verify all checks pass.
