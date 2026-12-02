"""The two ways to itemize a note, and what the head-to-head on the 200-note reference measured about them.

The measured figures are read from the committed `deliverables/algorithm_comparison/results.json`, which the
`itemizer compare-algorithms` command writes. Nothing here is computed anew, so the page and the cost estimate show
exactly what the comparison measured.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from .bootstrap.data import ContractError
from .contracts import ALGORITHMS

LABELS = {"pipeline": "Pipeline (one call per note)", "agent": "Agent (tool-calling, guardrails on)"}
SHORT = {"pipeline": "Pipeline", "agent": "Agent"}
RESULTS = Path("deliverables") / "algorithm_comparison" / "results.json"
SOURCE_ROOT = Path(__file__).resolve().parents[2]  # the repo, when the package runs from its source
# Used only when the comparison file is missing: the mean tokens per note of the first ten-note agent run on Opus 5.5.
# The comparison's own figures replace these as soon as the file exists.
FALLBACK_AGENT_TOKENS = {"input": 12_000, "output": 2_500, "cache_read": 30_000, "cache_write": 6_000}


def check(algorithm: str | None) -> str:
    """The algorithm's name, or a plain message naming the choices."""
    name = (algorithm or "pipeline").strip().lower()
    if name not in ALGORITHMS:
        raise ContractError(f"the algorithm must be one of {', '.join(ALGORITHMS)}")
    return name


def results_path(root: Path) -> Path | None:
    return next((base / RESULTS for base in (root, SOURCE_ROOT) if (base / RESULTS).is_file()), None)


def load_results(root: Path) -> dict | None:
    path = results_path(root)
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def agent_tokens_per_note(root: Path) -> tuple[dict, str]:
    """Mean tokens one agent run used per note in the comparison, and where the figure comes from."""
    results = load_results(root)
    tokens = ((results or {}).get("algorithms", {}).get("agent", {}) or {}).get("tokens_per_note")
    if isinstance(tokens, dict) and tokens:
        return tokens, "measured"
    return FALLBACK_AGENT_TOKENS, "fallback"


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def comparison_table(root: Path) -> dict | None:
    """The head-to-head as rows for a page: one column per algorithm. None when the results file is missing."""
    results = load_results(root)
    if not results or "algorithms" not in results:
        return None
    present = [name for name in ALGORITHMS if name in results["algorithms"]]
    if not present:
        return None
    by = results["algorithms"]

    def cells(fn) -> list[str]:
        return [fn(by[name]) for name in present]

    rows = [
        ("Agreement on answered notes", cells(lambda a: f"{a['agreement']['correct']}/{a['agreement']['answered']} = "
                                                    f"{_pct(a['agreement']['rate'])}")),
        ("95% interval (Wilson)", cells(lambda a: f"{_pct(a['agreement']['wilson_low'])} to {_pct(a['agreement']['wilson_high'])}")),
        ("Strict yield (abstentions count as wrong)", cells(lambda a: f"{a['agreement']['correct']}/{a['notes']} = "
                                                                      f"{_pct(a['strict_yield'])}")),
        ("Notes sent to Review", cells(lambda a: f"{a['review_notes']}/{a['notes']}")),
        ("Rows verified", cells(lambda a: _pct(a['rows_verified_share']))),
        ("Cost per note", cells(lambda a: f"${Decimal(a['cost_per_note_usd']):.4f}")),
        ("Mean model time per note", cells(lambda a: f"{a['mean_latency_seconds']:.1f} s")),
    ]
    if "agent" in present:
        rows.append(("Mean steps / tool calls per note",
                     cells(lambda a: f"{a['mean_steps']:.1f} / {a['mean_tool_calls']:.1f}" if "mean_steps" in a else "1 call")))
    paired = results.get("paired", {})
    return {"columns": [SHORT[name] for name in present], "rows": [{"label": label, "cells": c} for label, c in rows],
            "notes": results.get("notes"), "model": results.get("model"), "paired": paired,
            "complete": results.get("complete", False)}
