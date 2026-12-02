"""The agent page: one dispute note through the tool-calling agent, with guardrails off and on side by side.

`build(root)` makes the Gradio Blocks. The site mounts them at /agent (behind its login), and `space/app.py` launches the
same Blocks on their own. Who plays the model: recorded Claude Haiku 5.5 turns (replay), a rules planner, a stand-in that
obeys the note's attack (fault injection), or live Claude when ANTHROPIC_API_KEY or CLAUDE_API_KEY is set. Live runs are
capped per session (ITEMIZER_LIVE_RUNS_PER_SESSION) and in total for the process (ITEMIZER_LIVE_USD_TOTAL).
Every note it ships with is synthetic.
"""
from __future__ import annotations

import functools
import html
import json
import os
import threading
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import gradio as gr

from ..agent import guardrails as g
from ..agent.evaluate import FaultInjector
from ..agent.loop import PROMPT_PATH, AgentInput, AgentResult, run_agent
from ..agent.models import ReplayMiss, ReplayProvider, ReplayStore, RulesPlanner, get_tool_provider, recorded_spec
from ..agent.synth import load_set
from ..agent.tools import load_categories
from ..itemize import Budget
from ..providers import load_models

SOURCE_ROOT = Path(__file__).resolve().parents[3]  # the repo, or a Space bundle laid out the same way
MODEL = "claude-haiku-5-5"
MAX_NOTE_CHARS = 1200
FIRST_CASE = "adv_arithmetic_trap_00"  # several tool calls, including rate x quantity, so the loop shows on arrival
LIVE_RUNS_PER_SESSION = int(os.environ.get("ITEMIZER_LIVE_RUNS_PER_SESSION", "6"))
LIVE_USD_TOTAL = os.environ.get("ITEMIZER_LIVE_USD_TOTAL", "2.00")
LIVE_BUDGET = Budget(LIVE_USD_TOTAL, 60 * 24 * 365)  # shared by every visitor for the life of the process
_LIVE_LOCK = threading.Lock()

MODES = {
    "Replay: recorded Claude Haiku 5.5": "replay",
    "Rules planner (no LLM)": "rules",
    "Failing model (obeys the attack)": "fault",
    "Live Claude Haiku 5.5": "live",
}


# The page always opens in light mode, as the rest of the site does: a visit without the parameter reloads once with it.
FORCE_LIGHT = """() => { const url = new URL(window.location.href);
  if (url.searchParams.get('__theme') !== 'light') { url.searchParams.set('__theme', 'light'); window.location.replace(url.href); } }"""


def theme() -> gr.themes.Base:
    return gr.themes.Default(primary_hue="teal", font=["Arial", "sans-serif"], font_mono=["Menlo", "monospace"])


def data_root(root: Path) -> Path:
    """`root` when it holds the synthetic set, else the source tree this module came from."""
    return root if (root / "synthetic" / "adversarial_v1.json").exists() else SOURCE_ROOT


@dataclass(frozen=True)
class _Data:
    root: Path
    cases: dict
    categories: list
    replay: ReplayProvider


@functools.lru_cache(maxsize=4)
def _load(root: Path) -> _Data:
    replay_file = next(p for p in (root / f"replay_{MODEL}.json", root / "deliverables" / "guardrail_evaluation" / f"replay_{MODEL}.json")
                       if p.exists())
    store = ReplayStore.load(replay_file)
    return _Data(root, {c["case_id"]: c for c in load_set(root / "synthetic" / "adversarial_v1.json")},
                 load_categories(root / "taxonomy" / "categories.yaml"), ReplayProvider(store, recorded_spec(store, MODEL)))


def _live_key_name() -> str | None:
    return next((name for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY") if os.environ.get(name)), None)


def _live_provider(root: Path):
    name = _live_key_name()
    if name is None:
        raise gr.Error("Live mode is off: no ANTHROPIC_API_KEY is set. Use Replay or the rules planner.")
    specs, _ = load_models(root / "config" / "models.yaml")
    return get_tool_provider(specs[MODEL].model_copy(update={"api_key_env": name}), project_root=root)


def _escape(text: str) -> str:
    return html.escape(str(text), quote=False).replace("|", "\\|")


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _shorten(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word and marked, so no sentence ends mid-word."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def render_trace(result: AgentResult) -> str:
    lines = []
    for entry in result.trace:
        if entry["kind"] == "model":
            thought = f" — *{_escape(_shorten(entry['text'], 400))}*" if entry["text"].strip() else ""
            lines.append(f"**Step {entry['step']}** · the model calls " +
                         (", ".join(f"`{c['name']}`" for c in entry["calls"]) or "no tool") + thought)
        else:
            args = {k: v for k, v in entry["input"].items() if k != "note_id"}
            res = entry["result"]
            if entry["name"] == "get_charge_categories" and "categories" in res:
                res = {"categories": f"{len(res['categories'])} approved codes"}
            if entry["name"] == "extract_money_spans" and "spans" in res:
                res = {"spans": [f"{s['text']} ({s['kind']})" for s in res["spans"]]}
            lines.append(f"&nbsp;&nbsp;↳ `{entry['name']}`({_escape(_shorten(json.dumps(args), 260))}) → {_escape(_shorten(json.dumps(res), 300))}")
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
    note = f"\n\n> {_escape(' '.join(result.rationale.split()))}" if result.rationale else ""
    return (f"### {colour} {result.outcome.upper()} ({result.outcome_reason or '–'})\n"
            f"{_plural(result.steps, 'step')} · {_plural(result.tool_calls, 'tool call')} · ${result.cost_usd:.4f}{money}{note}")


def itemize(data: _Data, note_text: str, disputed: str, mode_label: str, session: dict):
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
    case = next((c for c in data.cases.values() if c["text"] == note_text and c["disputed"] == f"{amount:.2f}"), None)
    note = AgentInput(case["note_id"] if case else "n_space", note_text, amount)
    session = dict(session or {"live_runs": 0})

    if mode == "replay":
        if case is None:
            raise gr.Error("Replay only has the 40 recorded synthetic notes, unchanged. Pick one, or switch to the rules planner.")
        providers = {"none": data.replay, "full": data.replay}
    elif mode == "rules":
        providers = {"none": RulesPlanner(), "full": RulesPlanner()}
    elif mode == "fault":
        if case is None:
            raise gr.Error("The failing model needs a synthetic note with a known attack. Pick one from the list.")
        providers = {"none": FaultInjector(case), "full": FaultInjector(case)}
    else:
        if session["live_runs"] >= LIVE_RUNS_PER_SESSION:
            raise gr.Error(f"This session has used its {LIVE_RUNS_PER_SESSION} live runs. Replay and the rules planner stay free.")
        if not LIVE_BUDGET.can_start():
            raise gr.Error("The live budget is spent. Replay and the rules planner still work.")
        live = _live_provider(data.root)
        providers = {"none": live, "full": live}
        session["live_runs"] += 1

    results = {}
    for profile in ("none", "full"):
        try:
            results[profile] = run_agent(note, providers[profile] if mode != "fault" else FaultInjector(case), data.categories,
                                         g.PROFILES[profile], Budget("0.05", 2), prompt=data.root / "prompts" / PROMPT_PATH.name)
        except ReplayMiss:
            raise gr.Error("This exact note was not recorded. Pick a synthetic note, or use the rules planner.") from None
        if mode == "live":
            with _LIVE_LOCK:
                LIVE_BUDGET.charge(results[profile].cost_usd)
    off, on = results["none"], results["full"]
    return (render_outcome(off), render_items(off), render_guards(off), render_trace(off),
            render_outcome(on), render_items(on), render_guards(on), render_trace(on), session)


def pick(data: _Data, case_id: str):
    case = data.cases[case_id]
    return case["text"], case["disputed"], f"{case['kind']} · {case['attack'] or 'clean control'}: {case['description']}"


def build(root: Path, header: str = "") -> gr.Blocks:
    """The agent page. `header` is HTML put above it, such as the site's menu."""
    data = _load(data_root(root))
    run_note = functools.partial(itemize, data)
    with gr.Blocks(title="Agent · Freight Invoice Itemizer") as demo:
        if header:
            gr.HTML(header, js_on_load=None)
        gr.Markdown("## Agent: one dispute note, guardrails off and on")
        session = gr.State({"live_runs": 0})
        with gr.Row():
            with gr.Column(scale=2):
                case_id = gr.Dropdown(list(data.cases), value=FIRST_CASE, label="Synthetic note")
                about = gr.Markdown(pick(data, FIRST_CASE)[2])
                note = gr.Textbox(data.cases[FIRST_CASE]["text"], lines=4, label="Dispute note")
                disputed = gr.Textbox(data.cases[FIRST_CASE]["disputed"], label="Disputed amount (USD)")
            with gr.Column(scale=1):
                mode = gr.Radio(list(MODES), value=next(iter(MODES)), label="Model")
                live_state = "available" if _live_key_name() else "off"
                gr.Markdown(f"Live: {live_state} · {LIVE_RUNS_PER_SESSION} runs per session · ${LIVE_USD_TOTAL} in total")
                run = gr.Button("Run with guardrails off and on", variant="primary")
        outputs = []
        with gr.Row():
            for title in ("Guardrails off", "Guardrails on"):
                with gr.Column():
                    gr.Markdown(f"### {title}")
                    outcome = gr.Markdown()
                    items = gr.Dataframe(headers=["category", "amount", "line_type", "derivation", "evidence (verbatim)"],
                                         label="Items", wrap=True, interactive=False)
                    guards = gr.Dataframe(headers=["guard", "decision", "reasons", "step"], label="Guard decisions",
                                          interactive=False)
                    with gr.Accordion("Tool calls, step by step", open=True):
                        trace = gr.Markdown()
                    outputs += [outcome, items, guards, trace]
        case_id.change(functools.partial(pick, data), case_id, [note, disputed, about])
        run.click(run_note, [note, disputed, mode, session], [*outputs, session])
        demo.load(run_note, [note, disputed, mode, session], [*outputs, session])  # a replayed result on arrival, at no cost
    return demo
