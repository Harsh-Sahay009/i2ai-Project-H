---
name: itemizer-dev
description: The spec-driven workflow used to build the Freight Invoice Itemizer with Claude Code, from the C4 model through an OpenSpec change to tested code, including how to add an agent tool or a guardrail. Use when a team member (or Claude Code) starts a change to this repository.
---

# Build a change the way this project was built

The project was built agentically. Claude Code drafted the architecture, the OpenSpec changes and the code, one change at a time, and a team member reviewed each diff. This skill writes that workflow down so a new contributor, human or agent, follows it the same way.

## When to use

- Starting any change to `src/`, `prompts/`, `taxonomy/` or `config/`.
- Adding an agent tool, a guardrail, a synthetic attack type or a model.

## When not to use

- Running or reviewing the weekly export (`itemizer-weekly-review`), or analysing a run (`itemizer-analyst`).
- Changing a label or the category list without client approval.

## Inputs

- The C4 model and design docs in `architecture/` (start at `architecture/README.md`), and the ADRs.
- The OpenSpec change for the work in `openspec/changes/<change>/` (proposal, design, tasks, specs).

## Steps

1. **Ground it.** Find the C4 container and the section of `architecture/docs/` the change belongs to. If none fits, write an ADR first with `templates/adr.md`.
2. **Specify.** Create or open the OpenSpec change (`/opsx:new`, `/opsx:continue`). The proposal says why, the design says how, and `tasks.md` lists checkable steps, with one feature branch per change.
3. **Apply.** Implement one task at a time (`/opsx:apply`), reusing the deterministic core (`grammar.py`, `bootstrap/labels.check_item`, `itemize.reconcile_amounts`) instead of copying it. Tick each task in `tasks.md` as you finish it, and note what was left out.
4. **To add an agent tool:** write a function in `src/itemizer/agent/tools.py` with `@agent_tool()`, typed `Annotated` arguments and a docstring with the sections Use when, Do not use when, Args, Returns, Errors, Determinism and a runnable `>>>` Example. Then run `itemizer agent tools --lint`. A tool returns an error code with a next step; it never raises to the model.
5. **To add a guardrail or an attack:** add the rule in `src/itemizer/agent/guardrails.py` and a generator in `src/itemizer/agent/synth.py`. Write a test case with `templates/guardrail_test_case.md`, regenerate the set with `itemizer synth generate`, then run `itemizer synth check` and `itemizer agent eval --fault-injection` before any paid run.
6. **Verify.** `uv run --group dev pytest -q` must pass. Run a paid evaluation only on synthetic notes, with `--max-usd` set and `--record` on, so the result can be replayed offline. Commit the replay file with the results.
7. **Record.** Fill `templates/published_change_record.md` in the pull request, then move the kanban card.

## Tools

- `itemizer agent tools`: list the tools, and lint their docstrings and examples
- `itemizer synth generate`, `itemizer synth check`: the synthetic set
- `itemizer agent eval`: the guardrail evaluation (fault injection is free; real models are capped and recorded)
- `itemizer agent run`: try one note
- `submit_itemization`, `escalate_to_review`: the two terminal tools every agent run must end with

## Stop and ask a person when

- A change would send client data to a new model or service, or put client data in the repository.
- A change touches the category list, the TEST split, the frozen labels or the reconciliation rule.
- A paid run would exceed its agreed cap, or an evaluation result looks better than expected (check for a bug in the scorer or the stand-in first; it has happened).
- Pushing, merging or force-pushing anything.

## Outputs

- An OpenSpec change with ticked tasks, code, tests and docs on one feature branch, in a pull request with the change record.

**Never output:** client notes, keys or `.env` contents, or `*.xlsx` exports in a commit, a log, a prompt to an unapproved model or a pull request.
