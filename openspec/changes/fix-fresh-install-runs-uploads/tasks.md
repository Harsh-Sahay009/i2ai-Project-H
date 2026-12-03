## 1. Runs without the dataset

- [x] 1.1 `load_project(dataset_needed=False)` for `run` and `inspect_export`; the dataset and split are optional on `Project`
- [x] 1.2 No split: nothing held back. No dataset: the data class alone decides the send
- [x] 1.3 `prompts/fewshot_standalone_v1.yaml` and `load_standalone_fewshots` for the pipeline's worked examples
- [x] 1.4 The stop for evaluation commands says only the evaluation needs the dataset

## 2. Check

- [x] 2.1 Tests on a folder holding only the files Git carries: check and run in both modes, on the command line and the page
- [x] 2.2 Full suite passes
- [x] 2.3 A fresh clone of the branch, with no dataset and no data folder, serves the page and runs a new workbook in both modes with a real key
