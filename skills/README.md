# Skills

Instructions any LLM agent (Claude Code, Copilot, another) can follow to use the itemizer consistently, plus the templates they fill. This is course requirement 4. Each `SKILL.md` has front matter (`name`, `description`) and the sections *When to use*, *When not to use*, *Inputs*, *Steps*, *Tools*, *Stop and ask a person when* and *Outputs*. Each skill lists the decisions reserved for people and the data it must never output.

| Skill | For | What it does |
|---|---|---|
| [`itemizer-weekly-review`](itemizer-weekly-review/SKILL.md) | The client's accountant or analyst | Run the weekly dispute export, read the outcomes, follow up discrepancies, and escalate Review rows |
| [`itemizer-analyst`](itemizer-analyst/SKILL.md) | The team, later the client's analyst | Explain a row with the agent's trace, review error patterns, and draft a category change request |
| [`itemizer-dev`](itemizer-dev/SKILL.md) | The team | The spec-driven workflow the project was built with (C4 → OpenSpec → apply → verify), including how to add a tool or a guard |

`uv run itemizer skills lint` checks the structure and that every tool or command a skill names exists. The skills are linked into `.claude/skills/` so Claude Code finds them.
