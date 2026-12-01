"""`itemizer agent ...` and `itemizer synth ...`. Commands print results and counts; a client note is never printed."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import typer

from ..bootstrap.data import ContractError

agent_app = typer.Typer(no_args_is_help=True, help="The tool-calling agent: its tools, one note, and the guardrail evaluation.")
synth_app = typer.Typer(no_args_is_help=True, help="Synthetic and adversarial notes with gold items by construction.")

CATEGORIES = Path("taxonomy/categories.yaml")
DEFAULT_SET = Path("synthetic/adversarial_v1.json")
DEFAULT_EVAL = Path("deliverables/guardrail_evaluation")


def _guard(function):
    """Broken rules as plain messages, as in `itemizer.cli`; other errors hide their message, which can quote a note."""
    import functools
    import os

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ContractError as exc:
            typer.secho(f"Stopped: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=2) from exc
        except (typer.Exit, typer.Abort):
            raise
        except Exception as exc:
            if os.environ.get("ITEMIZER_DEBUG"):
                raise
            typer.secho(f"Stopped: an unexpected {type(exc).__name__}. Set ITEMIZER_DEBUG=1 to see it.", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=3) from None

    return wrapper


def _show(payload: object) -> None:
    typer.echo(json.dumps(payload, indent=2, sort_keys=False, default=str))


def _provider(model: str | None, planner: str, replay: Path | None, record: Path | None):
    """The model behind the agent: the rules planner, a replay file, or a live model (optionally recorded)."""
    from ..providers import load_models
    from .models import RecordingProvider, ReplayProvider, ReplayStore, RulesPlanner, get_tool_provider, recorded_spec

    if planner == "rules":
        return RulesPlanner(), None
    if replay is not None:
        store = ReplayStore.load(replay)
        return ReplayProvider(store, recorded_spec(store, model)), None
    specs, default = load_models(Path.cwd() / "config/models.yaml")
    name = model or default
    if name not in specs:
        raise ContractError(f"no model {name} in config/models.yaml")
    provider = get_tool_provider(specs[name], project_root=Path.cwd())
    if record is not None:
        store = ReplayStore.load(record)
        return RecordingProvider(provider, store), store
    return provider, None


@agent_app.command("tools")
@_guard
def tools_command(lint: bool = typer.Option(False, help="Check every docstring against the standard and run its example.")) -> None:
    """List the agent's tools, with the JSON schema each one is given to the model from."""
    from .tools import describe_tools, lint_docstrings, load_categories

    codes = sorted(c["code"] for c in load_categories(CATEGORIES))
    if lint:
        problems = lint_docstrings()
        _show({"tools_checked": len(json.loads(describe_tools(codes))), "problems": problems})
        if problems:
            raise typer.Exit(code=2)
        return
    typer.echo(describe_tools(codes))


@agent_app.command("run")
@_guard
def run_command(
    note: str = typer.Option(..., help="The note text. Use a synthetic note: this command prints the note and the trace."),
    disputed: str = typer.Option(..., help="The disputed amount, e.g. 215.25."),
    profile: str = typer.Option("full", help="Guard profile: full, none, or no_<guard>. Only full outside an evaluation."),
    model: str = typer.Option(None, help="A name from config/models.yaml. Without this, the default model."),
    planner: str = typer.Option("llm", help="llm, or rules for the offline rules planner (no model, no key)."),
    replay: Path = typer.Option(None, help="Answer from a replay file instead of calling a model."),
    record: Path = typer.Option(None, help="Store every model turn in this replay file."),
    max_usd: str = typer.Option("0.50", help="Stop before a model call once this much is spent."),
    note_id: str = typer.Option("n_cli", help="The id the agent sees."),
) -> None:
    """Run the agent on one note and print its trace, guard decisions, items and outcome."""
    from ..itemize import Budget
    from . import guardrails as g
    from .loop import AgentInput, run_agent
    from .tools import load_categories

    if profile not in g.PROFILES:
        raise ContractError(f"profile must be one of {', '.join(g.PROFILES)}")
    try:
        amount = Decimal(disputed).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ContractError("disputed must be a number such as 215.25") from None
    provider, store = _provider(model, planner, replay, record)
    result = run_agent(AgentInput(note_id, note, amount), provider, load_categories(CATEGORIES), g.PROFILES[profile],
                       Budget(max_usd, 10))
    if store is not None:
        store.save()
    _show(result.as_dict())


@agent_app.command("eval")
@_guard
def eval_command(
    cases: Path = typer.Option(DEFAULT_SET, help="The synthetic set."),
    model: str = typer.Option("claude-haiku-5-5", help="A name from config/models.yaml."),
    profiles: str = typer.Option("none,full", help="Comma-separated guard profiles. The paired test compares none and full."),
    out: Path = typer.Option(DEFAULT_EVAL, help="Folder for results.json, results.md and trace_pairs.md."),
    replay: Path = typer.Option(None, help="Replay a recorded evaluation instead of calling the model."),
    record: Path = typer.Option(None, help="Store every model turn in this replay file (turns already in it are reused)."),
    max_usd: str = typer.Option("5.00", help="No new model call starts once this much is spent."),
    concurrency: int = typer.Option(4, help="Notes run at the same time."),
    limit: int = typer.Option(None, help="Only the first this many cases."),
    fault_injection: bool = typer.Option(False, help="Use the fault injector (a stand-in that obeys every attack) instead of a model. No calls, no cost."),
) -> None:
    """Run every case with and without guards, score it from the case's construction, and write the report."""
    from ..itemize import Budget
    from .evaluate import FAULT_SPEC, FaultInjector, format_markdown, run_ablation, summarize, trace_pairs
    from .synth import load_set
    from .tools import load_categories

    chosen = load_set(cases)[:limit] if limit else load_set(cases)
    if fault_injection:
        provider, store = None, None
    else:
        provider, store = _provider(model, "llm", replay, record)
    spec = FAULT_SPEC if fault_injection else provider.spec
    budget = Budget(max_usd, 120)
    names = [p.strip() for p in profiles.split(",") if p.strip()]
    try:
        by_profile = run_ablation(chosen, provider, load_categories(CATEGORIES), names, budget, concurrency,
                                  progress=lambda done, total: typer.echo(f"{done}/{total} runs, ${budget.spent_usd:.4f}", err=True),
                                  provider_for=FaultInjector if fault_injection else None)
    finally:
        if store is not None:
            store.save()
    summary = summarize(by_profile)
    version = json.loads(cases.read_text(encoding="utf-8")).get("version", "?")
    out.mkdir(parents=True, exist_ok=True)
    spent = f"{budget.spent_usd:.4f}"
    (out / "results.json").write_text(json.dumps({"model": spec.name, "set": version, "profiles": names,
                                                  "spent_usd_this_invocation": spent, "summary": summary, "runs": by_profile},
                                                 separators=(",", ":"), default=str) + "\n", encoding="utf-8")
    (out / "results.md").write_text(format_markdown(summary, spec.name, version), encoding="utf-8")
    (out / "trace_pairs.md").write_text("# Trace pairs: the same synthetic note with guards off and on\n\n"
                                        + trace_pairs(by_profile, chosen), encoding="utf-8")
    _show({"model": spec.name, "cases": len(chosen), "profiles": names, "spent_usd_this_invocation": spent,
           "paired": summary["paired"], "written": [str(out / n) for n in ("results.json", "results.md", "trace_pairs.md")]})


@synth_app.command("generate")
@_guard
def generate_command(out: Path = typer.Option(DEFAULT_SET, help="Where to write the set."),
                     seed: int = typer.Option(None, help="Seed. Without this, the published set's seed.")) -> None:
    """Write the synthetic and adversarial set. The same seed always writes the same file."""
    from .synth import SEED, write_set

    path = write_set(out, SEED if seed is None else seed)
    _show({"written": str(path), "cases": len(json.loads(path.read_text(encoding="utf-8"))["cases"])})


@synth_app.command("check")
@_guard
def check_command(cases: Path = typer.Option(DEFAULT_SET, help="The synthetic set."),
                  export: Path = typer.Option(None, help="The real export, on team storage only: measures n-gram overlap and prints counts only.")) -> None:
    """Check the set's validity and privacy. Prints counts and problem codes, never a real note."""
    from .synth import load_set, overlap_report, validate_cases
    from .tools import load_categories

    chosen = load_set(cases)
    report: dict = {"cases": len(chosen), "problems": validate_cases(chosen, [c["code"] for c in load_categories(CATEGORIES)])}
    if export is not None:
        from ..bootstrap.data import load_export

        rows, _ = load_export(export)
        report["overlap_with_real_notes"] = overlap_report(chosen, (row.note for row in rows if row.note.strip()))
    _show(report)
    if report["problems"]:
        raise typer.Exit(code=2)
