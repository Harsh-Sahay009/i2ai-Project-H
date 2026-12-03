# A fresh install itemizes any workbook

## Why

Every run, the Agent's included, loaded the team's labelled dataset (the AutoPay export) and its `data/bootstrap` files
first. A fresh clone carries neither, so the page stopped every upload with "dataset file not found", whatever file was
uploaded. That was a design leftover: the run code was built as the team's accuracy evaluation, and the upload page was
added on top of it. Itemizing a workbook needs none of that. A client tests the tool on its own exports, not on ours.

The dataset serves three things only: the split's held-back TEST notes (which must not reach a model before their
labels are frozen), the scan decision recorded on it, and the pipeline's worked examples, whose text is read from it.

## What changes

- `run` and `inspect_export` load the project without the dataset when the folder has none. Then no note is held back
  (there is no split), the data class alone decides whether text may go to an external model (`client_confidential`
  still sends nothing), and the pipeline uses `prompts/fewshot_standalone_v1.yaml`: two synthetic worked examples that
  carry their own text. The Agent's prompt has no worked examples, so it needs nothing.
- Commands that measure accuracy (`itemizer run` with no file, `evaluate`, the status page, the bootstrap commands) still
  need the dataset, and their stop says that only the evaluation needs it.
- A folder that has the dataset behaves as before. This supersedes the "Fresh clone" scenario of `fix-any-workbook-runs`.

## Impact

`src/itemizer/pipeline.py` (`Project`, `load_project`, `_fewshots`, `_select`, `_left_out_of_send`, `_manifest`, `run`,
`inspect_export`), `src/itemizer/itemize.py` (`load_standalone_fewshots`), `src/itemizer/bootstrap/data.py`
(`find_dataset`, `missing_dataset`), `src/itemizer/cli.py`, `src/itemizer/readiness.py`, `prompts/fewshot_standalone_v1.yaml`,
`README.md`, `docs/operator-notes.md`, tests in `tests/test_fresh_install.py` and `tests/test_pipeline.py`.
