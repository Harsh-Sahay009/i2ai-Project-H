## 1. Agent batch mode

- [x] 1.1 `itemize_notes_with_agent`: full profile, `NoteResult` per note, telemetry with steps and tool calls, traces file
- [x] 1.2 Per-note cache, no storing of failed calls or spent budgets, resume after an interruption
- [x] 1.3 Per-turn timeout in the Anthropic tool adapter

## 2. Algorithm choice

- [x] 2.1 `RunManifest.algorithm`, left out of the hash for the pipeline; four agent-only Review reasons; schemas regenerated
- [x] 2.2 `pipeline.run(algorithm=...)` and `inspect_export(algorithm=...)` with the measured agent cost per note
- [x] 2.3 `itemizer run --algorithm pipeline|agent`
- [x] 2.4 Itemize page choice (default Pipeline), precheck estimate, job, run page, Runs & KPIs list
- [x] 2.5 Comparison table under Runs & KPIs from the committed results

## 3. Head-to-head

- [x] 3.1 `itemizer compare-algorithms` with the benchmark scorer, a cap and a ledger
- [x] 3.2 Pilot on 10 notes, cost projection, then the 200 notes
- [x] 3.3 `deliverables/algorithm_comparison/` README and results
- [x] 3.4 Tests per scenario with a fake provider, no calls

Left out: a weekly-export agent run on all 729 notes (not needed for the comparison, and its estimate is shown before anyone starts one).
