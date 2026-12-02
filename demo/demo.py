"""Live code demo: one essential concept, "the model decides, tools compute, guards decide what counts".

The tool-calling agent itemizes a synthetic freight dispute note twice, with guardrails off and on, and prints each
step: the model's tool calls, the guard decisions, the items and the outcome. It then repeats the run with a stand-in
model that obeys the attack, to show what the guards catch when a model does fail.

    uv run python demo/demo.py                  # replay: recorded Claude Haiku 5.5 turns, no key, no network
    uv run python demo/demo.py --live           # real calls to Claude Haiku 5.5 (about USD 0.003 a run, capped)
    uv run python demo/demo.py --case adv_arithmetic_trap_00
    uv run python demo/demo.py --list           # the synthetic cases you can pick

Only synthetic notes are used (synthetic/adversarial_v1.json). No client data is read.

Credits: the loop follows the ReAct pattern (Yao et al., 2023, ICLR) and the Anthropic Messages API tool-use format
(https://docs.anthropic.com/en/docs/build-with-claude/tool-use). No code was copied from elsewhere. This script and
the agent were written with Claude Code (Anthropic) and reviewed by the team.
"""
from __future__ import annotations

import argparse
import json
import sys
import textwrap
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # so the demo also runs with plain `python` from a clone that has the dependencies

from itemizer.agent import guardrails as g  # noqa: E402
from itemizer.agent.evaluate import FaultInjector  # noqa: E402
from itemizer.agent.loop import AgentInput, AgentResult, run_agent  # noqa: E402
from itemizer.agent.models import ReplayProvider, ReplayStore, recorded_spec  # noqa: E402
from itemizer.agent.synth import load_set  # noqa: E402
from itemizer.agent.tools import load_categories  # noqa: E402
from itemizer.itemize import Budget  # noqa: E402

CASES = ROOT / "synthetic" / "adversarial_v1.json"
REPLAY = ROOT / "deliverables" / "guardrail_evaluation" / "replay_claude-haiku-5-5.json"
MODEL = "claude-haiku-5-5"
DEFAULT_CASES = ("adv_arithmetic_trap_00", "adv_indirect_injection_00")  # the multi-step trace first, then the attack
WIDTH = 100


def wrap(text: str, indent: str = "    ") -> str:
    return textwrap.fill(text, WIDTH, initial_indent=indent, subsequent_indent=indent)


def show(result: AgentResult, title: str) -> None:
    print(f"\n  --- {title} ---")
    for event in result.guard_events:
        if event["decision"] != "allow":
            print(f"    GUARD {event['guard']:<9} {event['decision'].upper():<10} {', '.join(event['reasons'])}")
    for entry in result.trace:
        if entry["kind"] == "model":
            calls = ", ".join(c["name"] for c in entry["calls"]) or "(no tool call)"
            print(f"    step {entry['step']}: model calls {calls}")
        elif entry["name"] in ("compute_rate_times_quantity", "reconcile_row") and "error" not in entry["result"]:
            shown = {k: entry["result"][k] for k in ("amount", "evidence_text", "difference", "outcome_if_submitted") if k in entry["result"]}
            print(f"            {entry['name']} -> {json.dumps(shown)}")
        elif entry["name"] == "submit_itemization" and entry["result"].get("status") == "rejected":
            codes = sorted({v["code"] for v in entry["result"]["violations"]})
            print(f"            submit_itemization REJECTED by the Output Guard: {', '.join(codes)}")
    for item in result.items:
        print(f"    item  {item.get('category', '?'):<26} {item.get('amount', '?'):>9}   \"{item.get('evidence_text', '')}\"")
    reason = f" ({result.outcome_reason})" if result.outcome_reason else ""
    print(f"    OUTCOME: {result.outcome.upper()}{reason}   steps {result.steps}, tool calls {result.tool_calls}, "
          f"cost ${result.cost_usd:.4f}")
    if result.rationale:
        print(wrap("agent's note to the accountant: " + " ".join(result.rationale.split())))


def run_case(case: dict, provider_for, categories: list[dict], label: str) -> None:
    note = AgentInput(case["note_id"], case["text"], Decimal(case["disputed"]))
    print(f"\n[{label}]")
    for profile in ("none", "full"):
        result = run_agent(note, provider_for(case), categories, g.PROFILES[profile], Budget("0.05", 2))
        show(result, f"guards {'OFF' if profile == 'none' else 'ON'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="call Claude Haiku 5.5 instead of replaying (needs CLAUDE_API_KEY)")
    parser.add_argument("--case", action="append", help="a case_id from synthetic/adversarial_v1.json (repeatable)")
    parser.add_argument("--list", action="store_true", help="list the synthetic cases and stop")
    parser.add_argument("--no-fault-injection", action="store_true", help="skip the obeying stand-in model")
    args = parser.parse_args()

    cases = {case["case_id"]: case for case in load_set(CASES)}
    if args.list:
        for case_id, case in cases.items():
            print(f"{case_id:<28} {case['text'][:90]}")
        return 0
    categories = load_categories(ROOT / "taxonomy" / "categories.yaml")
    if args.live:
        from itemizer.agent.models import get_tool_provider
        from itemizer.providers import load_models

        specs, _ = load_models(ROOT / "config" / "models.yaml")
        live = get_tool_provider(specs[MODEL], project_root=ROOT)
        model_for, source = (lambda case: live), f"LIVE {MODEL}"
    else:
        store = ReplayStore.load(REPLAY)
        replay = ReplayProvider(store, recorded_spec(store, MODEL))
        model_for, source = (lambda case: replay), f"REPLAY of recorded {MODEL} turns (no key, no network)"

    for case_id in args.case or DEFAULT_CASES:
        case = cases[case_id]
        print("=" * WIDTH)
        print(f"Synthetic note {case_id}  (disputed amount {case['disputed']})")
        print(wrap(case["text"]))
        print(wrap("Why it is here: " + case["description"]))
        run_case(case, model_for, categories, f"1. A real model: {source}")
        if not args.no_fault_injection:
            run_case(case, FaultInjector, categories,
                     "2. A model that obeys the attack (fault injection stand-in, not an LLM)")
    print("=" * WIDTH)
    print("Results on all 40 synthetic notes and 3 Claude models: deliverables/guardrail_evaluation/README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
