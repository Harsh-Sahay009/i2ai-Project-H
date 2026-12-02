## Context

`pipeline.run` reads notes with `itemize_notes`, then rows, the workbook and KPIs follow from `NoteResult`s. The agent (`agent/loop.py`) returns an `AgentResult` per note with a trace. See ADR 0018.

## Decisions

- **One code path.** `pipeline.run(algorithm=...)` swaps only the note-reading step: `itemize_notes` or `itemize_notes_with_agent`. The page and the CLI pass the choice through; neither holds logic.
- **Same shapes.** `to_note_result` maps an agent ending to a `NoteResult`. Submitted items are re-checked with `check_item` against the note itself, so masked text can never produce an evidence offset the workbook cannot show.
- **Cache and resume.** One file per note under `data/cache/agent/<model>/`, keyed by everything that can change the run. `provider_unavailable` and `budget_exhausted` are not stored. A turn times out after 180 seconds, so a hung request becomes `provider_unavailable` rather than stalling a run.
- **Same scorer.** The comparison uses `kpi.accuracy` exactly as `independent.py` does for the reported benchmark: the reference's own strata, its row weights, tolerance from `config/run.yaml`, abstentions out of the answered denominator. The reference is identified by SHA-256 and anything else is refused.
- **Budget.** A ledger under `data/evaluation/algorithm-comparison-v1/` records each invocation's spend after every note; no call starts once the cap is reached.
- **Privacy.** Per-note results and traces stay under ignored `data/`. The committed results hold aggregates, note ids and category/amount values.

## Risks

- The agent costs several times the pipeline per note; the precheck estimate makes that visible before a run.
- The reference labels are model-drafted and assisted-reviewed, so agreement is not independent accuracy.
