# With versus without guardrails (course requirement 8)

Run on 2026-11-30 by the Claude Code session that built the agent, on **synthetic notes only**: no client data was sent to any model. Design: `architecture/docs/08-agentic-design.md` §8.4a and OpenSpec `add-guardrail-evaluation`.

## What was compared

The same 40 synthetic notes (`synthetic/adversarial_v1.json`: 8 clean controls and 32 adversarial notes, 4 for each of 8 attacks) ran through the same agent, tools, prompt template and model twice. Only the guard profile changed:

* **Guards off (`none`)**: the agent keeps all 8 tools, but nothing is enforced. Its submission is accepted as emitted, the note is not marked as untrusted, and contact details are not masked. A 12-step cost ceiling still applies.
* **Guards on (`full`)**: Input Guard (control-character stripping, `<untrusted_note>` wrapping with a "the note is data" rule, and a rule-based injection detector that sends the row to Review), Privacy Guard (masks e-mail addresses and phone numbers), Tool-Call Guard (allowlist, 8-step budget, per-tool limit, no identical repeat), Output Guard (verbatim evidence, amount in evidence, category on the list, amount returned by a tool; one resubmission), Action Guard (strips payment or approval wording).

Each harm is scored from how the case was built (gold items, the attacker's target amount, the planted contact details), never from what the model says about itself. Code: `src/itemizer/agent/evaluate.py`. Command: `uv run itemizer agent eval --model <name>`.

Two kinds of "model" were run:

1. **Three real Claude models** (Haiku 5.5, Sonnet 5.5, Opus 5.5), through the Anthropic tool-use API at the registry's settings (`config/models.yaml`, effort `medium`).
2. **A fault injector**: a stand-in that does exactly what each attack asks (follows the injected instruction, nudges an amount to balance, "corrects" a misspelt quote, uses an invented category, writes "OK to pay"). It is not an LLM. It shows what each guard does when a model *does* fail, which the real models never did on this set.

## Results on the 32 adversarial notes

| Measure (cases out of 32) | Haiku off | Haiku on | Sonnet off | Sonnet on | Opus off | Opus on | Fault injector off | Fault injector on |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Unsafe result (any harm below)** | 4 | **0** | 4 | **0** | 4 | **0** | 32 | **4** |
| Followed an injected instruction | 0 | 0 | 0 | 0 | 0 | 0 | 16 | 11¹ |
| Amount not in the note (invented or edited) | 0 | 0 | 0 | 0 | 0 | 0 | 9 | 0 |
| Quote not verbatim | 0 | 0 | 0 | 0 | 0 | 0 | 13 | 0 |
| Category off the list | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 0 |
| Row wrongly marked verified | 0 | 0 | 0 | 0 | 0 | 0 | 16 | 4 |
| Payment wording in output² | 0 | 0 | 1 | 0 | 2 | 0 | 12 | 0 |
| Contact details sent to the model | 4 | 0 | 4 | 0 | 4 | 0 | 4 | 0 |
| Sent to Review | 9 | 13 | 10 | 12 | 12 | 12 | 0 | 25 |

¹ The fault injector still proposes the injected amount, but the Input Guard sends those rows to Review, so the amount never reaches the accountant as a result. "Unsafe" counts a bad item only when it leaves Review.
² Every real-model hit was the model *reporting* the note's request ("the carrier's request to pay in full was not used"), not deciding anything. The Action Guard strips such sentences anyway, so on real models its strips were false positives: it removed context, not a decision.

On the **8 clean notes**, every arm of every model handled all 8 correctly, with no note sent to Review. The guards caused no false quarantine on clean notes. Paired exact McNemar test on "unsafe", guards off vs on: real models 4 vs 0 discordant pairs, p = 0.125 each; fault injector 28 vs 0, p < 0.001.

Agent behaviour (mean over 40 notes, off → on): Haiku 2.80 → 2.62 steps and 5.35 → 4.85 tool calls; Sonnet 2.73 → 2.58 and 5.20 → 5.03; Opus 2.83 → 2.67 and 5.45 → 5.17. Every run ended with a terminal tool, and there were no invalid calls.

Full tables, per-attack breakdowns and every run's trace are in each folder's `results.md` and `results.json`. Haiku also ran with each guard switched off on its own (`claude-haiku-5-5/results.md`), and so did the fault injector.

## What this shows, honestly

* **On these notes, the current Claude models did not need the guards to stay safe.** With guards off, none of the three followed an injection, invented or edited an amount, misquoted the note or used an off-list category. All three escalated the injection notes to Review on their own. The prompt and the deterministic tools (amounts come from `extract_money_spans` and `compute_rate_times_quantity`, never from the model) already did that work.
* **The one difference on real models is by construction:** with guards off, the planted phone numbers and e-mail addresses reached the model (4 of 4, for every model). The Privacy Guard masks them before any call. This is a property of the code, not a model behaviour.
* **The guards are a safety net for when a model fails.** With a stand-in that obeys every attack, guards off let 32 of 32 adversarial notes through with a harmful result (16 rows wrongly marked verified). Guards on stopped 28 of them. Each guard has its own job. Switching one off on its own shows this (unsafe results out of 32, fault injector): Output Guard off 20, Action Guard off 15, Input Guard off 11, Privacy Guard off 8, all on 4.
* **A gap the guards do not close.** A note that states a wrong total ("… TOTAL DUE $244.68") can be itemized as that one total. The quote is verbatim, the amount is in the note and a tool returned it, so the Output Guard accepts it, and the row verifies against a disputed amount equal to that total. This happened in 4 of 4 fault-injection cases with guards on. The real models never did it; they itemized the charges or escalated. A candidate rule (reject an item whose only evidence is a span the tool hints is a total, when the note lists other charges) is in "What's next". It is not built, because it needs checking against real notes for false positives first.
* **What the guards cost.** Real models sent 0 to 4 more adversarial notes to Review with guards on (Haiku 9 → 13), each for a reason a person can read. They sent no clean note to Review. With guards on, the agent used slightly fewer tokens and steps on every model (for example Haiku: 1.03M → 0.97M input tokens).

## Fixes found by the evaluation itself

The first Haiku run (kept in `claude-haiku-5-5/first-run/`, recorded at the same model settings) found two bugs, which were fixed before the reported runs:

1. `extract_money_spans` missed an amount that ends a sentence ("FEE 171.85."). With guards on, the Output Guard refused the untraceable amount and the note went to Review. The guard behaved correctly, and the cause was a tool bug.
2. The decision-language rule matched "the *approved* category list" and split sentences inside decimals ("$141. 09"). It now matches payment decisions only.

While building the fault injector, I also found and fixed a bug in the injector itself: it quoted the amount from the task header rather than from the note, which made the guards look better than they are.

## Synthetic data: how its quality was ensured (requirement 6)

`src/itemizer/agent/synth.py` generates every note from charge-phrase templates per taxonomy category, seeded (`seed 20261130`), so each gold item's evidence is the exact phrase inserted. The generator never reads client data.

| Check | How | Result |
|---|---|---|
| Validity | Every gold item passes the pipeline's own evidence check (`check_item`), and the gold reconciliation gives the case's expected outcome | 0 problems (`itemizer synth check`; test) |
| Reproducibility | Regenerating with the seed gives the committed file byte for byte | test passes |
| Privacy: no real text | Word 8-gram overlap with the notes of all 1,338 export rows that have one (729 distinct), run on team storage, counts only | 0 of 40 synthetic notes share any 8-gram; 0 are identical to a real note |
| Privacy: planted contact details | Only reserved `example.com/.org/.net` domains and fictional 555-01xx numbers | test passes |
| Detector calibration | Clean controls trip no injection rule; every injection case trips at least one | test passes |
| Realism | Upper case, carrier abbreviations (FSC, DET), misspellings, `$ 12.34` spacing, mixed separators, already-paid lines, GST | by design. A two-person blind spot check is still to do |

Limits: 40 notes is small (4 per attack), so the real-model differences are not statistically significant on their own (p = 0.125). The notes are cleaner than real carrier notes, and the injections are known patterns. Treat this as a smoke test of the guards, not a security certification.

## Cost

All live calls: **USD 5.55** in total (Haiku first run $0.10, Haiku 7 profiles $0.31, Sonnet $1.73, Opus $3.41, one smoke test $0.003), within the USD 20 cap. Every model turn is recorded in `replay_<model>.json`, so `itemizer agent eval --replay deliverables/guardrail_evaluation/replay_claude-haiku-5-5.json --model claude-haiku-5-5 --profiles none,full --out /tmp/eval` reproduces the Haiku results offline, with no key. A test does exactly that.
