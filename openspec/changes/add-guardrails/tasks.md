## 1. Guards

- [x] 1.1 Implement Input Guard (delimiters, stripping, rule detector)
- [ ] 1.2 Train and evaluate the injection classifier on ADV-train / ADV-test (not built: rules only; the ADV set is too small to split)
- [x] 1.3 Implement Tool-Call Guard
- [x] 1.4 Implement Output Guard with amount-from-tool transcript check
- [x] 1.5 Implement Action Guard
- [x] 1.6 Implement Privacy Guard (e-mail and phone patterns; no NER yet)

## 2. Profiles and telemetry

- [ ] 2.1 Implement profile resolver with environment lock (profiles exist and `full` is the default; the environment lock is not built)
- [x] 2.2 Emit guard decision telemetry for the Agent Trace Viewer (guard events in every trace; shown in the demo and the hosted app)

## 3. Tests

- [x] 3.1 Tests per scenario in `guardrails` using ADV fixtures
