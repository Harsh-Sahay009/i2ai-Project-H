"""A fresh install: only the files Git carries, so no dataset and no data folder. Any workbook, under any name, runs in
both modes, on the command line and on the page. Only the team's accuracy evaluation needs the dataset."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from test_pipeline import _other_export
from test_ui import client_for, finish, upload

from itemizer import pipeline
from itemizer.agent.models import ModelTurn
from itemizer.bootstrap.data import ContractError
from itemizer.providers import Completion

ROOT = Path(__file__).resolve().parents[1]
CATEGORY = "tailgate_delivery"  # a code from the committed category list
NOTES = ["TAILGATE DELIVERY $50.00", "LIFTGATE $30.00 + TAILGATE DELIVERY $20.00"]  # each row disputes $50.00


class Reader:
    """The pipeline's model: one item per ` + ` part, under a committed category."""

    def __init__(self, spec, log: list):
        self.spec, self.log, self._lock = spec, log, threading.Lock()

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        with self._lock:
            self.log.append(SimpleNamespace(system=system, user=user))
        text = re.search(r"<untrusted_note>\n(.*)\n</untrusted_note>", user, re.S)[1]
        items = [{"category": CATEGORY, "amount": f"{Decimal(part.rsplit('$', 1)[1]):.2f}", "evidence_text": part,
                  "line_type": "charge", "derivation": "stated", "basis": "named_in_note"} for part in text.split(" + ")]
        return Completion(text=json.dumps({"items": items, "no_charge_stated": False, "unsure": False,
                                                          "reason_code": "none"}), input_tokens=1_000, output_tokens=0, latency_ms=10)


class Agent:
    """The agent's model: reads the amounts with the tool, then submits one item per ` + ` part."""

    def __init__(self, spec, log: list):
        self.spec, self.log, self._lock = spec, log, threading.Lock()

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        task = messages[0]["content"]
        with self._lock:
            self.log.append(task)
        note_id = re.search(r"note_id: (\S+)", task)[1]
        if len(messages) == 1:
            return ModelTurn([{"type": "tool_use", "id": "t1", "name": "extract_money_spans", "input": {"note_id": note_id}}],
                             input_tokens=1_000, latency_ms=10)
        text = re.search(r"<untrusted_note[^>]*>\n(.*)\n</untrusted_note>", task, re.S)[1]
        items = [{"category": CATEGORY, "amount": f"{Decimal(part.rsplit('$', 1)[1]):.2f}", "evidence_text": part,
                  "line_type": "charge", "derivation": "stated", "basis": "named_in_note"} for part in text.split(" + ")]
        return ModelTurn([{"type": "tool_use", "id": "t2", "name": "submit_itemization",
                           "input": {"note_id": note_id, "items": items, "rationale": "One item per part."}}],
                         input_tokens=1_000, latency_ms=10)


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """The committed files only, laid out as a clone of the repo: no dataset, no data folder, no split, no scan."""
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "config", "prompts", "taxonomy"], capture_output=True,
                             text=True, check=True).stdout.split()
    for name in [*tracked, "prompts/fewshot_standalone_v1.yaml"]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / ".env").write_text("CLAUDE_API_KEY=sk-test-not-a-real-key\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    world = SimpleNamespace(tmp=tmp_path, calls=[], agent_calls=[])
    monkeypatch.setattr(pipeline, "get_provider", lambda spec, client=None, project_root=None: Reader(spec, world.calls))
    monkeypatch.setattr(pipeline, "get_tool_provider", lambda spec, client=None, project_root=None: Agent(spec, world.agent_calls))
    assert not (tmp_path / "data").exists() and not list(tmp_path.glob("*.xlsx"))
    return world


def workbook(world, name: str = "Facturas diciembre (copia).xlsx") -> Path:
    return _other_export(world.tmp / name, NOTES)


def amounts(outcome) -> list[tuple[str, str]]:
    return sorted((str(item.amount), item.category) for result in outcome.note_results.values() for item in result.items)


def test_a_fresh_install_checks_a_workbook_without_the_dataset(fresh):
    for algorithm in ("pipeline", "agent"):
        report = pipeline.inspect_export(fresh.tmp, workbook(fresh), algorithm=algorithm)
        assert report["stops"] == [] and report["rows"] == 2 and report["new_calls"] == 2 and report["full_kpis"] is False


@pytest.mark.parametrize("algorithm", ["pipeline", "agent"])
def test_a_fresh_install_itemizes_any_workbook_in_both_modes(fresh, algorithm):
    outcome = pipeline.run(fresh.tmp, export=workbook(fresh), algorithm=algorithm)
    assert outcome.outcomes == {"verified": 2} and outcome.manifest.algorithm == algorithm
    assert amounts(outcome) == [("20.00", CATEGORY), ("30.00", CATEGORY), ("50.00", CATEGORY)]
    assert outcome.manifest.split_sha256 is None and openpyxl.load_workbook(outcome.workbook)
    assert len(fresh.calls if algorithm == "pipeline" else fresh.agent_calls) >= 2


def test_the_pipeline_on_a_fresh_install_uses_the_synthetic_worked_examples(fresh):
    outcome = pipeline.run(fresh.tmp, export=workbook(fresh))
    assert "TAILGATE AND PURCHASE FEE BALANCE $ 73.03" in fresh.calls[0].system  # an example's own text, in the prompt
    assert outcome.manifest.fewshot_sha256 == pipeline.sha256_file(fresh.tmp / pipeline.STANDALONE_FEWSHOTS)


def test_a_fresh_install_runs_an_upload_on_the_page_in_both_modes(fresh):
    client = client_for(fresh)
    location = upload(client, workbook(fresh)).headers["location"]
    for algorithm in ("pipeline", "agent"):
        check = client.get(f"{location}?algorithm={algorithm}")
        assert check.status_code == 200 and "dataset file not found" not in check.text
        job = client.post(f"{location}/run", data={"algorithm": algorithm}, follow_redirects=False)
        assert job.status_code == 303, job.text
        status = finish(client, job.headers["location"])
        assert status["state"] == "done", status
        run = client.get(f"/runs/{status['run_id']}")
        assert run.status_code == 200


def test_a_fresh_install_runs_a_workbook_on_the_command_line(fresh):
    from typer.testing import CliRunner

    from itemizer.cli import app

    result = CliRunner().invoke(app, ["run", "--export", str(workbook(fresh))])
    assert result.exit_code == 0, result.output


def test_only_the_accuracy_evaluation_asks_for_the_dataset(fresh):
    with pytest.raises(ContractError, match="Only the team's accuracy evaluation needs it"):
        pipeline.load_project(fresh.tmp)
    with pytest.raises(ContractError, match="Only the team's accuracy evaluation needs it"):
        pipeline.run(fresh.tmp)  # no workbook named: the run would be on the dataset


def test_a_fresh_install_keeps_a_confidential_folder_off_external_models(fresh):
    settings = fresh.tmp / pipeline.CONFIG
    settings.write_text(settings.read_text(encoding="utf-8").replace("open_anonymized", "client_confidential"), encoding="utf-8")
    with pytest.raises(ContractError, match="client_confidential"):
        pipeline.run(fresh.tmp, export=workbook(fresh))
    assert fresh.calls == []
