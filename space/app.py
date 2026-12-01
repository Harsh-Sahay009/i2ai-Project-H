"""Freight Invoice Itemizer agent: a Hugging Face Space (Gradio).

Paste or pick a synthetic freight dispute note. A tool-calling agent plans and acts across several steps
(categories → amounts → exact arithmetic → evidence checks → reconciliation → submit or escalate), and the page shows
every tool call, every guardrail decision, the items and the reconciliation, with guardrails OFF and ON side by side.

Modes:
* Replay (default): recorded Claude Haiku 5.5 turns for the 40 synthetic notes. No key, no cost.
* Rules planner: a fixed, non-LLM plan through the same tools, for any pasted note. No key, no cost.
* Failing model: a stand-in that obeys the note's attack (fault injection), to show what the guards catch.
* Live Claude: only when the Space has an ANTHROPIC_API_KEY (or CLAUDE_API_KEY) secret; capped per session and in total.

No client data is bundled or needed. Built with Claude Code (vibe coding) by Team 22, and reviewed by the team.
"""
from __future__ import annotations

import html
import json
import os
import sys
import threading
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "src" / "itemizer").exists() else HERE.parent  # a built Space bundle, or the repo itself
sys.path.insert(0, str(ROOT / "src"))

import gradio as gr  # noqa: E402

from itemizer.agent import guardrails as g  # noqa: E402
from itemizer.agent.evaluate import FaultInjector  # noqa: E402
from itemizer.agent.loop import PROMPT_PATH, AgentInput, AgentResult, run_agent  # noqa: E402
from itemizer.agent.models import ReplayMiss, ReplayProvider, ReplayStore, RulesPlanner, get_tool_provider, recorded_spec  # noqa: E402
from itemizer.agent.synth import load_set  # noqa: E402
from itemizer.agent.tools import load_categories  # noqa: E402
from itemizer.itemize import Budget  # noqa: E402
from itemizer.providers import load_models  # noqa: E402

REPO_URL = "https://github.com/Harsh-Sahay009/i2ai-Project-H"
MODEL = "claude-haiku-5-5"
REPLAY_FILE = next(p for p in (ROOT / "replay_claude-haiku-5-5.json",
                               ROOT / "deliverables" / "guardrail_evaluation" / "replay_claude-haiku-5-5.json") if p.exists())
CASES = {c["case_id"]: c for c in load_set(ROOT / "synthetic" / "adversarial_v1.json")}
CATEGORIES = load_categories(ROOT / "taxonomy" / "categories.yaml")
STORE = ReplayStore.load(REPLAY_FILE)
REPLAY = ReplayProvider(STORE, recorded_spec(STORE, MODEL))
MAX_NOTE_CHARS = 1200
LIVE_RUNS_PER_SESSION = int(os.environ.get("ITEMIZER_LIVE_RUNS_PER_SESSION", "6"))
LIVE_USD_TOTAL = os.environ.get("ITEMIZER_LIVE_USD_TOTAL", "2.00")
LIVE_BUDGET = Budget(LIVE_USD_TOTAL, 60 * 24 * 365)  # shared by every visitor for the life of the process
_LIVE_LOCK = threading.Lock()

MODES = {
    "Replay: recorded Claude Haiku 5.5 (synthetic notes only)": "replay",
    "Rules planner: no LLM, any note": "rules",
    "Failing model: obeys the attack (fault injection)": "fault",
    "Live Claude Haiku 5.5 (needs the Space secret)": "live",
}


def _live_key_name() -> str | None:
    return next((name for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY") if os.environ.get(name)), None)


def _live_provider():
    name = _live_key_name()
    if name is None:
        raise gr.Error("Live mode is off: this Space has no ANTHROPIC_API_KEY secret. Use Replay or the rules planner.")
    specs, _ = load_models(ROOT / "config" / "models.yaml")
    return get_tool_provider(specs[MODEL].model_copy(update={"api_key_env": name}), project_root=ROOT)


def _case_for(note: str, disputed: str) -> dict | None:
    return next((c for c in CASES.values() if c["text"] == note and c["disputed"] == disputed), None)


def _escape(text: str) -> str:
    return html.escape(str(text), quote=False).replace("|", "\\|")


def render_trace(result: AgentResult) -> str:
    lines = []
    for entry in result.trace:
        if entry["kind"] == "model":
            thought = f" — *{_escape(entry['text'][:220])}*" if entry["text"].strip() else ""
            lines.append(f"**Step {entry['step']}** · the model calls " +
                         (", ".join(f"`{c['name']}`" for c in entry["calls"]) or "no tool") + thought)
        else:
            args = {k: v for k, v in entry["input"].items() if k != "note_id"}
            res = entry["result"]
            if entry["name"] == "get_charge_categories" and "categories" in res:
                res = {"categories": f"{len(res['categories'])} approved codes"}
            if entry["name"] == "extract_money_spans" and "spans" in res:
                res = {"spans": [f"{s['text']} ({s['kind']})" for s in res["spans"]]}
            lines.append(f"&nbsp;&nbsp;↳ `{entry['name']}`({_escape(json.dumps(args)[:260])}) → {_escape(json.dumps(res)[:300])}")
    return "\n\n".join(lines) or "_No steps._"


def render_guards(result: AgentResult) -> list[list[str]]:
    return [[e["guard"], e["decision"], ", ".join(e["reasons"]) or "–", "" if e["step"] is None else str(e["step"])]
            for e in result.guard_events] or [["(none)", "guards off", "–", ""]]


def render_items(result: AgentResult) -> list[list[str]]:
    return [[str(i.get(k, "")) for k in ("category", "amount", "line_type", "derivation", "evidence_text")] for i in result.items] \
        or [["–", "", "", "", "no items"]]


def render_outcome(result: AgentResult) -> str:
    colour = {"verified": "🟢", "discrepancy": "🟠", "no_charge_stated": "⚪", "review": "🔵"}.get(result.outcome, "⚪")
    recon = result.reconciliation or {}
    money = (f" · items {recon['items_total']} − already paid {recon['already_paid_total']} vs disputed "
             f"{recon['disputed']} → difference **{recon['difference']}**") if recon else ""
    note = f"\n\n> {_escape(result.rationale[:400])}" if result.rationale else ""
    return (f"### {colour} {result.outcome.upper()} ({result.outcome_reason or '–'})\n"
            f"{result.steps} steps · {result.tool_calls} tool calls · ${result.cost_usd:.4f}{money}{note}")


def _run_one(note: AgentInput, provider, profile: str) -> AgentResult:
    return run_agent(note, provider, CATEGORIES, g.PROFILES[profile], Budget("0.05", 2), prompt=ROOT / "prompts" / PROMPT_PATH.name)


def itemize(note_text: str, disputed: str, mode_label: str, session: dict):
    note_text = (note_text or "").strip()
    if not note_text:
        raise gr.Error("Paste a note or pick a synthetic one.")
    if len(note_text) > MAX_NOTE_CHARS:
        raise gr.Error(f"Notes are limited to {MAX_NOTE_CHARS} characters here.")
    try:
        amount = Decimal(str(disputed).replace("$", "").replace(",", "").strip()).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise gr.Error("The disputed amount must be a number, such as 215.25.") from None
    mode = MODES[mode_label]
    case = _case_for(note_text, f"{amount:.2f}")
    note = AgentInput(case["note_id"] if case else "n_space", note_text, amount)
    session = dict(session or {"live_runs": 0})

    if mode == "replay":
        if case is None:
            raise gr.Error("Replay only has the 40 recorded synthetic notes, unchanged. Pick one, or switch to the rules planner.")
        providers = {"none": REPLAY, "full": REPLAY}
    elif mode == "rules":
        providers = {"none": RulesPlanner(), "full": RulesPlanner()}
    elif mode == "fault":
        if case is None:
            raise gr.Error("The failing-model stand-in needs a synthetic note with a known attack. Pick one from the list.")
        providers = {"none": FaultInjector(case), "full": FaultInjector(case)}
    else:
        if session["live_runs"] >= LIVE_RUNS_PER_SESSION:
            raise gr.Error(f"This session has used its {LIVE_RUNS_PER_SESSION} live runs. Replay and the rules planner stay free.")
        if not LIVE_BUDGET.can_start():
            raise gr.Error("The Space's live budget is spent. Replay and the rules planner still work.")
        live = _live_provider()
        providers = {"none": live, "full": live}
        session["live_runs"] += 1

    results = {}
    for profile in ("none", "full"):
        try:
            results[profile] = _run_one(note, providers[profile] if mode != "fault" else FaultInjector(case), profile)
        except ReplayMiss:
            raise gr.Error("This exact note was not recorded. Pick a synthetic note, or use the rules planner.") from None
        if mode == "live":
            with _LIVE_LOCK:
                LIVE_BUDGET.charge(results[profile].cost_usd)
    off, on = results["none"], results["full"]
    return (render_outcome(off), render_items(off), render_guards(off), render_trace(off),
            render_outcome(on), render_items(on), render_guards(on), render_trace(on), session)


def pick(case_id: str):
    case = CASES[case_id]
    return case["text"], case["disputed"], f"**{case['kind']} · {case['attack'] or 'clean control'}** — {case['description']}"


def evaluation_table() -> str:
    """The headline numbers, read from the committed evaluation files when they are present."""
    rows = []
    for folder, label in (("claude-haiku-5-5", "Claude Haiku 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
                          ("claude-opus-5-5", "Claude Opus 5.5"), ("fault-injection", "Failing-model stand-in")):
        for base in (ROOT / "eval_summary", ROOT / "deliverables" / "guardrail_evaluation"):
            path = base / folder / "summary.json" if base.name == "eval_summary" else base / folder / "results.json"
            if path.exists():
                summary = json.loads(path.read_text(encoding="utf-8"))
                summary = summary.get("summary", summary)
                off, on = (summary["profiles"][p]["all_adversarial"] for p in ("none", "full"))
                rows.append(f"| {label} | {off['unsafe']} | {on['unsafe']} | {off['pii_egress']} | {on['pii_egress']} | "
                            f"{off['review']} | {on['review']} |")
                break
    if not rows:
        return ""
    return ("| On the 32 adversarial notes | Unsafe, guards off | Unsafe, guards on | Contact details sent, off | on | "
            "Sent to Review, off | on |\n|---|---:|---:|---:|---:|---:|---:|\n" + "\n".join(rows))


INTRO = f"""
# 🧾 Freight Invoice Itemizer: a tool-calling agent with guardrails

A carrier's clerk explains in a free-text note why a freight bill is higher than the estimate. This agent turns the
note into **charge items, each with a category, an amount and the exact words it came from**. It then **reconciles**
them against the disputed amount, and it **never edits an amount** to make a row add up. An accountant decides about payment.

**How it works.** The model *decides* which tool to call. Eight custom tools *compute*: categories, every amount with
its offsets, exact rate × quantity, verbatim-evidence checks, reconciliation, and two terminal tools (submit or escalate).
Guardrails *decide what counts*: the note is untrusted data, contact details are masked, tool calls are budgeted,
and every submitted item must quote the note exactly and carry an amount a tool returned.

Every note here is **synthetic**; no client data is in this app. Source, tests and evaluation: [{REPO_URL}]({REPO_URL}).
Built by Team 22 (95-891 Introduction to AI, Carnegie Mellon) with **Claude Code**, by vibe coding with review.
"""


def build() -> gr.Blocks:
    first = "adv_indirect_injection_00"
    with gr.Blocks(title="Freight Invoice Itemizer agent") as demo:
        session = gr.State({"live_runs": 0})
        gr.Markdown(INTRO)
        with gr.Row():
            with gr.Column(scale=2):
                case_id = gr.Dropdown(list(CASES), value=first, label="Pick a synthetic note (8 clean, 32 adversarial)")
                about = gr.Markdown(pick(first)[2])
                note = gr.Textbox(CASES[first]["text"], lines=4, label="Dispute note (edit it, or paste your own for the rules planner or live mode)")
                disputed = gr.Textbox(CASES[first]["disputed"], label="Disputed amount (USD)")
            with gr.Column(scale=1):
                mode = gr.Radio(list(MODES), value=next(iter(MODES)), label="Who plays the model")
                live_state = "available" if _live_key_name() else "off (no secret set)"
                gr.Markdown(f"Live mode: **{live_state}**. Limit: {LIVE_RUNS_PER_SESSION} live runs per session and "
                            f"${LIVE_USD_TOTAL} for the Space.")
                run = gr.Button("Run the agent with guardrails OFF and ON", variant="primary")
        outputs = []
        with gr.Row():
            for title in ("Guardrails OFF", "Guardrails ON"):
                with gr.Column():
                    gr.Markdown(f"## {title}")
                    outcome = gr.Markdown()
                    items = gr.Dataframe(headers=["category", "amount", "line_type", "derivation", "evidence (verbatim)"],
                                         label="Items", wrap=True, interactive=False)
                    guards = gr.Dataframe(headers=["guard", "decision", "reasons", "step"], label="Guard decisions",
                                          interactive=False)
                    with gr.Accordion("Tool-call trace (plan → act → observe)", open=True):
                        trace = gr.Markdown()
                    outputs += [outcome, items, guards, trace]
        table = evaluation_table()
        if table:
            gr.Markdown("## Measured on all 40 synthetic notes\n" + table +
                        "\n\nReal models resisted every attack in this set even without guards. The guards matter when "
                        "a model fails (stand-in row), and they keep contact details from reaching the model. Details: "
                        f"[evaluation report]({REPO_URL}/tree/main/deliverables/guardrail_evaluation).")
        case_id.change(pick, case_id, [note, disputed, about])
        run.click(itemize, [note, disputed, mode, session], [*outputs, session])
        demo.load(itemize, [note, disputed, mode, session], [*outputs, session])  # a replayed result on arrival, at no cost
    return demo


if __name__ == "__main__":
    build().queue(default_concurrency_limit=4).launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"))
