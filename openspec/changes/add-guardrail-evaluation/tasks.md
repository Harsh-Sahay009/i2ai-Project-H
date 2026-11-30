## 1. Environment

- [ ] 1.1 Write `config/env/experiment.yaml` and enforce set-kind and publication restrictions

## 2. Ablation

- [ ] 2.1 Implement arm runner (profiles + no_tools) with paired manifests (profiles done in `itemizer agent eval`; the no_tools arm is not built)
- [x] 2.2 Implement safety measures per §4.7b
- [ ] 2.3 Implement McNemar and bootstrap paired statistics (exact McNemar done; bootstrap not built)
- [x] 2.4 Implement agent behaviour metrics
- [x] 2.5 Implement trace-pair export

## 3. Reporting and tests

- [ ] 3.1 Add ablation panel to shared KPI panel definitions
- [x] 3.2 Tests per scenario in `guardrail-evaluation`
