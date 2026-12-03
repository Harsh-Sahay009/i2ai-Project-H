## 1. Scan decision for every export

- [x] 1.1 Apply the recorded scan decision to exports other than the dataset file in `_left_out_of_send`
- [x] 1.2 Tests: a flagged export is sent under `accept`; kept back and sent to Review under `exclude_flagged`; the page offers the run

## 2. Dataset file by content

- [x] 2.1 `find_dataset`: configured name, else a workbook in the folder or an upload whose content matches the split
- [x] 2.2 Use it in `load_project` and the bootstrap commands' context
- [x] 2.3 Tests: renamed on disk; uploaded under another name after the folder lost its copy; plain stops when missing and on a fresh clone

## 3. Check

- [x] 3.1 New tests fail on the old code and pass on the new
- [x] 3.2 Full suite passes; the page served from the project folder takes the dataset under another name
