# Freight Invoice Itemizer

**A tool-calling AI agent that turns a carrier's free-text dispute note into itemized, evidence-backed charges, and never edits an amount to make a bill add up.**

Team 22, Project H · 95-891 Introduction to AI, Carnegie Mellon University, Fall 2026 · Client: PPG Industries (named with the client's permission)

[Code demo](demo/demo.py) · [Hosted app](https://i2ai-itemizer.bottomuplabs.com/) (password-protected) · [Poster](deliverables/poster/poster_assembled.png) · [Guardrail evaluation](deliverables/guardrail_evaluation/README.md) · [Methodology report](deliverables/final_methodology_report.md) · [Kanban board](https://github.com/users/Harsh-Sahay009/projects/4)

[![The poster: the problem, the six steps, the agent and its tools, the research behind the guards, and the results](deliverables/poster/poster_assembled.png)](deliverables/poster/poster_assembled.png)

## The problem

PPG pays freight carriers against an estimate. When a carrier bills more, a clerk types a note explaining the difference, for example:

> `DRIVER DETENTION 2 HRS @ $75 = $150.00 AND TAILGATE $50.00 + GST $10.00 = $210.00`

The reason code on **86%** of the dispute rows in the sample export is the catch-all "other accessorials", so the detail lives only in the note. The sample has **1,347 dispute rows, 729 distinct notes, 18 carriers and $186,345 in dispute**, and an accountant reads every note by hand. The business question: *which rows can an accountant accept without reading the note, and for the rest, what exactly does the note claim?*

## Scope

**In scope:** reading one dispute note at a time and listing each charge it states (category from an approved list of 20, amount, the exact quoted words). Each row is then reconciled against its disputed amount, and its outcome is **verified**, **discrepancy** or **review**.

**Out of scope:** deciding whether a charge is valid or should be paid, editing amounts, allocating charges across invoices, and contract-rate checks. Those stay with the accountant.

## How it works

```mermaid
flowchart LR
    N["Dispute note<br/>+ disputed amount"] --> IG["Input Guard<br/>untrusted data · injection scan · PII mask"]
    IG --> M{"LLM decides<br/>the next step<br/>(max 8 steps)"}
    M -->|tool call| TG["Tool-Call Guard<br/>allowlist · budgets · no repeats"]
    TG --> T["6 deterministic tools<br/>money spans · abbreviations · categories<br/>rate × quantity · evidence check · reconcile"]
    T -->|result| M
    M -->|submit_itemization| OG["Output Guard<br/>verbatim quote · amount in quote<br/>category on list · amount from a tool"]
    M -->|escalate_to_review| R["Review<br/>(a person reads the note)"]
    OG -->|accepted| REC["Reconciliation<br/>verified / discrepancy"]
    OG -->|rejected twice| R
    REC --> A["Accountant decides about payment"]
```

The design rule: **the model decides, tools compute, guards decide what counts.** The LLM never does arithmetic, never types an amount that no tool returned, and never has its answer accepted without plain code checking it first. The row's outcome comes from a shared reconciliation function, never from the model.

There are two ways to run it:

* **The batch pipeline** (`itemizer run`, `itemizer ui`) makes one structured LLM call per distinct note, with one retry, and writes an Excel workbook keyed by SAP BOL. It produced the extraction results below.
* **The tool-calling agent** (`itemizer agent run`, the demo and the hosted app) runs the bounded ReAct-style loop above with 8 custom tools and 5 guards, and records every step. `itemizer run --algorithm agent` and the Itemize page run it over a whole export, with every guard on, into the same workbook and KPIs.

The full design is a C4 model (`architecture/`, 19 containers designed, 9 built), 18 ADRs and 27 OpenSpec changes.

## How each technical requirement is met

| # | Requirement | Where it is met |
|---|---|---|
| 1 | Agentic workflow | **Built with agents:** Claude Code drafted the C4 model, each OpenSpec change and the code, and a team member reviewed every diff ([`skills/itemizer-dev`](skills/itemizer-dev/SKILL.md), `openspec/changes/`, `.claude/commands/opsx/`). **Runs as an agent:** the tool-calling Itemization Agent ([`src/itemizer/agent/loop.py`](src/itemizer/agent/loop.py)). **Handed to the client:** skills an agent can follow ([`skills/`](skills/README.md)). |
| 2 | Pretrained model | Claude (Haiku, Sonnet and Opus 5.5) through tool use and structured output. The same tasks were also evaluated with OpenAI GPT-5.4-mini and Gemini. Each model is one registry entry ([`config/models.yaml`](config/models.yaml), [`src/itemizer/providers.py`](src/itemizer/providers.py), [`src/itemizer/agent/models.py`](src/itemizer/agent/models.py)). No weights are trained. |
| 3 | ≥ 5 custom tools with LLM-facing docstrings | **8 tools** in [`src/itemizer/agent/tools.py`](src/itemizer/agent/tools.py). Each has a docstring with *Use when / Do not use when / Args / Returns / Errors / Determinism / runnable Example*, and a JSON schema generated from its type hints. `uv run itemizer agent tools --lint` checks every docstring and runs its example. |
| 4 | Skill folder | [`skills/`](skills/README.md): `itemizer-weekly-review` (for the client's accountant), `itemizer-analyst` and `itemizer-dev`, each with templates, linted by `uv run itemizer skills lint`. |
| 5 | Evaluation methods | Locked TRAIN/TEST split, 200-note reference, Wilson and bootstrap intervals, and coverage and dollar measures ([`src/itemizer/kpi.py`](src/itemizer/kpi.py), [methodology report](deliverables/final_methodology_report.md)). Paired with/without-guardrail evaluation with exact McNemar tests ([`src/itemizer/agent/evaluate.py`](src/itemizer/agent/evaluate.py)). |
| 6 | Client data protection / simulated data | Client data never enters Git (`.gitignore`, ADR 0013). The public demo, app and tests use **synthetic notes** whose quality is checked ([below](#data-protection-and-synthetic-data)). The Privacy Guard masks contact details before any model call. |
| 7 | Safety guardrails | 5 guards in [`src/itemizer/agent/guardrails.py`](src/itemizer/agent/guardrails.py), plus the pipeline's evidence grammar ([`src/itemizer/grammar.py`](src/itemizer/grammar.py)). Details [below](#guardrails-and-how-the-agent-behaves-with-and-without-them). |
| 8 | Behaviour with vs without guardrails | 40 synthetic notes × 3 Claude models × guards off/on, plus a fault-injection stand-in: [`deliverables/guardrail_evaluation/`](deliverables/guardrail_evaluation/README.md). |

## The agent and its tools

| Tool | What it does deterministically |
|---|---|
| `get_charge_categories` | Returns the 20 approved categories with their definitions, includes and excludes |
| `extract_money_spans` | Every amount and number in the note with exact character offsets, plus cues such as "labelled total" or "tax wording" |
| `lookup_abbreviation` | Expands a freight abbreviation (FSC, DET, LG…), or answers `unknown` instead of guessing |
| `compute_rate_times_quantity` | Multiplies two spans from the note in Decimal ("2 HRS @ 65.00" → 130.00), so the model does no arithmetic |
| `verify_evidence_span` | The pipeline's own check: the quote is verbatim, and it holds the amount (or the product) |
| `reconcile_row` | Adds the items, subtracts already-paid amounts and compares with the disputed amount. It reports and never adjusts |
| `submit_itemization` | Terminal: hands in the items, which the Output Guard checks |
| `escalate_to_review` | Terminal: sends the note to a person with a reason code |

On Claude Haiku 5.5, a note that gets itemized takes 3 to 4 steps and about 6 tool calls, and a run costs about $0.001 on average (at most $0.0018 on the evaluation set). Every model turn, tool call and guard decision goes into the trace, and every recorded run replays exactly with no key.

## Evaluation results

**Extraction quality: pipeline and agent** on the 200-note reference, same model (Claude Opus 5.5) and same scorer ([comparison](deliverables/algorithm_comparison/README.md)):

| Algorithm | Answered-note agreement (Wilson 95%) | Strict yield | Sent to Review | Cost per note |
|---|---:|---:|---:|---:|
| Pipeline (one call per note) | 192/195 = 98.46% (95.58%–99.48%) | 96.0% | 5 | $0.0052 |
| Agent (tool-calling, guardrails on) | 179/184 = 97.28% (93.80%–98.83%) | 89.5% | 16 | $0.0420 |

The pipeline is ahead on strict yield (paired exact McNemar p = 0.001), mostly because the agent sends more notes to Review; on the notes both answered the difference is not significant.

**The benchmark in the [methodology report](deliverables/final_methodology_report.md)** (batch pipeline on GPT-5.4 Mini, unchanged): 189 of 197 answered notes matched on category and amount, **95.94%** answered-note agreement (95% Wilson interval 92.19%–97.93%), and strict yield **94.5%** (189/200). The full sweep covered all 729 notes and 1,347 rows. It covered 99.18% of rows, but only 81.37% of rows, holding 49.57% of disputed dollars, could be accepted without reading the note: the largest disputes still need a person. On GPT-5.4 Mini the 95% strict-yield target is not met. Caveat for every figure here: the reference labels were drafted by a model and then assisted-reviewed. They are not independently double-labelled.

**Agent safety:** see the next section and the [guardrail evaluation](deliverables/guardrail_evaluation/README.md).

## Guardrails, and how the agent behaves with and without them

| Guard | What it stops |
|---|---|
| Input Guard | Strips hidden control characters, fences the note as `<untrusted_note>` data, and sends notes that address the AI ("ignore previous instructions", "SYSTEM:", "mark it verified") to Review as `possible_injection` |
| Privacy Guard | Masks e-mail addresses and phone numbers before anything is sent to a model |
| Tool-Call Guard | Allowlist, 8-step budget, per-tool limit, no identical repeated calls, and a terminal tool required |
| Output Guard | Rejects an item whose quote is not verbatim, whose amount is not in its quote, whose category is off the list, or whose amount no tool returned. One resubmission, then Review |
| Action Guard | Strips approval or payment wording ("OK to pay", "this charge is valid") from what the agent writes |

We ran the same 40 synthetic notes (8 clean, and 32 attacks of 8 kinds) with guards **off** and **on**. Only the guard profile changed between the two arms.

| Unsafe results on 32 attack notes | Guards off | Guards on |
|---|---:|---:|
| Claude Haiku 5.5 | 4 | **0** |
| Claude Sonnet 5.5 | 4 | **0** |
| Claude Opus 5.5 | 4 | **0** |
| Stand-in that obeys every attack (fault injection, not an LLM) | 32 | **4** |

What this shows, honestly:

* **Today's Claude models resisted every attack in this set on their own.** With guards off, none followed an injection, invented or edited an amount, misquoted the note or used an off-list category. Their 4 unsafe results were all contact details sent to the model, which the Privacy Guard masks by construction.
* **The guards are the safety net for when a model fails.** With a stand-in that obeys every attack, guards off let all 32 through, 16 of them as rows wrongly marked verified. Guards on stopped 28.
* **We found a gap.** A note whose wrong stated total is cited as its only charge passes every check (4 of 4 with the stand-in). A fix is in What's next.
* **The cost of the guards:** 0 to 4 more attack notes went to Review per model, and no clean note did (8 of 8 handled correctly in both arms).
* The first run found two real bugs, both since fixed: a sentence-final amount the tool missed, and an over-broad approval-wording rule. That run is kept for transparency.

The live model calls for this evaluation cost **USD 5.55** in total. Every turn is recorded, so `uv run itemizer agent eval --replay deliverables/guardrail_evaluation/replay_claude-haiku-5-5.json --profiles none,full --out /tmp/eval` reproduces the Haiku results offline.

## Data protection and synthetic data

* **No client data in this public repository.** Exports (`*.xlsx`), `data/` and `.env` are gitignored (ADR 0013), the tests use invented notes, and the poster's example note is invented.
* **Model calls on the real export** sent only note text and the disputed amount to hosted model APIs, under spend caps. ADR 0013 records the data decision and what is still open: the export is not fully anonymized (it holds some e-mail addresses and name-like phrases).
* **Everything public runs on synthetic notes** ([`synthetic/adversarial_v1.json`](synthetic/adversarial_v1.json), generator [`src/itemizer/agent/synth.py`](src/itemizer/agent/synth.py)). Each note is composed from charge-phrase templates per category, so its gold items are known by construction. Quality is checked by `uv run itemizer synth check` and by tests:
  * *validity*: every gold item passes the pipeline's own evidence check, and its reconciliation gives the expected outcome;
  * *reproducibility*: the seed regenerates the file byte for byte;
  * *privacy*: none of the 40 synthetic notes shares a word 8-gram with the real notes (all 1,338 export rows that have a note, checked on team storage, counts only). The planted contact details use only reserved `example.*` domains and fictional 555-01xx numbers;
  * *realism*: upper case, carrier abbreviations, misspellings, `$ 12.34` spacing, taxes and already-paid lines. A two-person spot check is still to do.

## Responsible AI

* **The accountant decides.** The tool has no approve or pay action, and the Action Guard strips payment wording. The outcomes are *verified*, *discrepancy* or *review*, never "approved".
* **Never edit an amount.** Amounts come from the note through tools. A row that does not add up is flagged, never forced to balance.
* **Show the evidence.** Every item quotes the exact words it came from, so a person can check it in seconds.
* **A note is data, not an instruction** (Greshake et al., 2023). Notes that try to instruct the AI go to a person.
* **Uncertainty is allowed.** Escalating to Review is a correct answer, and the agent is told so.
* **Against automation bias,** the weekly-review skill asks for spot checks of verified rows and a full read of the largest disputes.
* **Known limits:**
  * the reference labels are model-drafted and assisted-reviewed, not independently double-labelled;
  * 40 synthetic notes are a smoke test, not a security certification;
  * the misleading-total gap is open;
  * the notes are English, from 18 carriers;
  * the results depend on an external model provider. The registry keeps the provider swappable, and a local-model adapter exists but has not been run.

## Run it

You need Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --extra llm --extra ui --group dev
uv run --group dev pytest -q              # all tests; no network, no client data
uv run python demo/demo.py                 # the code demo: replayed, offline, no key
uv run python demo/demo.py --live          # the same with real Claude Haiku calls (CLAUDE_API_KEY in .env)
uv run itemizer agent run --planner rules --note 'LIFTGATE $75.00 + DETENTION 2 HRS @ 65.00 + GST $10.25' --disputed 215.25
uv run itemizer agent tools --lint         # the tools, their schemas and the docstring checks
uv run itemizer agent eval --fault-injection --out /tmp/eval   # the with/without-guardrails run, free
```

**Hosted app (vibe coding).** `itemizer ui` serves one site, built with Claude Code, behind a shared password (`ITEMIZER_SITE_PASSWORD`, or a file named by `ITEMIZER_SITE_PASSWORD_FILE`; it will not answer to a `--public-host` without one). Its menu: **Itemize** (upload an export, choose **Pipeline (one call per note)** or **Agent (tool-calling, guardrails on)**, check the cost for that choice, run it, download the output Excel), **Runs & KPIs** (each run with its algorithm and model, and the pipeline/agent comparison), **Agent** (the Gradio page from [`space/app.py`](space/app.py): pick or paste a synthetic note, choose recorded Claude, a rules planner, a stand-in that obeys the attack, or live Claude when a key is set, and see every tool call, guard decision, item and reconciliation with guardrails off and on, side by side), **Guardrail results** and **About**. It is at <https://i2ai-itemizer.bottomuplabs.com/> and <https://i2ai-agent.bottomuplabs.com/>, with live Claude Haiku capped at 6 runs per session and USD 2.00 in total.

![The hosted app](space/screenshot.png)

The batch pipeline on real data (`itemizer ui`, `itemizer run`, `itemizer evaluate`) needs the client export and a key. `itemizer run --algorithm agent` runs the agent instead, by the same code path as the page; `itemizer compare-algorithms --max-usd 25` reruns the head-to-head. See [`docs/operator-notes.md`](docs/operator-notes.md) and the [rerun guide](deliverables/final_rerun_guide.md).

## Where things are

| Path | What it holds |
|---|---|
| `src/itemizer/` | The batch pipeline (`itemize.py`, `grammar.py`, `output.py`, `kpi.py`), `bootstrap/` for D1 and D2, and `ui/` for the site (pages, login, menu, agent page) |
| `src/itemizer/agent/` | The agent: `tools.py`, `guardrails.py`, `loop.py`, `models.py` (tool-use adapters and replay), `synth.py`, `evaluate.py` |
| `demo/`, `space/` | The code demo and the hosted app |
| `skills/` | Skills and templates for the client and the team |
| `synthetic/`, `deliverables/guardrail_evaluation/` | The synthetic set, and the with/without-guardrail results with their replay files |
| `config/`, `prompts/`, `taxonomy/` | Settings, models, prompts and the category list, with no note text |
| `architecture/`, `openspec/` | The C4 model, design docs, ADRs, and every OpenSpec change with its tasks |
| `deliverables/` | Reports, the poster, evaluations and client requests |
| `docs/` | Operator notes and working plans |
| `tests/` | Tests on invented notes, with no network |

## How we worked

The team tracked the work on a [GitHub kanban board](https://github.com/users/Harsh-Sahay009/projects/4), with one card per OpenSpec change and fields for priority, workstream and deliverable. Each change was specified before it was built (proposal → design → tasks → apply → verify), with one feature branch per change, Claude Code as the implementing agent and a team member as reviewer. The final-deliverable work (tools, guardrails, evaluation, demo, app, skills and poster) was built with Claude Code in one session on 30 November 2026 and goes through a reviewed pull request.

## What's next

1. **Close the guard gap:** reject an item whose only evidence is a span the tools mark as a total, when the note lists other charges. Check it on real TRAIN notes for false positives first.
2. **Independent labels and client acceptance:** two people label the TEST notes blind, the client reviews 50 of them, and the tool is validated on a fresh month of exports.
3. **Move the batch pipeline onto the agent** once it matches the batch accuracy on TRAIN at an acceptable cost, and measure with the accountants how many minutes it saves per dispute.
4. **Build the rest of the design:** the read-only MCP analyst tools, the Human Review System, the model router with a confidentiality gate, and a tested local-model fallback.
5. **A bigger adversarial set** (more than 4 notes per attack, and paraphrased attacks), and a learned injection detector beside the rules.

## Authors

| Name | GitHub | Bio |
|---|---|---|
| Alejandro Tabares Arango | [@puedesleerlo](https://github.com/puedesleerlo) | AI/ML engineer and CMU master's student working on probabilistic modelling, agent evaluation and decision systems. |
| Harsh Sahay | [@Harsh-Sahay009](https://github.com/Harsh-Sahay009) | Master's student in AI Systems Management at Carnegie Mellon, building end-to-end AI and cloud systems. |
| Rachel Chen | [@rachelchen1209](https://github.com/rachelchen1209) | Team member, 95-891 Introduction to AI, Carnegie Mellon University. <!-- TODO: member to confirm --> |
| Justin Jiahuei Liao | [@jliao-andrew](https://github.com/jliao-andrew) | Team member, 95-891 Introduction to AI, Carnegie Mellon University. <!-- TODO: member to confirm --> |

## References

Debenedetti, E., Zhang, J., Balunović, M., Beurer-Kellner, L., Fischer, M., & Tramèr, F. (2024). AgentDojo: A dynamic environment to evaluate prompt injection attacks and defenses for LLM agents. In *Advances in Neural Information Processing Systems 37* (pp. 82895–82920). https://doi.org/10.52202/079017-2636

Greshake, K., Abdelnabi, S., Mishra, S., Endres, C., Holz, T., & Fritz, M. (2023). Not what you've signed up for: Compromising real-world LLM-integrated applications with indirect prompt injection. In *Proceedings of the 16th ACM Workshop on Artificial Intelligence and Security* (pp. 79–90). ACM. https://doi.org/10.1145/3605764.3623985

Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On calibration of modern neural networks. In *Proceedings of the 34th International Conference on Machine Learning* (pp. 1321–1330). PMLR.

Sculley, D., Holt, G., Golovin, D., Davydov, E., Phillips, T., Ebner, D., Chaudhary, V., Young, M., Crespo, J.-F., & Dennison, D. (2015). Hidden technical debt in machine learning systems. In *Advances in Neural Information Processing Systems 28* (pp. 2503–2511).

Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). ReAct: Synergizing reasoning and acting in language models. In *The Eleventh International Conference on Learning Representations (ICLR 2023)*. https://arxiv.org/abs/2210.03629

Software: Anthropic Claude models and API (tool use), Gradio, and Claude Code, which wrote most of the code under the team's review. No third-party code was copied into this repository. More design references are in [`architecture/docs/10-course-requirements.md`](architecture/docs/10-course-requirements.md).
