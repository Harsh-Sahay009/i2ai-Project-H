## 1. Sample export

- [x] 1.1 `build_sample` from the synthetic set; `samples/sample_export.json` committed; a test that it regenerates byte for byte
- [x] 1.2 `workbook_bytes` with fixed timestamps, so the sample's hash never changes
- [x] 1.3 Cases chosen so the privacy scan flags none (no contact details, no name-like cues such as "PER DIEM")

## 2. Public folder

- [x] 2.1 `itemizer public-root DIR`: settings, synthetic dataset, split, scan and decision, category examples, worked examples, sample
- [x] 2.2 Keep existing runs; refuse a non-synthetic folder and the checkout itself
- [x] 2.3 `itemizer ui --root DIR`

## 3. Site

- [x] 3.1 "Use the sample export" and the sample download on the Itemize page
- [x] 3.2 Test: on the public folder, the sample goes from one click to a finished run, and Runs & KPIs lists only that run
- [x] 3.3 Operator notes: the public-site command and its environment
