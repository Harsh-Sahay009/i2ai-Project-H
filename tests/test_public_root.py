"""The synthetic sample export and the synthetic project folder the public site runs from. Every model is a fake."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from itemizer import pipeline, public_root
from itemizer.agent.synth import load_set
from itemizer.bootstrap import split as sp
from itemizer.bootstrap.data import ContractError, group_notes, load_config, load_export
from itemizer.cli import app as cli_app
from itemizer.providers import Completion
from itemizer.ui import app as ui_app

ROOT = Path(__file__).resolve().parents[1]
CASES = load_set(ROOT / "synthetic" / "adversarial_v1.json")
ORIGIN = "http://127.0.0.1:8000"
runner = CliRunner()


def test_the_committed_sample_is_what_the_generator_writes(tmp_path):
    written = public_root.write_sample_json(tmp_path / "sample.json", CASES)
    assert written.read_bytes() == (ROOT / public_root.SAMPLE_JSON).read_bytes()
    sample = json.loads(written.read_text(encoding="utf-8"))
    assert sample["client_data_used"] is False and {row["Descritipion"] for row in sample["rows"]} <= {c["text"] for c in CASES}


def test_the_sample_workbook_has_the_same_bytes_every_time_and_reads_as_an_export(tmp_path):
    first = public_root.write_sample_workbook(tmp_path / "a.xlsx").read_bytes()
    time.sleep(1.1)  # past a second, which is what a workbook's timestamps record
    assert public_root.write_sample_workbook(tmp_path / "b.xlsx").read_bytes() == first
    rows, _ = load_export(tmp_path / "a.xlsx")
    notes = group_notes(rows, load_config(ROOT / pipeline.CONFIG).large_dispute_usd)
    assert len(rows) == 17 and len(notes) == len(public_root.SAMPLE_CASES)
    assert sum("repeated_invoice" in row.flags for row in rows) == sum(public_root.REPEATS.values())
    assert sp.scan(notes)["notes_flagged"] == 0  # a flagged export is never sent to a model


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    target = tmp_path_factory.mktemp("public")
    summary = public_root.build(target, ROOT)
    return target, summary


def test_the_public_folder_holds_a_synthetic_dataset_with_a_split(folder):
    target, summary = folder
    assert summary["sets"]["TEST"] == 200 and summary["sample_notes"] == len(public_root.SAMPLE_CASES)
    settings = (target / "config" / "bootstrap.yaml").read_text(encoding="utf-8")
    assert public_root.MARKER in settings and "AutoPay" not in settings
    project = pipeline.load_project(target)  # the same checks the site and `itemizer run` make
    assert project.categories() and len(project.notes) == summary["dataset_notes"]
    assert not list(target.glob("*.xlsx"))[0].name.startswith("AutoPay")


def test_building_again_keeps_the_runs_and_gives_the_same_split(folder):
    target, _ = folder
    split = (target / "data" / "bootstrap" / "split_manifest.json").read_bytes()
    (target / "data" / "runs" / "run_kept").mkdir(parents=True)
    public_root.build(target, ROOT)
    assert (target / "data" / "runs" / "run_kept").is_dir()
    assert (target / "data" / "bootstrap" / "split_manifest.json").read_bytes() == split
    (target / "data" / "runs" / "run_kept").rmdir()


def test_a_folder_holding_another_project_is_refused(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "bootstrap.yaml").write_text("data:\n  source_file: export.xlsx\n", encoding="utf-8")
    with pytest.raises(ContractError, match="not synthetic"):
        public_root.build(tmp_path, ROOT)
    with pytest.raises(ContractError, match="another folder"):
        public_root.build(ROOT, ROOT)


class GoldModel:
    """Answers with the synthetic set's gold items, as a careful model would."""

    def __init__(self, spec):
        self.spec = spec
        self.gold = {case["text"]: case["gold"]["items"] for case in CASES}

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        text = re.search(r"<untrusted_note>\n(.*)\n</untrusted_note>", user, re.S)[1]
        items = [{k: item[k] for k in ("category", "amount", "evidence_text", "line_type", "derivation")} | {"basis": "named_in_note"}
                 for item in self.gold.get(text, [])]
        answer = {"items": items, "no_charge_stated": False, "unsure": not items, "reason_code": "none" if items else "ambiguous"}
        return Completion(text=json.dumps(answer), input_tokens=1_000, output_tokens=0, latency_ms=10)


def test_the_site_on_the_public_folder_runs_the_sample_and_lists_only_its_runs(folder, monkeypatch):
    target, _ = folder
    monkeypatch.setattr(pipeline, "get_provider", lambda spec, client=None, project_root=None: GoldModel(spec))
    client = TestClient(ui_app.create_app(target, agent=False), base_url=ORIGIN, headers={"origin": ORIGIN})
    assert "Every note on this site is synthetic" in client.get("/about").text
    home = client.get("/")
    assert "Use the sample export" in home.text and "No runs yet" in home.text
    assert client.get("/sample_export.xlsx").content == (target / public_root.SAMPLE_XLSX).read_bytes()

    precheck = client.post("/uploads/sample", data={"algorithm": "pipeline"})
    assert precheck.status_code == 200 and "sample_export.xlsx (synthetic)" in precheck.text
    location = str(precheck.url).replace(ORIGIN, "")
    started = client.post(f"{location}/run", data={"algorithm": "pipeline"}, follow_redirects=False)
    job_url = started.headers["location"]
    for _ in range(600):
        status = client.get(f"{job_url}/status").json()
        if status["state"] != "running":
            break
        time.sleep(0.05)
    assert status["state"] == "done", status
    runs = client.get("/runs").text
    assert "sample_export.xlsx (synthetic)" in runs and runs.count("/runs/run_") == 1
    assert "verified" in runs


def test_the_command_serves_another_folder_and_refuses_one_that_is_not_a_project(folder, tmp_path, monkeypatch):
    import uvicorn

    target, _ = folder
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: seen.update(options))
    result = runner.invoke(cli_app, ["ui", "--port", "8932", "--root", str(target)])
    assert result.exit_code == 0, result.stderr
    assert str(target.resolve()) in result.stdout and seen["port"] == 8932
    assert runner.invoke(cli_app, ["ui", "--port", "8933", "--root", str(tmp_path)]).exit_code == 2
