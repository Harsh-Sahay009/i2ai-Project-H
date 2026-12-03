## 1. Fixes

- [x] 1.1 `paid.py`: `msvcrt` lock when `fcntl` is missing; no folder flush on Windows
- [x] 1.2 `.gitattributes`: LF for every text file
- [x] 1.3 No `git`: the data folder check and the code identity carry on
- [x] 1.4 UTF-8 on every `read_text` and `write_text`

## 2. Check

- [x] 2.1 `tests/test_windows.py`: loads without `fcntl`, works without `git`, names UTF-8 everywhere
- [x] 2.2 The suite passes on a clone made with `core.autocrlf=true` and `fcntl` blocked
