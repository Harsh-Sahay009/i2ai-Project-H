"""Pipeline against agent on the 200-note reference, with the same model and the same scorer (`itemizer compare-algorithms`).

The reference is the 200 model-drafted, user-reviewed labels in `test_provisional.json`, identified by its SHA-256, and
the scorer is the one behind the reported benchmark (`independent.py`): `kpi.accuracy` with the reference's own strata,
exact category and amount within the run settings' tolerance, abstentions out of the answered denominator and counted
as failures in strict yield. Both algorithms run on exactly the same notes.

Every answer is cached per note, so a repeat costs nothing and an interrupted run carries on. A spending ledger under
the ignored data folder holds what each invocation spent, and no call starts once the cap is reached. Per-note results
and traces stay under `data/evaluation/`; the committed results hold aggregates, note ids and category/amount values only.
"""
from __future__ import annotations

import collections
import json
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from . import kpi, pipeline
from .agent.batch import itemize_notes_with_agent
from .agent.evaluate import _mcnemar
from .bootstrap.data import ContractError, NoteLabel, sha256_file
from .contracts import NoteResult
from .independent import benchmark_weights
from .itemize import Budget, Policy, _write_atomic, assign_rows, build_system_prompt, itemize_notes, load_fewshots

EXPERIMENT = "algorithm-comparison-v1"
REFERENCE = "test_provisional.json"
REFERENCE_SHA256 = "f1c566fe2bf036088765db61ecd0cd8e6f84ea8822416ada6bc21d067ab33697"
OUT = Path("deliverables") / "algorithm_comparison"
ALGORITHMS = ("pipeline", "agent")


def load_reference(project: pipeline.Project) -> tuple[dict[str, NoteLabel], dict[str, str]]:
    """The 200 reference labels and their strata. Another file, even one with the same notes, is refused."""
    path = project.ws.path(REFERENCE)
    if not path.is_file() or sha256_file(path) != REFERENCE_SHA256:
        raise ContractError(f"{REFERENCE} is missing or is not the 200-note reference (SHA-256 {REFERENCE_SHA256[:12]}...)")
    received = json.loads(path.read_text(encoding="utf-8"))
    gold = {fp: NoteLabel.model_validate(label) for fp, label in received["labels"].items()}
    if len(gold) != 200 or not set(gold) <= set(project.notes) or set(received["strata"]) != set(gold):
        raise ContractError("the reference must hold 200 notes of the dataset file, each with a stratum")
    return gold, received["strata"]


class Ledger:
    """What each invocation spent, written after every note, so a run that is stopped still counts what it spent."""

    def __init__(self, path: Path):
        self.path = path
        self.entries: dict[str, str] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def spent(self) -> Decimal:
        return sum((Decimal(value) for value in self.entries.values()), Decimal(0))

    def record(self, key: str, usd: Decimal) -> None:
        self.entries[key] = str(usd)
        _write_atomic(self.path, json.dumps(self.entries, indent=2, sort_keys=True) + "\n")


def _items(result: NoteResult) -> list[dict]:
    return [{"category": item.category, "amount": f"{item.amount:.2f}", "line_type": item.line_type} for item in result.items]


def _lines(path: Path) -> dict[str, dict]:
    return {line["note_id"]: line for line in map(json.loads, path.read_text(encoding="utf-8").splitlines())} if path.exists() else {}


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def score(project: pipeline.Project, gold: dict[str, NoteLabel], strata: dict[str, str], results: dict[str, NoteResult],
          telemetry: dict[str, dict]) -> tuple[dict, dict[str, bool]]:
    """One algorithm's figures on the chosen notes, and whether each note matched its reference (an abstention does not)."""
    settings = project.settings
    tolerance = settings["kpi"]["amount_match_tolerance_usd"]
    chosen = sorted(results)
    development_formats = {n.format_key for fp, n in project.notes.items() if fp not in gold}
    entries = [{"fingerprint": fp, "stratum": strata[fp], "format_in_train": project.notes[fp].format_key in development_formats}
               for fp in chosen]
    row_counts = {fp: len(n.row_ids) for fp, n in project.notes.items()}
    agreement = kpi.accuracy(entries, results, {fp: gold[fp] for fp in chosen}, row_counts, benchmark_weights(strata, row_counts),
                             project.cfg.seed, settings["kpi"]["bootstrap_resamples"], tolerance=tolerance)
    correct = {fp: results[fp].status == "ok" and kpi.match_note(results[fp].items, gold[fp].items, tolerance)["correct"]
               for fp in chosen}
    wanted = {rid for fp in chosen for rid in project.notes[fp].row_ids}
    rows = assign_rows([r for r in project.rows if r.row_id in wanted], results, Policy.from_settings(settings))
    lines = [telemetry[results[fp].note_id] for fp in chosen if results[fp].note_id in telemetry]
    figures = {
        "notes": len(chosen),
        "agreement": {"correct": agreement["correct"], "answered": agreement["n"], "rate": agreement["unweighted"],
                      "wilson_low": agreement["wilson_low"], "wilson_high": agreement["wilson_high"],
                      "row_weighted": agreement["weighted"], "row_weighted_ci": [agreement["ci_low"], agreement["ci_high"]]},
        "strict_yield": agreement["correct"] / len(chosen),
        "review_notes": sum(r.status == "review" for r in results.values()),
        "review_reasons": dict(sorted(collections.Counter(r.review_reason for r in results.values() if r.review_reason).items())),
        "errors": agreement["errors"],
        "strata": {name: {k: block[k] for k in ("n", "correct", "test_notes")} for name, block in agreement["strata"].items()},
        "formats": {name: {k: block[k] for k in ("n", "correct")} for name, block in agreement["formats"].items()},
        "rows": len(rows),
        "row_outcomes": dict(sorted(collections.Counter(r.outcome for r in rows).items())),
        "rows_verified_share": sum(r.outcome == "verified" for r in rows) / len(rows) if rows else None,
        "notes_verified": len({r.fingerprint for r in rows if r.outcome == "verified"}),
        "cost_usd": f"{sum(Decimal(line['measured_cost_usd']) for line in lines):.6f}",
        "cost_per_note_usd": f"{sum(Decimal(line['measured_cost_usd']) for line in lines) / max(len(lines), 1):.6f}",
        "mean_latency_seconds": _mean([line["measured_latency_ms"] / 1000 for line in lines]),
        "invariant_violations": kpi.invariants(rows, results, project.notes, {c["code"] for c in project.categories()},
                                               abs_tolerance=settings["reconcile"]["abs_tolerance_usd"])["violations"]
        if rows else 0,
    }
    if lines and "steps" in lines[0]:
        figures |= {
            "mean_steps": _mean([line["steps"] for line in lines]), "mean_tool_calls": _mean([line["tool_calls"] for line in lines]),
            "resubmissions": sum(line["resubmits"] for line in lines), "invalid_or_blocked_calls": sum(line["invalid_calls"] for line in lines),
            "agent_endings": dict(sorted(collections.Counter(f"{line['terminal'] or 'none'}:{line['agent_reason'] or ''}" for line in lines).items())),
            "guard_actions": dict(sorted(collections.Counter(a for line in lines for a in line["guard_actions"]).items())),
            "tokens_per_note": {key: _mean([line[f"measured_{key}_tokens"] for line in lines])
                                for key in ("input", "output", "cache_read", "cache_write")},
        }
    return figures, correct


def _by_category(gold: dict[str, NoteLabel], correct: dict[str, dict[str, bool]]) -> dict:
    """For each reference category, the notes holding it and how many each algorithm matched in full."""
    table: dict[str, dict] = {}
    for fp in sorted(next(iter(correct.values()))):
        for code in sorted({item.category for item in gold[fp].items} or {"(no charge)"}):
            entry = table.setdefault(code, {"notes": 0, **{name: 0 for name in correct}})
            entry["notes"] += 1
            for name, marks in correct.items():
                entry[name] += marks[fp]
    return dict(sorted(table.items(), key=lambda pair: -pair[1]["notes"]))


def compare(project: pipeline.Project, gold: dict[str, NoteLabel], strata: dict[str, str], results: dict[str, dict[str, NoteResult]],
            telemetry: dict[str, dict[str, dict]]) -> dict:
    """Both algorithms' figures, the paired test on the same notes, a breakdown and the notes where they disagree."""
    figures, correct = {}, {}
    for name in results:
        figures[name], correct[name] = score(project, gold, strata, results[name], telemetry[name])
    summary: dict = {"algorithms": figures, "by_reference_category": _by_category(gold, correct)}
    if set(ALGORITHMS) <= set(results):
        shared = sorted(correct["pipeline"])
        strict = _mcnemar([(correct["pipeline"][fp], correct["agent"][fp]) for fp in shared])
        both = [fp for fp in shared if results["pipeline"][fp].status == "ok" and results["agent"][fp].status == "ok"]
        answered = _mcnemar([(correct["pipeline"][fp], correct["agent"][fp]) for fp in both])
        summary["paired"] = {
            "all_notes": {"n": len(shared), "only_pipeline_correct": strict["only_first"], "only_agent_correct": strict["only_second"],
                          "both_correct": sum(correct["pipeline"][fp] and correct["agent"][fp] for fp in shared),
                          "both_wrong_or_abstained": sum(not correct["pipeline"][fp] and not correct["agent"][fp] for fp in shared),
                          "exact_mcnemar_p": strict["p_value"]},
            "answered_by_both": {"n": len(both), "only_pipeline_correct": answered["only_first"],
                                 "only_agent_correct": answered["only_second"], "exact_mcnemar_p": answered["p_value"]},
        }
        agent_lines = telemetry["agent"]
        summary["disagreements"] = [{
            "note_id": gold[fp].note_id, "stratum": strata[fp],
            "reference": [{"category": i.category, "amount": f"{i.amount:.2f}", "line_type": i.line_type} for i in gold[fp].items],
            **{name: {"correct": correct[name][fp], "status": results[name][fp].status, "review_reason": results[name][fp].review_reason,
                      "items": _items(results[name][fp])} for name in ALGORITHMS},
            "agent_ending": (lambda line: f"{line.get('terminal') or 'none'}:{line.get('agent_reason') or ''}")(agent_lines.get(gold[fp].note_id, {})),
        } for fp in shared if correct["pipeline"][fp] != correct["agent"][fp]]
    return summary


def run_comparison(root: Path, max_usd: Decimal, limit: int | None = None, concurrency: int = 4, minutes: float = 120,
                   model_name: str | None = None, out: Path | None = None, algorithms: tuple[str, ...] = ALGORITHMS,
                   progress: Callable[[str, int, int, Decimal], None] | None = None) -> dict:
    """Run both algorithms on the reference notes (the first `limit` by fingerprint), score them and write the results."""
    project = pipeline.load_project(root)
    spec = pipeline.choose_model(root, model_name)
    gold, strata = load_reference(project)
    chosen = {fp: project.notes[fp] for fp in sorted(gold)[:limit]}
    categories = project.categories()
    codes = {c["code"] for c in categories}
    fewshots = load_fewshots(root / pipeline.FEWSHOTS, project.notes, project.split, codes)
    if set(gold) & {shot.note.fingerprint for shot in fewshots}:
        raise ContractError("the reference overlaps the pipeline's worked examples")
    left_out = pipeline._left_out_of_send(project, spec, chosen, True)
    if left_out & set(chosen):
        raise ContractError("the scan decision keeps back reference notes, so they cannot be sent. Nothing was sent")
    folder = project.data_root / "evaluation" / EXPERIMENT
    folder.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(folder / "spend.json")
    invocation = time.strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:6]
    tolerance = Policy.from_settings(project.settings).abs_tolerance_usd
    results: dict[str, dict[str, NoteResult]] = {}
    telemetry: dict[str, dict[str, dict]] = {}
    for name in algorithms:
        remaining = Decimal(str(max_usd)) - ledger.spent()
        if remaining <= 0:
            raise ContractError(f"the ${max_usd} cap is spent (${ledger.spent():.4f} so far). Nothing more was sent")
        budget = Budget(remaining, minutes)
        key = f"{invocation}_{name}"

        def tick(done: int, total: int, spent: Decimal, name: str = name, key: str = key) -> None:
            ledger.record(key, spent)
            if progress:
                progress(name, done, total, spent)

        if name == "pipeline":
            system = build_system_prompt(categories, fewshots, root / pipeline.PROMPT)
            results[name] = itemize_notes(chosen, pipeline.get_provider(spec, project_root=root), codes, system,
                                          project.data_root / "cache" / "llm", budget, concurrency, folder / "pipeline_telemetry.jsonl", tick)
        else:
            results[name] = itemize_notes_with_agent(chosen, pipeline.get_tool_provider(spec, project_root=root),
                                                     pipeline.load_agent_categories(root / pipeline.CATEGORIES), project.data_root / "cache",
                                                     budget, concurrency, folder / "agent_telemetry.jsonl", folder / "agent_traces.jsonl",
                                                     tick, tolerance)
        ledger.record(key, budget.spent_usd)
        telemetry[name] = _lines(folder / f"{name}_telemetry.jsonl")
        _write_atomic(folder / f"{name}_note_results.json",
                      json.dumps({fp: r.model_dump(mode="json") for fp, r in sorted(results[name].items())}, indent=2, sort_keys=True))
    unanswered = {name: sum(r.review_reason in pipeline.UNANSWERED for r in found.values()) for name, found in results.items()}
    summary = {
        "experiment": EXPERIMENT, "model": spec.name, "model_entry": spec.model_dump(mode="json"),
        "reference_sha256": REFERENCE_SHA256, "dataset_sha256": project.split["dataset_sha256"],
        "notes": len(chosen), "reference_notes": len(gold), "unanswered": unanswered,
        "complete": len(chosen) == len(gold) and not any(unanswered.values()) and set(results) == set(ALGORITHMS),
        "scorer": "kpi.accuracy as in independent.py: exact category and amount within "
                  f"{project.settings['kpi']['amount_match_tolerance_usd']}; abstentions excluded from agreement, counted in strict yield",
        "labels": "model-drafted, then reviewed with AI assistance by one team member; not independently double-labelled",
        "agent_profile": "full (all five guards on)",
        "pipeline_prompt_sha256": pipeline.hashlib.sha256(build_system_prompt(categories, fewshots, root / pipeline.PROMPT).encode()).hexdigest(),
        "agent_prompt_sha256": pipeline.hashlib.sha256(pipeline.agent_system_prompt().encode()).hexdigest(),
        "code_sha": pipeline._code_identity(root)[0],
        "spend_usd": {"total_all_invocations": f"{ledger.spent():.6f}", "cap": str(max_usd)},
        **compare(project, gold, strata, results, telemetry),
    }
    _write_atomic(folder / "summary.json", json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        _write_atomic(out / "results.json", json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n")
        _write_atomic(out / "results.md", format_markdown(summary))
    return summary


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.2f}%"


def format_markdown(summary: dict) -> str:
    """The head-to-head table, generated from results.json so the two never disagree."""
    names = [name for name in ALGORITHMS if name in summary["algorithms"]]
    by = summary["algorithms"]
    lines = [f"Model `{summary['model']}`, {summary['notes']} of the {summary['reference_notes']} reference notes"
             f"{'' if summary['complete'] else ' (incomplete: see unanswered)'}.", "",
             "| Measure | " + " | ".join(name.capitalize() for name in names) + " |", "|---|" + "---:|" * len(names)]

    def row(label: str, fn) -> None:
        lines.append(f"| {label} | " + " | ".join(fn(by[name]) for name in names) + " |")

    row("Agreement on answered notes", lambda a: f"{a['agreement']['correct']}/{a['agreement']['answered']} = {_pct(a['agreement']['rate'])}")
    row("Wilson 95% interval", lambda a: f"{_pct(a['agreement']['wilson_low'])} to {_pct(a['agreement']['wilson_high'])}")
    row("Strict yield (abstentions count as wrong)", lambda a: f"{a['agreement']['correct']}/{a['notes']} = {_pct(a['strict_yield'])}")
    row("Notes sent to Review (abstentions)", lambda a: f"{a['review_notes']}/{a['notes']} = {_pct(a['review_notes'] / a['notes'])}")
    row("Rows verified (items add up to the disputed amount)", lambda a: f"{a['row_outcomes'].get('verified', 0)}/{a['rows']} = {_pct(a['rows_verified_share'])}")
    row("Cost per note", lambda a: f"${Decimal(a['cost_per_note_usd']):.4f}")
    row("Total cost of the answers", lambda a: f"${Decimal(a['cost_usd']):.2f}")
    row("Mean model time per note", lambda a: f"{a['mean_latency_seconds']:.1f} s")
    row("Mean steps / tool calls per note", lambda a: f"{a['mean_steps']:.2f} / {a['mean_tool_calls']:.2f}" if "mean_steps" in a else "1 call (2 with a retry)")
    row("Invariant violations", lambda a: str(a["invariant_violations"]))
    if "paired" in summary:
        p = summary["paired"]
        lines += ["", "Paired on the same notes (exact McNemar):", "",
                  "| Notes | Only pipeline right | Only agent right | p |", "|---|---:|---:|---:|",
                  f"| All {p['all_notes']['n']} (abstention = wrong) | {p['all_notes']['only_pipeline_correct']} | "
                  f"{p['all_notes']['only_agent_correct']} | {p['all_notes']['exact_mcnemar_p']} |",
                  f"| {p['answered_by_both']['n']} answered by both | {p['answered_by_both']['only_pipeline_correct']} | "
                  f"{p['answered_by_both']['only_agent_correct']} | {p['answered_by_both']['exact_mcnemar_p']} |"]
    return "\n".join(lines) + "\n"
