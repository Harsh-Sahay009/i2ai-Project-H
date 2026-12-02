"""The agent over many notes, with results in the pipeline's shapes (OpenSpec add-algorithm-choice).

`itemize_notes_with_agent` is the agent's counterpart of `itemize.itemize_notes`: one agent run per distinct note, with
every guard on (the `full` profile), and a `NoteResult` per note. The rows, the workbook and the KPIs then follow
from those results by the same code as a pipeline run, so the two algorithms differ only in how a note is read.

Each finished note is stored under a hash of everything that could change its run, so a repeat run makes no call and an
interrupted run carries on where it stopped. A failed call or a spent budget is not stored, so a repeat run recovers it.
Every run's trace (model turns, tool calls and guard decisions) is written beside the run, under the ignored data folder,
because a trace quotes the note.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from decimal import Decimal
from pathlib import Path

from ..bootstrap.data import ContractError, Note
from ..bootstrap.labels import check_item
from ..contracts import AGENT_REVIEW_REASONS, ChargeItem, NoteResult
from ..itemize import Budget, _write_atomic
from ..providers import ModelSpec
from . import guardrails as g
from .loop import AgentInput, AgentResult, build_system_prompt, run_agent
from .models import ToolUseProvider
from .tools import tool_definitions

PROFILE = g.FULL  # the only profile a batch run uses; the others exist for the guardrail evaluation on synthetic notes
CACHE_FOLDER = "agent"  # under data/cache/
_NOT_STORED = ("provider_unavailable", "budget_exhausted")  # a repeat run must try these again
_REASON_CODES = ("no_amount_stated", "amount_unclear", "charge_unclear", "conflicting_amounts", "instruction_in_note")
_BASES = ("named_in_note", "inferred_from_context", "no_description")


def cache_key(spec: ModelSpec, categories: list[dict], note: Note, tolerance: Decimal) -> str:
    """Everything that can change an agent run on this note: the model entry, the guards, the prompt, the tools, the
    category list, the note and its disputed amount."""
    codes = sorted(category["code"] for category in categories)
    payload = json.dumps([spec.name, spec.model, spec.effort, spec.base_url, spec.max_tokens, spec.refusal_fallback,
                          PROFILE.name, PROFILE.enabled, build_system_prompt(PROFILE), tool_definitions(codes),
                          categories, note.text, f"{note.disputed:.2f}", str(tolerance)],
                         sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def notes_needing_a_run(notes: dict[str, Note], spec: ModelSpec, categories: list[dict], cache_dir: Path,
                        tolerance: Decimal = Decimal("0.01")) -> int:
    """How many notes have no stored agent run, by the same key a run uses."""
    folder = Path(cache_dir) / CACHE_FOLDER / spec.name
    return sum(_stored(folder / f"{cache_key(spec, categories, note, tolerance)}.json") is None for note in notes.values())


def _stored(path: Path) -> dict | None:
    """A stored run, or None when it is missing or cannot be read. Its items are checked again either way."""
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return stored if isinstance(stored, dict) and isinstance(stored.get("outcome_reason"), str) else None


def to_note_result(note: Note, run: dict, codes: set[str], model: str, cached: bool) -> NoteResult:
    """The pipeline's result for one note, from one agent run.

    Submitted items pass the same evidence check against the note itself as a pipeline answer or a label, so the Privacy
    Guard's masking can never leave a quote the workbook cannot point at. A quarantined note goes to Review whatever it
    submitted, and an escalation is the agent's way of saying it is unsure.
    """
    common = dict(fingerprint=note.fingerprint, note_id=note.note_id, model=model, attempts=int(run.get("steps", 0)),
                  cost_usd=Decimal(0) if cached else Decimal(str(run.get("cost_usd", "0"))),
                  latency_ms=0 if cached else int(run.get("latency_ms", 0)), cached=cached)
    reason, terminal = run.get("outcome_reason") or "", run.get("terminal")
    if terminal == "escalate_to_review":
        if reason == "cannot_verify_evidence":
            return NoteResult(**common, status="review", review_reason="evidence_failed")
        return NoteResult(**common, status="review", review_reason="model_unsure",
                          reason_code=reason if reason in _REASON_CODES else "none")
    if terminal == "submit_itemization" and reason != "possible_injection":
        if run.get("no_charge_stated") and not run.get("items"):
            return NoteResult(**common, status="ok", no_charge_stated=True)
        items, violations = [], []
        for number, item in enumerate(run.get("items") or [], start=1):
            checked, errors = check_item(note, number, str(item.get("category")), item.get("amount"),
                                         str(item.get("evidence_text", "")), str(item.get("line_type")),
                                         str(item.get("derivation")), codes)
            if checked is None:
                violations += [code for code, _ in errors]
                continue
            basis = item.get("basis") if item.get("basis") in _BASES else "named_in_note"
            items.append(ChargeItem(**checked.model_dump(), basis=basis))
        if violations or not items:
            return NoteResult(**common, status="review", review_reason="evidence_failed",
                              violations=sorted(set(violations)) or ["empty_answer"])
        return NoteResult(**common, status="ok", items=items)
    if reason in ("possible_injection", *AGENT_REVIEW_REASONS, "refused", *_NOT_STORED):
        return NoteResult(**common, status="review", review_reason=reason)
    return NoteResult(**common, status="review", review_reason="no_terminal_call")


def _telemetry_line(result: NoteResult, run: dict) -> str:
    """Counts and codes only, with the pipeline's keys and the agent's own. No note text, no evidence, no secrets."""
    input_total = int(run.get("input_tokens", 0))
    read, write = int(run.get("cache_read_tokens", 0)), int(run.get("cache_write_tokens", 0))
    return json.dumps({
        "note_id": result.note_id, "attempts": result.attempts, "violations": result.violations,
        "input_tokens": 0 if result.cached else input_total - read - write, "output_tokens": 0 if result.cached else run.get("output_tokens", 0),
        "cache_read_tokens": 0 if result.cached else read, "cache_write_tokens": 0 if result.cached else write,
        "cost_usd": str(result.cost_usd), "latency_ms": result.latency_ms, "cached": result.cached,
        "measured_cost_usd": str(run.get("cost_usd", "0")), "measured_latency_ms": int(run.get("latency_ms", 0)),
        "measured_input_tokens": input_total - read - write, "measured_output_tokens": int(run.get("output_tokens", 0)),
        "measured_cache_read_tokens": read, "measured_cache_write_tokens": write,
        "status": result.status, "review_reason": result.review_reason,
        "steps": int(run.get("steps", 0)), "tool_calls": int(run.get("tool_calls", 0)),
        "invalid_calls": int(run.get("invalid_calls", 0)), "resubmits": int(run.get("resubmits", 0)),
        "terminal": run.get("terminal"), "agent_reason": run.get("outcome_reason"),
        "guard_actions": sorted({f"{e['guard']}:{e['decision']}" for e in run.get("guard_events", []) if e.get("decision") != "allow"}),
    }, sort_keys=True) + "\n"


def itemize_notes_with_agent(notes: dict[str, Note], provider: ToolUseProvider, categories: list[dict], cache_dir: Path,
                             budget: Budget, concurrency: int, telemetry: Path, traces: Path | None = None,
                             progress: Callable[[int, int, Decimal], None] | None = None,
                             tolerance: Decimal = Decimal("0.01")) -> dict[str, NoteResult]:
    """One agent run per distinct note, guards on. Results, telemetry and traces are sorted by fingerprint.

    `progress(done, total, spent)` is told after each note, and a failure inside it cannot stop the run.
    """
    if concurrency < 1:
        raise ContractError("runtime.concurrency must be at least 1")
    spec = provider.spec
    codes = {category["code"] for category in categories}
    folder = Path(cache_dir) / CACHE_FOLDER / spec.name
    counted = threading.Lock()
    finished_notes = 0

    def work(note: Note) -> tuple[NoteResult, dict]:
        nonlocal finished_notes
        path = folder / f"{cache_key(spec, categories, note, tolerance)}.json"
        run = _stored(path)
        cached = run is not None
        if run is None:
            if not budget.can_start():
                run = AgentResult(note.note_id, PROFILE.name, spec.name, outcome_reason="budget_exhausted").as_dict()
            else:
                run = run_agent(AgentInput(note.note_id, note.text, note.disputed), provider, categories, PROFILE, budget,
                                tolerance).as_dict()
                if run["outcome_reason"] not in _NOT_STORED:
                    _write_atomic(path, json.dumps(run, sort_keys=True))
        result = to_note_result(note, run, codes, spec.name, cached)
        with counted:
            finished_notes += 1
            done_so_far = finished_notes
        if progress is not None:
            try:
                progress(done_so_far, len(notes), budget.spent_usd)
            except Exception:  # only a display, so it must not be able to break a run
                pass
        return result, run

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(work, notes[key]) for key in sorted(notes)]
        try:
            finished, _ = wait(futures, return_when=FIRST_EXCEPTION)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    for future in finished:
        future.result()  # raises the failure that ended the wait
    done = [future.result() for future in futures]
    _write_atomic(Path(telemetry), "".join(_telemetry_line(result, run) for result, run in done))
    if traces is not None:
        _write_atomic(Path(traces), "".join(json.dumps({"fingerprint": result.fingerprint, "cached": result.cached, **run},
                                                       sort_keys=True) + "\n" for result, run in done))
    return {result.fingerprint: result for result, _ in done}


def per_note_usd(spec: ModelSpec, tokens: dict) -> Decimal:
    """What one note costs on `spec`, from measured mean tokens per note (uncached input, output, cache reads, cache writes)."""
    return (Decimal(str(tokens.get("input", 0))) * spec.input_usd_per_mtok
            + Decimal(str(tokens.get("output", 0))) * spec.output_usd_per_mtok
            + Decimal(str(tokens.get("cache_read", 0))) * spec.cache_read_usd_per_mtok
            + Decimal(str(tokens.get("cache_write", 0))) * spec.cache_write_usd_per_mtok) / Decimal(1_000_000)
