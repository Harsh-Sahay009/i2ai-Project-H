"""Tests per scenario for the skill folders (OpenSpec add-skill-folder)."""
from __future__ import annotations

import shutil
from pathlib import Path

from itemizer.skills import SKILLS, lint_skills

REPO = Path(__file__).resolve().parents[1]


def copy_skills(tmp_path: Path) -> Path:
    shutil.copytree(REPO / "skills", tmp_path / "skills")
    return tmp_path


def test_the_three_skills_pass_the_lint():
    assert lint_skills(REPO) == []
    assert all((REPO / ".claude" / "skills" / name / "SKILL.md").exists() for name in SKILLS)  # linked for Claude Code


def test_a_missing_stop_section_fails(tmp_path):
    root = copy_skills(tmp_path)
    path = root / "skills" / "itemizer-analyst" / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8").replace("## Stop and ask a person when", "## Escalation"), encoding="utf-8")
    assert "itemizer-analyst: missing section 'Stop and ask a person when'" in lint_skills(root)


def test_a_renamed_tool_or_command_fails_naming_the_skill_and_tool(tmp_path):
    root = copy_skills(tmp_path)
    path = root / "skills" / "itemizer-analyst" / "SKILL.md"
    text = path.read_text(encoding="utf-8").replace("- `reconcile_row`", "- `explain_case`", 1)
    text = text.replace("- `get_charge_categories`", "- `explain_case`").replace("- `itemizer synth check`", "- `itemizer synth verify`")
    path.write_text(text, encoding="utf-8")
    problems = lint_skills(root)
    assert "itemizer-analyst: names tool 'explain_case', which the Tool Registry does not have" in problems
    assert "itemizer-analyst: names command 'itemizer synth verify', which the CLI does not have" in problems


def test_every_skill_states_what_it_must_never_output_and_has_templates(tmp_path):
    root = copy_skills(tmp_path)
    shutil.rmtree(root / "skills" / "itemizer-dev" / "templates")
    path = root / "skills" / "itemizer-weekly-review" / "SKILL.md"
    path.write_text(path.read_text(encoding="utf-8").replace("**Never output:**", "Avoid:"), encoding="utf-8")
    problems = lint_skills(root)
    assert "itemizer-dev: needs at least one template in templates/" in problems
    assert "itemizer-weekly-review: must say what it must never output" in problems
