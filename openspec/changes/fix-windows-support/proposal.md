# Run on Windows

## Why

The project was set up on a Windows PC and did not work. On this Mac, a checkout with Windows line endings and no
`fcntl` module reproduces three failures, and reading the code finds three more risks:

- `paid.py` imports `fcntl`, which Windows does not have, so every path that loads it fails: the OpenAI adapter in the
  model registry, `algorithm_comparison` and the independent evaluation.
- Git for Windows checks text files out with CRLF by default. The committed sample export and the synthetic set are
  compared byte for byte with what their generators write, and the hashes of categories and worked examples go into
  run manifests, so they differ from every other machine.
- A machine without `git` on its PATH (a ZIP download) crashes on every page action: the data folder check and the
  run's code identity call `git` and do not expect it to be missing.
- Some text files are read and written without an encoding, so Windows uses its code page instead of UTF-8. Python
  3.12 does not default to UTF-8 there.

## What changes

- `paid.py` locks its ledger with `msvcrt` when `fcntl` is missing, and skips the folder flush Windows cannot do.
- `.gitattributes` keeps every text file on LF on every machine.
- No `git` means no repo tracks the data folder, and the run records `no-git`.
- Every `read_text` and `write_text` in `src/` names UTF-8; a test keeps it so.

## Impact

`src/itemizer/paid.py`, `src/itemizer/bootstrap/data.py`, `src/itemizer/pipeline.py`, `src/itemizer/independent.py`,
`src/itemizer/shipment_review.py`, `.gitattributes`, `tests/test_windows.py`. An existing Windows checkout needs a fresh
clone, or `git rm --cached -r . && git reset --hard`, to pick up LF.
