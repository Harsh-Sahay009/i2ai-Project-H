## Why

The hosted site is handed to judges and teaching staff with a shared password. It showed every run, upload and download under the checkout's data root, and in the team's checkout that includes runs on the client's export. The Itemize page also needed a client export, which visitors do not have, so they could not try the end-to-end batch path.

## What Changes

- `itemizer public-root DIR`: writes a project folder where everything the site reads is synthetic (settings, a synthetic dataset with its split and scan, a category list and worked examples pointing at synthetic notes, and the sample export). Runs already in it are kept; a folder holding a non-synthetic project is refused.
- `itemizer ui --root DIR`: serves the site from that folder, so Runs & KPIs, uploads and downloads hold synthetic runs only.
- A synthetic sample export, committed as `samples/sample_export.json` and written as a workbook with the same bytes every time.
- The Itemize page: **Use the sample export** (one click to the pre-check) and a download link for the sample.

## Capabilities

### New Capabilities
- `synthetic-public-site`: a synthetic-only project folder for the public site, and the sample export.

### Modified Capabilities
<!-- none: runs, the pre-check and their rules are unchanged; the public folder passes the same checks as any project -->

## Impact

- New module `itemizer.public_root`; `itemizer ui` gains `--root`; two routes on the site (`POST /uploads/sample`, `GET /sample_export.xlsx`).
- No change to `.gitignore`: no workbook is tracked. No paid calls.
