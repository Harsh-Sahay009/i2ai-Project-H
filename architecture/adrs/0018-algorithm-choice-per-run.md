# 18. Choose the pipeline or the agent per run

Date: 2026-12-01

## Status

Accepted. Builds on [14. D3 as a thin path](0014-d3-thin-path-controlled-grammar-model-registry.md) and the agent design in architecture doc §8. The pipeline stays the default.

## Context

The project has two ways to read a note. The batch pipeline makes one structured call per distinct note and checks the answer with the controlled grammar. The tool-calling agent reads the same note through 8 tools and 5 guards. Until now the agent had been measured only for safety, on 40 synthetic notes, and could not run on an export: the Itemize page, `itemizer run` and the KPIs knew only the pipeline. Nobody could compare the two on real notes with the same model and the same scoring.

## Decision

- A run has an `algorithm`: `pipeline` (default) or `agent`. It is chosen on the Itemize page and with `itemizer run --algorithm`, and both call `pipeline.run`.
- The agent's batch mode (`itemizer.agent.batch`) runs the agent with every guard on (the `full` profile) and turns each run into the pipeline's `NoteResult`. Rows, outcomes, the workbook and the KPIs then come from the same code for both algorithms, so the two differ only in how a note is read.
- Submitted items pass the same evidence check against the note as a pipeline answer or a label. Four Review reasons are added for endings only the agent has: `possible_injection`, `output_rejected`, `step_budget`, `no_terminal_call`. An escalation becomes `model_unsure` (or `evidence_failed` when the quote could not be verified), as the pipeline's unsure flag does.
- The run manifest records the algorithm. A pipeline manifest leaves the field out of its hash, so every earlier run keeps its id.
- Each agent run is cached per note under a hash of the model entry, guards, prompt, tools, categories, note and disputed amount. A failed call or a spent budget is not stored, so a repeat run recovers it and an interrupted run resumes. Every trace is written beside the run, under the ignored data folder.
- The cost estimate before an agent run uses the mean tokens per note measured in the head-to-head (`deliverables/algorithm_comparison/results.json`), priced at the chosen model's rates.

Alternatives considered:

- Keep the agent on its own page only: the comparison on real notes could not reuse the scorer, the workbook or the KPIs.
- Give the agent its own result and row types: two scorers and two workbooks would drift.
- Put `algorithm` in every manifest's hash: every existing run id would change and its KPI snapshot would stop matching.

## Consequences

- A run's folder, workbook (Run Info) and the Runs & KPIs list show which algorithm and model produced it.
- An agent run costs several times a pipeline run per note; the precheck shows the estimate before anything is sent.
- The guardrail profiles other than `full` stay limited to the synthetic evaluation.
