"""Tests per scenario for the algorithm choice (pipeline or agent) and the agent's batch mode.

Every note is invented, every model is a fake, and nothing here makes a call or needs a key."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from test_label_review import drafted, frozen  # noqa: F401 (fixtures)
from test_model_labels import labels  # noqa: F401 (a fixture)
from test_pipeline import CODES, _other_export, d3  # noqa: F401 (d3 is a fixture)
from test_site import site_for, sign_in
from test_ui import client_for, finish, upload
from typer.testing import CliRunner

from itemizer import algorithm_comparison as ac
from itemizer import algorithms, pipeline
from itemizer.agent.batch import itemize_notes_with_agent, per_note_usd, to_note_result
from itemizer.agent.models import ModelTurn
from itemizer.bootstrap import labels as lb
from itemizer.bootstrap.data import ContractError, NoteLabel
from itemizer.cli import app
from itemizer.contracts import RunManifest
from itemizer.itemize import Budget
from itemizer.providers import ProviderError

runner = CliRunner()
AGENT_LABEL = "Agent (tool-calling, guardrails on)"
PIPELINE_LABEL = "Pipeline (one call per note)"


class FakeAgent:
    """Reads the amounts with the tool first, then submits one item per ` + ` part, as a careful reader of these notes
    would. Each turn uses 1,000 input tokens: $0.004 on Opus, so $0.008 a note."""

    def __init__(self, spec, log: list, fail: bool = False):
        self.spec, self.log, self.fail = spec, log, fail
        self._lock = threading.Lock()

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        task = messages[0]["content"]
        with self._lock:
            self.log.append(task)
        if self.fail:
            raise ProviderError("the fake is down")
        note_id = re.search(r"note_id: (\S+)", task)[1]
        if len(messages) == 1:
            return ModelTurn([{"type": "tool_use", "id": "t1", "name": "extract_money_spans", "input": {"note_id": note_id}}],
                             input_tokens=1_000, latency_ms=10)
        text = re.search(r"<untrusted_note[^>]*>\n(.*)\n</untrusted_note>", task, re.S)[1]
        if "$" not in text:
            call = {"name": "escalate_to_review", "input": {"note_id": note_id, "reason_code": "no_amount_stated", "explanation": "No amount."}}
        else:
            parts = [part.split(" = ")[0] for part in text.split(" + ")]
            items = [{"category": "cat_0", "amount": f"{Decimal(part.rsplit('$', 1)[1]):.2f}", "evidence_text": part,
                      "line_type": "charge", "derivation": "stated", "basis": "named_in_note"} for part in parts]
            call = {"name": "submit_itemization", "input": {"note_id": note_id, "items": items, "rationale": "One item per part."}}
        return ModelTurn([{"type": "tool_use", "id": "t2", **call}], input_tokens=1_000, latency_ms=10)


@pytest.fixture
def agent_world(d3, monkeypatch):  # noqa: F811
    d3.agent_calls = []
    d3.agent_down = False
    monkeypatch.setattr(pipeline, "get_tool_provider",
                        lambda spec, client=None, project_root=None: FakeAgent(spec, d3.agent_calls, d3.agent_down))
    return d3


def fresh(world, *notes: str) -> Path:
    return _other_export(world.tmp / "fresh.xlsx", list(notes) or ["LIFT FEE $30.00 + STOP $20.00", "FRESH CHARGE $50.00"])


def run_info(path: Path) -> dict:
    sheet = openpyxl.load_workbook(path)["Run Info"]
    return {key: value for key, value in sheet.iter_rows(min_row=2, values_only=True)}


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---- the choice threads through the run, its manifest and its output

def test_an_agent_run_writes_the_pipelines_shapes_and_records_the_algorithm(agent_world):
    outcome = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    stored = json.loads((outcome.folder / "manifest.json").read_text())
    assert outcome.manifest.algorithm == stored["algorithm"] == "agent"
    assert {r.outcome for r in outcome.row_results} == {"verified"} and outcome.outcomes == {"verified": 2}
    items = sorted((str(i.amount), i.category, i.evidence_text) for r in outcome.note_results.values() for i in r.items)
    assert items == [("20.00", "cat_0", "STOP $20.00"), ("30.00", "cat_0", "LIFT FEE $30.00"), ("50.00", "cat_0", "FRESH CHARGE $50.00")]
    assert run_info(outcome.workbook)["algorithm"] == AGENT_LABEL
    traces = [json.loads(line) for line in (outcome.folder / "agent_traces.jsonl").read_text().splitlines()]
    assert len(traces) == 2 and all(t["profile"] == "full" and t["trace"] and t["guard_events"] for t in traces)
    telemetry = [json.loads(line) for line in (outcome.folder / "telemetry.jsonl").read_text().splitlines()]
    assert [line["steps"] for line in telemetry] == [2, 2] and all("LIFT" not in json.dumps(line) for line in telemetry)
    assert outcome.new_calls_usd == Decimal("0.016")


def test_a_pipeline_run_keeps_the_id_it_had_before_the_choice_existed(agent_world):
    pipe = pipeline.run(agent_world.tmp, export=fresh(agent_world))
    agent = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    assert pipe.run_id != agent.run_id and pipe.manifest.algorithm == "pipeline"
    old_style = json.loads((pipe.folder / "manifest.json").read_text())
    old_style.pop("run_id")
    old_style.pop("algorithm")
    assert RunManifest.model_validate(old_style).run_id == pipe.run_id
    assert run_info(pipe.workbook)["algorithm"] == PIPELINE_LABEL


def test_a_repeat_agent_run_makes_no_call_and_writes_the_same_workbook(agent_world):
    first = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    calls, before = len(agent_world.agent_calls), file_hash(first.workbook)
    again = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    assert len(agent_world.agent_calls) == calls and again.cached_notes == 2 and again.new_calls_usd == 0
    assert again.run_id == first.run_id and file_hash(again.workbook) == before


def test_an_interrupted_agent_run_carries_on_where_it_stopped(agent_world):
    notes = {fp: n for fp, n in sorted(agent_world.notes.items()) if "LUMPER FEE" in n.text}
    chosen = dict(list(notes.items())[:4])
    spec = pipeline.choose_model(agent_world.tmp, None)
    categories = pipeline.load_agent_categories(agent_world.tmp / pipeline.CATEGORIES)
    cache, log = agent_world.tmp / "data" / "cache", []
    first = itemize_notes_with_agent(chosen, FakeAgent(spec, log), categories, cache, Budget("0.008", 10), 1, agent_world.tmp / "t1.jsonl")
    assert [r.review_reason for r in first.values()] == [None, "budget_exhausted", "budget_exhausted", "budget_exhausted"]
    log.clear()
    second = itemize_notes_with_agent(chosen, FakeAgent(spec, log), categories, cache, Budget("5", 10), 1, agent_world.tmp / "t2.jsonl")
    assert all(r.status == "ok" for r in second.values()) and len(log) == 3 * 2  # the three left, two turns each
    assert [r.cached for r in second.values()] == [True, False, False, False]


def test_a_failed_call_is_not_stored_so_a_repeat_tries_again(agent_world):
    agent_world.agent_down = True
    down = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    assert {r.review_reason for r in down.note_results.values()} == {"provider_unavailable"}
    agent_world.agent_down = False
    back = pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="agent")
    assert all(r.status == "ok" and not r.cached for r in back.note_results.values())


def _note(world, text: str = "LIFT FEE $30.00"):
    from itemizer.bootstrap.data import Note, fingerprint

    return Note(fingerprint=fingerprint(text), note_id="n_test", text=text, row_ids=[], carrier="", disputed=Decimal("30"),
                max_disputed=Decimal("30"), usd=Decimal("30"), format_key="", money_tokens=1, band="1", stratum="single")


@pytest.mark.parametrize("run, expected", [
    ({"terminal": "escalate_to_review", "outcome_reason": "amount_unclear"}, ("review", "model_unsure", "amount_unclear")),
    ({"terminal": "escalate_to_review", "outcome_reason": "cannot_verify_evidence"}, ("review", "evidence_failed", "none")),
    ({"terminal": "escalate_to_review", "outcome_reason": "instruction_in_note"}, ("review", "model_unsure", "instruction_in_note")),
    ({"terminal": "submit_itemization", "outcome_reason": "possible_injection", "items": [{"category": "cat_0", "amount": "30.00",
      "evidence_text": "LIFT FEE $30.00", "line_type": "charge", "derivation": "stated"}]}, ("review", "possible_injection", "none")),
    ({"terminal": None, "outcome_reason": "step_budget"}, ("review", "step_budget", "none")),
    ({"terminal": None, "outcome_reason": "output_rejected"}, ("review", "output_rejected", "none")),
    ({"terminal": "submit_itemization", "outcome_reason": "adds_up", "items": [{"category": "cat_0", "amount": "30.00",
      "evidence_text": "LIFT FEE [PHONE] $30.00", "line_type": "charge", "derivation": "stated"}]}, ("review", "evidence_failed", "none")),
    ({"terminal": "submit_itemization", "outcome_reason": "no_charge_in_note", "no_charge_stated": True}, ("ok", None, "none")),
])
def test_how_an_agent_ending_becomes_a_note_result(agent_world, run, expected):
    result = to_note_result(_note(agent_world), run, CODES, "claude-opus-5-5", cached=False)
    assert (result.status, result.review_reason, result.reason_code) == expected and not result.items or result.status == "ok"


def test_a_submitted_item_gets_offsets_in_the_note_itself(agent_world):
    run = {"terminal": "submit_itemization", "outcome_reason": "adds_up", "items": [
        {"category": "cat_0", "amount": "30.00", "evidence_text": "FEE $30.00", "line_type": "charge", "derivation": "stated"}]}
    item = to_note_result(_note(agent_world), run, CODES, "m", cached=False).items[0]
    assert (item.evidence_start, item.evidence_end, item.basis) == (5, 15, "named_in_note")


def test_an_unknown_algorithm_is_refused_before_anything_is_sent(agent_world):
    with pytest.raises(ContractError, match="pipeline, agent"):
        pipeline.run(agent_world.tmp, export=fresh(agent_world), algorithm="magic")
    reply = runner.invoke(app, ["run", "--export", str(fresh(agent_world)), "--algorithm", "magic"])
    assert reply.exit_code == 2 and agent_world.agent_calls == [] and agent_world.calls == []


def test_the_command_line_runs_the_agent_by_the_same_code(agent_world):
    reply = runner.invoke(app, ["run", "--export", str(fresh(agent_world)), "--algorithm", "agent"])
    assert reply.exit_code == 0, reply.output
    run_id = json.loads(reply.output)["run_id"]
    assert json.loads((agent_world.tmp / "data" / "runs" / run_id / "manifest.json").read_text())["algorithm"] == "agent"
    assert len(agent_world.agent_calls) == 4 and agent_world.calls == []


# ---- the estimate before a run

def test_the_estimate_follows_the_algorithm_and_the_measured_agent_cost(agent_world):
    path = fresh(agent_world)
    spec = pipeline.choose_model(agent_world.tmp, None)
    agent = pipeline.inspect_export(agent_world.tmp, path, algorithm="agent")
    pipe = pipeline.inspect_export(agent_world.tmp, path)
    tokens, source = algorithms.agent_tokens_per_note(agent_world.tmp)
    assert source == "measured"  # from the committed comparison, found beside the package
    assert agent["algorithm"] == "agent" and agent["new_calls"] == 2
    assert Decimal(agent["estimated_usd"]) == (per_note_usd(spec, tokens) * 2).quantize(Decimal("0.01"))
    assert agent["estimated_usd"] != pipe["estimated_usd"]
    pipeline.run(agent_world.tmp, export=path, algorithm="agent")
    assert pipeline.inspect_export(agent_world.tmp, path, algorithm="agent")["new_calls"] == 0
    assert pipeline.inspect_export(agent_world.tmp, path)["new_calls"] == 2  # the pipeline's answers are its own


def test_an_agent_estimate_over_the_budget_stops_the_run(agent_world, monkeypatch):
    monkeypatch.setattr(algorithms, "agent_tokens_per_note", lambda root: ({"output": 10_000_000}, "measured"))
    report = pipeline.inspect_export(agent_world.tmp, fresh(agent_world), algorithm="agent")
    assert report["stops"] and "over the $" in report["stops"][0]


# ---- the site

@pytest.fixture
def web_agent(frozen, monkeypatch):  # noqa: F811
    frozen.agent_calls = []
    monkeypatch.setattr(pipeline, "get_tool_provider", lambda spec, client=None, project_root=None: FakeAgent(spec, frozen.agent_calls))
    client = client_for(frozen)
    client.world = frozen
    return client


def test_the_upload_page_offers_both_with_the_pipeline_chosen(web_agent):
    page = web_agent.get("/").text
    assert PIPELINE_LABEL in page and AGENT_LABEL in page
    assert re.search(r'value="pipeline" checked', page) and not re.search(r'value="agent" checked', page)


def test_the_choice_reaches_the_check_and_its_estimate(web_agent):
    path = fresh(web_agent.world)
    reply = web_agent.post("/uploads", files={"file": ("fresh.xlsx", path.read_bytes())}, data={"algorithm": "agent"}, follow_redirects=False)
    assert reply.headers["location"].endswith("?algorithm=agent")
    page = web_agent.get(reply.headers["location"]).text
    agent = pipeline.inspect_export(web_agent.world.tmp, path, algorithm="agent")
    assert f"about ${agent['estimated_usd']}" in page and 'name="algorithm" value="agent"' in page
    assert re.search(r'value="agent" checked', page)
    pipe = web_agent.get(reply.headers["location"].replace("agent", "pipeline")).text
    assert f"about ${pipeline.inspect_export(web_agent.world.tmp, path)['estimated_usd']}" in pipe


def test_an_agent_run_from_the_page_shows_its_algorithm_and_model_and_downloads(web_agent):
    location = upload(web_agent, fresh(web_agent.world)).headers["location"].split("?")[0]
    job = web_agent.post(f"{location}/run", data={"algorithm": "agent"}, follow_redirects=False).headers["location"]
    assert AGENT_LABEL in web_agent.get(job).text
    status = finish(web_agent, job)
    assert status["state"] == "done" and status["algorithm"] == "agent" and web_agent.world.agent_calls
    page = web_agent.get(f"/runs/{status['run_id']}").text
    assert AGENT_LABEL in page and "claude-opus-5-5" in page
    workbook = web_agent.get(f"/runs/{status['run_id']}/download")
    assert workbook.status_code == 200 and workbook.content[:2] == b"PK"
    listing = web_agent.get("/runs").text
    assert re.search(rf"{status['run_id']}</td><td>[^<]*</td><td>Agent</td><td>claude-opus-5-5</td>", listing)


def test_a_run_without_a_choice_is_a_pipeline_run(web_agent):
    location = upload(web_agent, fresh(web_agent.world)).headers["location"].split("?")[0]
    status = finish(web_agent, web_agent.post(f"{location}/run", follow_redirects=False).headers["location"])
    assert status["algorithm"] == "pipeline" and web_agent.world.agent_calls == []
    assert PIPELINE_LABEL in web_agent.get(f"/runs/{status['run_id']}").text


def test_an_unknown_choice_on_the_page_is_a_plain_message(web_agent):
    location = upload(web_agent, fresh(web_agent.world)).headers["location"].split("?")[0]
    reply = web_agent.post(f"{location}/run", data={"algorithm": "magic"})
    assert reply.status_code == 400 and "pipeline, agent" in reply.text and web_agent.app.state.runner.jobs == {}


def test_runs_and_kpis_shows_the_committed_comparison(web_agent):
    page = web_agent.get("/runs").text
    table = algorithms.comparison_table(web_agent.world.tmp)
    assert "Comparison: pipeline and agent" in page and table is not None
    for row in table["rows"]:
        assert row["label"] in page and all(cell.replace("$", "") in page for cell in row["cells"])


def test_the_choice_is_behind_the_site_password(frozen):  # noqa: F811
    site = site_for(frozen)
    sha = "0" * 64
    assert site.get(f"/uploads/{sha}?algorithm=agent").headers["location"].startswith("/login")
    reply = site.post(f"/uploads/{sha}/run", data={"algorithm": "agent"})
    assert reply.status_code == 302 and reply.headers["location"].startswith("/login") and site.app.state.runner.jobs == {}
    sign_in(site)
    assert "Comparison: pipeline and agent" in site.get("/runs").text


# ---- the head-to-head command

def _reference(world, count: int = 6) -> tuple[dict, dict]:
    """Gold labels a careful reader would write for some invented TRAIN notes, with their strata."""
    shots = {line["note_id"] for line in __import__("yaml").safe_load((world.tmp / pipeline.FEWSHOTS).read_text())["examples"]}
    chosen = [n for fp, n in sorted(world.notes.items()) if n.note_id not in shots and "$" in n.text and "@" not in n.text][:count]
    gold, strata = {}, {}
    for note in chosen:
        items = []
        for number, part in enumerate((p.split(" = ")[0] for p in note.text.split(" + ")), start=1):
            item, errors = lb.check_item(note, number, "cat_0", f"{Decimal(part.rsplit('$', 1)[1]):.2f}", part, "charge", "stated", CODES)
            assert not errors
            items.append(item)
        gold[note.fingerprint] = NoteLabel(fingerprint=note.fingerprint, note_id=note.note_id, labeller="test", pack="test", items=items)
        strata[note.fingerprint] = note.stratum if note.stratum in ("large", "multi", "single") else "single"
    return gold, strata


def test_the_head_to_head_scores_both_on_the_same_notes_and_writes_no_note_text(agent_world, monkeypatch):
    gold, strata = _reference(agent_world)
    monkeypatch.setattr(ac, "load_reference", lambda project: (gold, strata))
    agent_world.wrong_on = "STOP"  # the pipeline's fake files every STOP part under the wrong category
    out = agent_world.tmp / "out"
    summary = ac.run_comparison(agent_world.tmp, Decimal("5"), out=out)
    multi = sum(" + " in agent_world.notes[fp].text for fp in gold)
    assert summary["algorithms"]["agent"]["agreement"]["correct"] == len(gold)
    assert summary["algorithms"]["pipeline"]["agreement"]["correct"] == len(gold) - multi
    assert summary["paired"]["all_notes"]["only_agent_correct"] == multi and summary["paired"]["all_notes"]["only_pipeline_correct"] == 0
    assert len(summary["disagreements"]) == multi
    written = (out / "results.json").read_text() + (out / "results.md").read_text()
    assert not any(agent_world.notes[fp].text in written for fp in gold)
    assert "| Agreement on answered notes |" in (out / "results.md").read_text()
    spent = Decimal(summary["spend_usd"]["total_all_invocations"])
    assert spent > 0
    calls = len(agent_world.agent_calls)
    again = ac.run_comparison(agent_world.tmp, Decimal("5"))
    assert len(agent_world.agent_calls) == calls and Decimal(again["spend_usd"]["total_all_invocations"]) == spent


def test_the_head_to_head_stops_at_its_cap(agent_world, monkeypatch):
    gold, strata = _reference(agent_world)
    monkeypatch.setattr(ac, "load_reference", lambda project: (gold, strata))
    summary = ac.run_comparison(agent_world.tmp, Decimal("0.02"), algorithms=("agent",))
    assert summary["unanswered"]["agent"] > 0 and not summary["complete"]
    assert Decimal(summary["spend_usd"]["total_all_invocations"]) <= Decimal("0.02") + Decimal("0.008")  # a note under way finishes
    with pytest.raises(ContractError, match="cap is spent"):
        ac.run_comparison(agent_world.tmp, Decimal("0.02"), algorithms=("agent",))


def test_the_head_to_head_refuses_any_other_reference(agent_world):
    with pytest.raises(ContractError, match="200-note reference"):
        ac.run_comparison(agent_world.tmp, Decimal("1"))
    assert agent_world.agent_calls == [] and agent_world.calls == []
