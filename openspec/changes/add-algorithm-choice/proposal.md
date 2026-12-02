## Why

The agent had been measured only for safety on synthetic notes, never for accuracy on real notes, and only the pipeline could run on an export. The team needs both on the 200-note reference with the same model and scorer, and the client needs to pick either one on the Itemize page.

## What Changes

- Agent batch mode: the agent over many notes, guards on, with results in the pipeline's shapes, per-note caching, resume and a recorded trace for every note.
- `itemizer compare-algorithms`: both algorithms on the 200-note reference with one model and the benchmark's scorer, a spending cap and a ledger, writing aggregates only.
- A run's algorithm (`pipeline` or `agent`) on the Itemize page and in `itemizer run --algorithm`, through one code path; the precheck estimate, run page, Runs & KPIs list and workbook show it.
- The head-to-head table under Runs & KPIs, read from the committed results.

## Capabilities

### New Capabilities
- `algorithm-choice`: per-run algorithm choice, agent batch mode, and the head-to-head comparison.

### Modified Capabilities
<!-- none: the pipeline's behaviour and its run ids are unchanged -->

## Impact

- `RunManifest` gains `algorithm` (left out of the hash for the pipeline); `ReviewReason` gains four agent-only reasons; schemas regenerated.
- New modules `itemizer.agent.batch`, `itemizer.algorithms`, `itemizer.algorithm_comparison`. ADR 0018.
- Paid run: USD 25 cap for the comparison, Opus 5.5, results in `deliverables/algorithm_comparison/`.
