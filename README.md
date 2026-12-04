# Ichthyoflow pipeline

Pipeline contracts and Prefect workflows for cataloguing ichthyolith ROIs,
masks, features and morphotypes from microscope fullframes.

![Pipeline overview](design/diagrams/overview.drawio.png)

Start with the design overview: [`design/OVERVIEW.md`](design/OVERVIEW.md).
It links to:

- [`design/FLOWS.md`](design/FLOWS.md): process diagrams and the Prefect task contracts
- [`design/SCHEMAS.md`](design/SCHEMAS.md): class diagrams of the Pydantic schemas
- [`design/ROI-DB.md`](design/ROI-DB.md): catalogue tables ([diagram](design/diagrams/roi-db.png))
- [`design/S3-STRUCTURE.md`](design/S3-STRUCTURE.md): object-store layout

Authoritative requirements live in two openspec changes:
[`define-pipeline-data-contracts`](openspec/changes/define-pipeline-data-contracts/)
(data contracts) and
[`deploy-flows-and-workers`](openspec/changes/deploy-flows-and-workers/)
(Prefect deployments, work pools and the worker model cache).

## Current flows

| Flow | Module | What it does |
|---|---|---|
| `ingest-fullframe` | `ichthyoflow.flows.ingest_fullframe` | Registers one fullframe and writes its fullframe products (full-resolution PNG, Label Studio WebP, heightmap NPZ) to S3 |
| `import-catalogue-rois` | `ichthyoflow.flows.import_rois` | Imports an FFID's validated ROIs from the interim catalogue (`rois.csv`), keeping their numbers, then stages their chips |
| `render-fullframe-annotated` | `ichthyoflow.flows.import_rois` | Redraws `fullframe_annotated` from the catalogue |

These flows still use improv as an in-process library over a local store.
They move to the `ichthyolith-db` service as part of
`define-pipeline-data-contracts` (tasks 3.5 and 4.4). Detection, segmentation,
morphotype and review flows are not implemented yet.

## Setup

```bash
nix develop   # runs `uv sync --all-extras`: CUDA torch (cu128), sati, sam2plus, ichthyolith-db
```

Sibling checkouts of `sati`, `sam2plus` and `ichthyolith-db` must sit next to
this repo (`../sati`, …); uv installs them as editable path sources. Add or
change dependencies with `uv add` / `uv remove`. Don't use pip in this venv.

## Associated repos

- [ichthyolith-db](https://github.com/WHOIGit/ichthyolith-db): the catalogue
  service and its client and record schemas; ichthyoflow writes all catalogue
  records through it
- [sati](https://github.com/WHOIGit/sati): tiled object detection (`[sati]` extra,
  ROI detection flow)
- [sam2plus](https://github.com/WHOIGit/sam2plus): SAM2 segmentation core (`[sam2plus]`
  extra, ROI segmentation flow)
- [ichthyoflow-deploy](https://github.com/WHOIGit/ichthyoflow-deploy): pins released
  commits of all of the above and builds and deploys the images
- [improv](https://github.com/WHOIGit/improv): the image-provenance framework
  ichthyolith-db builds on
