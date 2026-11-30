"""`itemizer skills lint`: the skill folders' structure, and that every tool or command a skill names exists (OpenSpec
add-skill-folder). Skills drift from the code; this check makes the drift fail a test instead of misleading an agent."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

SKILLS = ("itemizer-weekly-review", "itemizer-analyst", "itemizer-dev")
SECTIONS = ("When to use", "When not to use", "Inputs", "Steps", "Tools", "Stop and ask a person when", "Outputs")


def _front_matter(text: str) -> dict:
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return {}
    try:
        data = yaml.safe_load(text[4:text.index("\n---\n", 4)])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _commands(app) -> set[str]:
    """Every command path the CLI offers, such as "itemizer agent run"."""
    found = set()

    def walk(typer_app, prefix: str) -> None:
        for command in typer_app.registered_commands:
            found.add(f"{prefix} {command.name or command.callback.__name__}")
        for group in typer_app.registered_groups:
            walk(group.typer_instance, f"{prefix} {group.name}")

    walk(app, "itemizer")
    return found


def lint_skills(root: Path) -> list[str]:
    from .agent.tools import REGISTRY
    from .cli import app

    commands, problems = _commands(app), []
    for name in SKILLS:
        folder = root / "skills" / name
        path = folder / "SKILL.md"
        if not path.exists():
            problems.append(f"{name}: SKILL.md is missing")
            continue
        text = path.read_text(encoding="utf-8")
        meta = _front_matter(text)
        if meta.get("name") != name or not meta.get("description"):
            problems.append(f"{name}: front matter needs name: {name} and a description")
        headings = set(re.findall(r"^## (.+?)\s*$", text, re.MULTILINE))
        problems += [f"{name}: missing section {section!r}" for section in SECTIONS if section not in headings]
        if "**Never output:**" not in text:
            problems.append(f"{name}: must say what it must never output")
        if not any((folder / "templates").glob("*.md")):
            problems.append(f"{name}: needs at least one template in templates/")
        tools = text.split("## Tools", 1)[-1].split("\n## ", 1)[0]
        for line in tools.splitlines():
            for reference in re.findall(r"`([^`]+)`", line.split(":", 1)[0]):
                if reference.startswith("itemizer "):
                    if reference not in commands:
                        problems.append(f"{name}: names command {reference!r}, which the CLI does not have")
                elif reference not in REGISTRY:
                    problems.append(f"{name}: names tool {reference!r}, which the Tool Registry does not have")
        for template in re.findall(r"templates/([\w.-]+\.md)", text):
            if not (folder / "templates" / template).exists():
                problems.append(f"{name}: refers to templates/{template}, which does not exist")
    return problems
