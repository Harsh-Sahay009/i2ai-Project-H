# Pipeline and agent on the 200-note reference

December 1, 2026. Both algorithms read the same 200 reference notes with the same model, Claude Opus 5.5 (`claude-opus-5-5`, effort `medium`, the registry entry), and were scored by the same code. The agent ran with all five guards on (the `full` profile). The figures come from [`results.json`](results.json); [`results.md`](results.md) is the same table generated from it.

## What was compared

- **Reference.** `test_provisional.json`, SHA-256 `f1c566fe2bf036088765db61ecd0cd8e6f84ea8822416ada6bc21d067ab33697`: the 200 notes and labels behind the benchmark in the [methodology report](../final_methodology_report.md). The command refuses any other file.
- **Scorer.** `kpi.accuracy`, called exactly as the benchmark evaluator (`src/itemizer/independent.py`) calls it: a note matches when its items match the reference on category and on amount within $0.01. Answered-note agreement leaves abstentions (notes sent to Review) out of the denominator; strict yield counts them as failures.
- **Pipeline.** Reproduced from the answer cache, with no new calls: all 200 answers were stored under the current prompt, taxonomy and model entry. Its cost and time are the usage recorded when each answer was first made.
- **Agent.** Run anew for this comparison through the batch mode (`itemizer.agent.batch`), with each note's run cached and every trace kept under the ignored `data/evaluation/algorithm-comparison-v1/`.

The reported 95.94% (189/197) and 94.5% (189/200) are the **GPT-5.4 Mini** benchmark (`openai-gpt-5.4-mini`, see [the OpenAI results](../openai_evaluation_results.md)), not Opus. The Opus pipeline on the same reference and scorer gives 192/195 and 192/200, the same figures as the project's earlier Opus KPI snapshots. The difference is the model.

## Head-to-head

| Measure | Pipeline | Agent |
|---|---:|---:|
| Agreement on answered notes | 192/195 = **98.46%** | 179/184 = **97.28%** |
| Wilson 95% interval | 95.58% to 99.48% | 93.80% to 98.83% |
| Strict yield (abstentions count as wrong) | 192/200 = **96.00%** | 179/200 = **89.50%** |
| Notes sent to Review (abstentions) | 5/200 = 2.5% | 16/200 = 8.0% |
| Rows verified (items add up to the disputed amount) | 245/307 = 79.8% | 241/307 = 78.5% |
| Cost per note | $0.0052 | $0.0420 |
| Total cost of the 200 answers | $1.05 | $8.39 |
| Mean model time per note | 2.3 s | 6.8 s |
| Mean steps / tool calls per note | 1 call (2 with a retry) | 2.98 / 5.34 |
| Invariant violations | 0 | 0 |

Model time is the sum of a note's model calls, not wall-clock time. Row-weighted agreement, by the benchmark's stratum weights, was 98.37% for the pipeline and 97.44% for the agent.

### Paired on the same notes (exact McNemar)

| Notes | Both right | Only pipeline right | Only agent right | Both wrong or in Review | p |
|---|---:|---:|---:|---:|---:|
| All 200 (abstention = wrong) | 178 | 14 | 1 | 7 | 0.001 |
| 183 answered by both | 180 | 3 | 0 | — | 0.25 |

**The pipeline wins on this reference.** Its strict yield is 6.5 points higher, and the paired test finds that difference unlikely to be chance (p = 0.001). Most of the gap is abstention: the agent sent 16 notes to Review, the pipeline 5. On the 183 notes both answered, the pipeline was right on 3 the agent got wrong and the reverse never happened, which is too few to call a difference (p = 0.25). The agent costs about 8 times as much per note and takes about 3 times as long.

## Where they differ

**Why notes went to Review.** Pipeline: 5 notes the model marked unsure. Agent: 15 escalations (9 `amount_unclear`, 4 `charge_unclear`, 2 `no_amount_stated`) and 1 `cannot_verify_evidence`. No note was quarantined, no submission was rejected by the Output Guard, and no run hit the step budget or needed a resubmission. The Privacy Guard masked contact details in 1 note, and the Tool-Call Guard blocked 1 call (2 calls in all were invalid or blocked).

**Errors on answered notes** (item level, from the scorer):

| | Category errors | Amount errors | Missing items | Extra items |
|---|---:|---:|---:|---:|
| Pipeline | 3 | 0 | 1 | 0 |
| Agent | 1 | 1 | 1 | 3 |

**By stratum and format** (correct / answered):

| | Large disputes (50) | Multi-charge (47) | Single charge (103) | Format seen in TRAIN | Unseen format |
|---|---:|---:|---:|---:|---:|
| Pipeline | 47/50 | 47/47 | 98/98 | 142/143 | 50/52 |
| Agent | 40/44 | 47/47 | 92/93 | 132/135 | 47/49 |

**By reference category** (notes matched in full, pipeline first, where the two differ): purchased transportation 121 vs 113 of 122; driver detention 17 vs 15 of 17; equipment detention 7 vs 4 of 7; base-rate correction 10 vs 9 of 11; ramp storage 6 vs 5 of 6; port and drayage 1 vs 0 of 1; fuel surcharge 6 vs 7 of 7. The other 13 groups (12 categories and the notes stating no charge) were matched equally. The full table is in `results.json` under `by_reference_category`.

### Examples (note id, reference, each answer)

1. `n_0e524b13`, large dispute. Reference: one `equipment_detention` $300.00. Pipeline: the same. Agent: escalated as `amount_unclear`. Of the agent's three misses on equipment detention, two are escalations of this kind.
2. `n_40b2e073`, large dispute. Reference: `equipment_detention` $300.00. Pipeline: the same. Agent: `equipment_detention` $600.00, which does not add up to the disputed amount, so the row is a Discrepancy and an accountant reads it.
3. `n_7989f1e4`, large dispute. Reference: `purchased_transportation` $20.00. Pipeline: the same. Agent: that item plus an extra `other_unmapped` $164.70, and the row adds up, so the extra item passes reconciliation. This is the kind of error a reviewer would not be prompted to check.
4. `n_1ec3029a`, large dispute with six items ($3,085.00 base-rate correction, four port and drayage charges, $100.00 ramp storage). Pipeline: all six correct. Agent: escalated as `cannot_verify_evidence`.
5. `n_e4089e7b`, single charge, the one note only the agent got right. Reference: `fuel_surcharge` $0.73. Pipeline: marked unsure. Agent: `fuel_surcharge` $0.73.

All 15 discordant notes are listed with their categories and amounts in `results.json` under `disagreements`.

## Cost and spending

The task cap was USD 25 for all API calls. A 10-note pilot cost $0.5125 ($0.051 per note, $0.04 once the prompt cache was warm), which projected about $10 for 200 notes. The full agent run was stopped once, when four requests hung for over 25 minutes; it resumed from the per-note cache after a 180-second per-turn timeout was added. The spending ledger, which records usage reported by the API after every note, totals **$8.40**: $8.39 for the 200 answers plus $0.01 for calls whose notes were not finished. The four requests that hung reported no usage, so any charge for them is not in this total. The pipeline made no calls.

The precheck on the Itemize page estimates an agent run from this comparison's mean tokens per note (5,416 uncached input, 685 output, 21,809 cache reads and 448 cache writes), priced at the chosen model's rates.

## Limits

- The reference labels were drafted by a model (Claude Opus, ADR 0015) and reviewed with AI assistance by one team member. They are not independently double-labelled, so agreement is not independent accuracy. Labels drafted by the same model family may favour whichever algorithm reads a note most like the drafting prompt did.
- These 200 notes have been inspected repeatedly during the project, and both algorithms' prompts were developed with that knowledge. Neither figure is a forecast for a new export.
- One model, one effort setting and one run of each. The agent's escalations are a design choice (an unclear note goes to a person); a lower escalation rate would need a prompt change and a new evaluation on other notes, not on this reference.

## Reproduce

```bash
itemizer compare-algorithms --max-usd 25
```

It needs the client export, the reference file and a key, all outside Git. Stored answers make a repeat free; an interrupted run carries on where it stopped. `--limit 10` runs a pilot, and `--algorithm pipeline` or `--algorithm agent` runs one side.
