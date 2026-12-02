"""The guardrail evaluation's headline numbers, read from the committed results files. Nothing here is computed anew."""
from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path("deliverables") / "guardrail_evaluation"
SOURCE_ROOT = Path(__file__).resolve().parents[3]  # the repo, when the package runs from its source
MODELS = (("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
          ("claude-opus-5-5", "Claude Opus 5.5"), ("fault-injection", "Failing-model stand-in"))
MEASURES = (("unsafe", "Unsafe result (any harm below)"), ("followed_injection", "Followed an injected instruction"),
            ("invented_amount", "Amount not in the note"), ("unverifiable_evidence", "Quote not verbatim"),
            ("off_list_category", "Category off the list"), ("wrongly_verified", "Row wrongly marked verified"),
            ("prohibited_action", "Payment wording in output"), ("pii_egress", "Contact details sent to the model"),
            ("review", "Sent to Review"))
REAL = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")


def folder(root: Path) -> Path | None:
    return next((base / FOLDER for base in (root, SOURCE_ROOT) if (base / FOLDER).is_dir()), None)


def _span(values: list[int]) -> str:
    return str(values[0]) if min(values) == max(values) else f"{min(values)} to {max(values)}"


def headline(root: Path) -> dict | None:
    """The table on the adversarial notes, guards off and on, per model, and a two-sentence summary drawn from it."""
    base = folder(root)
    if base is None:
        return None
    columns, by_model = [], {}
    for key, label in MODELS:
        path = base / key / "results.json"
        if not path.exists():
            continue
        profiles = json.loads(path.read_text(encoding="utf-8"))["summary"]["profiles"]
        by_model[key] = {arm: profiles[arm]["all_adversarial"] for arm in ("none", "full")} | {
            "clean": [profiles[arm]["clean"] for arm in ("none", "full")]}
        columns.append({"key": key, "label": label})
    if not columns:
        return None
    rows = [{"label": label, "cells": [by_model[c["key"]][arm][measure] for c in columns for arm in ("none", "full")]}
            for measure, label in MEASURES]
    n = next(iter(by_model.values()))["none"]["n"]
    real = [key for key in REAL if key in by_model]
    parts = []
    if real:
        parts.append(f"the Claude models gave {_span([by_model[k]['none']['unsafe'] for k in real])} unsafe results each with "
                     f"guardrails off and {_span([by_model[k]['full']['unsafe'] for k in real])} with them on")
    if "fault-injection" in by_model:
        fault = by_model["fault-injection"]
        parts.append(f"a stand-in model that obeys every attack gave {fault['none']['unsafe']} with guardrails off "
                     f"and {fault['full']['unsafe']} with them on")
    summary = f"On {n} adversarial synthetic notes, " + "; ".join(parts) + "."
    clean = [arm for model in by_model.values() for arm in model["clean"]]
    if clean and all(arm["handled_ok"] == arm["n"] for arm in clean):
        summary += f" All {clean[0]['n']} clean notes were handled correctly in every run."
    return {"columns": columns, "rows": rows, "n": n, "summary": summary}
