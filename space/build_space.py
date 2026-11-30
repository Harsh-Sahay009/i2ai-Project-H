"""Assemble a self-contained Hugging Face Space folder from this repo: `python space/build_space.py <target-folder>`.

It copies only what the app needs: the app, the `itemizer` source, the agent prompt, the category list without its
note fingerprints, the model registry (key names, never keys), the synthetic set, the recorded Haiku turns and a small
summary of each evaluation. It copies no client data, because the repo holds none, and it refuses spreadsheets or a
`.env` in the target.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
EVAL = REPO / "deliverables" / "guardrail_evaluation"


def build(target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name in ("app.py", "requirements.txt", "README.md"):
        shutil.copy2(REPO / "space" / name, target / name)
    shutil.rmtree(target / "src", ignore_errors=True)
    shutil.copytree(REPO / "src" / "itemizer", target / "src" / "itemizer",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for relative in ("prompts/agent_v1.md", "config/models.yaml", "synthetic/adversarial_v1.json"):
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / relative, target / relative)
    raw = yaml.safe_load((REPO / "taxonomy" / "categories.yaml").read_text(encoding="utf-8"))
    stripped = {"version": raw["version"], "categories": [
        {key: category.get(key) for key in ("code", "name", "definition", "includes", "excludes")} for category in raw["categories"]]}
    (target / "taxonomy").mkdir(exist_ok=True)
    (target / "taxonomy" / "categories.yaml").write_text(yaml.safe_dump(stripped, sort_keys=False, allow_unicode=True), encoding="utf-8")
    shutil.copy2(EVAL / "replay_claude-haiku-5-5.json", target / "replay_claude-haiku-5-5.json")
    for results in EVAL.glob("*/results.json"):
        summary = json.loads(results.read_text(encoding="utf-8"))["summary"]
        out = target / "eval_summary" / results.parent.name / "summary.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    forbidden = [p for p in target.rglob("*") if p.suffix.lower() in (".xlsx", ".xls", ".csv", ".parquet") or p.name.startswith(".env")]
    if forbidden:
        raise SystemExit(f"refusing to build: {len(forbidden)} data or secret file(s) in the target")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python space/build_space.py <target-folder>")
    print(f"Space bundle written to {build(Path(sys.argv[1]).resolve())}")
