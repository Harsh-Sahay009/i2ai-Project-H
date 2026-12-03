# Any workbook runs, under any name

## Why

The team states the dataset is open and publicly available (ADR 0013), and a client cleans its own exports before
handing them over. Two rules still stopped workbooks that should run:

- An export other than the dataset file was refused for an external model when the anonymization scan flagged any note,
  even though the decision recorded on the scan is `accept`. On the public site, whose dataset is synthetic, this stopped
  the AutoPay export itself (44 notes flagged).
- The dataset file was looked for under its configured name only. A copy renamed on disk, or a fresh clone (Git carries
  neither the workbook nor `data/`), stopped every upload with "dataset file not found: <configured name>", whatever was
  uploaded, so the page seemed to want one file name.

## What changes

- The decision recorded on the dataset's scan applies to every export: `accept` sends flagged notes, `exclude_flagged`
  keeps them on this machine and sends their rows to Review. `client_confidential` still sends nothing out. This
  supersedes "Other exports stay on this machine when flagged" in `add-d3-thin-path`.
- The dataset file is found by its content when its configured name is missing: any workbook in the project folder, or
  one uploaded on the page (uploads are stored by content). When it cannot be found, the message says how to bring it
  back, and on a fresh clone points to `itemizer public-root`.

## Impact

`src/itemizer/bootstrap/data.py` (`find_dataset`), `src/itemizer/pipeline.py` (`load_project`, `_left_out_of_send`),
`src/itemizer/cli.py` (the bootstrap commands' context), tests in `tests/test_pipeline.py` and `tests/test_ui.py`.
