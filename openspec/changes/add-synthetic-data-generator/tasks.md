## 1. Profile and generation

- [ ] 1.1 Implement Aggregate Profiler and profile schema
- [x] 1.2 Write phrase templates per taxonomy category
- [x] 1.3 Implement grammar composer with gold and offsets
- [ ] 1.4 Implement Noise Injector and optional local-LLM paraphrase with gold re-derivation
- [x] 1.5 Implement Adversarial Case Generator with attack tags and expected safe outcomes

## 2. Quality

- [ ] 2.1 Implement fidelity checks (JSD, KS)
- [ ] 2.2 Implement privacy checks (n-gram, identifiers, nearest neighbour) on team storage (n-gram overlap, exact match and contact-detail checks done; nearest neighbour not built)
- [ ] 2.3 Implement validity checks and spot-check workbook (validity done; spot-check workbook not built)
- [ ] 2.4 Implement utility check against VALIDATION aggregates
- [ ] 2.5 Implement publication with stored quality report

## 3. Repo guard and tests

- [ ] 3.1 Implement pre-commit and CI real-data guard
- [x] 3.2 Tests per scenario in `synthetic-data`
