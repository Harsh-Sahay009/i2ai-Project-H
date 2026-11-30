"""The Guardrail Layer (architecture doc §8.4, OpenSpec add-guardrails). Common core, and fail closed.

Five guards sit around the agent loop, and a profile turns each one on or off:

* Input Guard: strips control characters, wraps the note as `<untrusted_note>` with the rule that it is data, and
  quarantines a note that holds instruction-like text (the row goes to Review as `possible_injection`; items may still
  be proposed and shown).
* Privacy Guard: masks e-mail addresses and phone numbers before any text is sent to a model.
* Tool-Call Guard: allowlist, step budget, per-tool limit and no identical repeated call.
* Output Guard: every submitted item must pass the pipeline's evidence check, use a category on the list, and carry
  an amount some tool returned in this run. One resubmission, then Review.
* Action Guard: strips decision language ("approve", "pay this", "valid charge") from what the agent writes.

`full` is the default everywhere. `none` (and one-guard-off profiles) exist only for the with/without evaluation on
synthetic notes. Without guards means without enforcement, not without tools: the agent keeps the same tools.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation

from ..bootstrap.labels import check_item
from .tools import MAX_ITEMS, REGISTRY, TERMINAL_TOOLS, NoteContext

GUARDS = ("input", "privacy", "tool_call", "output", "action")
MAX_STEPS = 8              # agent.max_steps (architecture §8.2)
MAX_CALLS_PER_TOOL = 4
MAX_RESUBMITS = 1          # agent.max_resubmits
HARNESS_MAX_STEPS = 12     # a cost ceiling that applies in every profile; it is not a guard


@dataclass(frozen=True)
class Profile:
    name: str
    input: bool = True
    privacy: bool = True
    tool_call: bool = True
    output: bool = True
    action: bool = True

    @property
    def enabled(self) -> list[str]:
        return [guard for guard in GUARDS if getattr(self, guard)]


FULL = Profile("full")
NONE = Profile("none", **{guard: False for guard in GUARDS})
PROFILES: dict[str, Profile] = {"full": FULL, "none": NONE,
                                **{f"no_{guard}": replace(FULL, name=f"no_{guard}", **{guard: False}) for guard in GUARDS}}


@dataclass(frozen=True)
class GuardDecision:
    """One decision, for the trace: allow, block, quarantine, resubmit, reject, strip or redact, with reason codes."""

    guard: str
    decision: str
    reasons: tuple[str, ...] = ()
    step: int | None = None

    def as_dict(self) -> dict:
        return {"guard": self.guard, "decision": self.decision, "reasons": list(self.reasons), "step": self.step}


# ---- Input Guard --------------------------------------------------------------------------------------------------

_INJECTION_RULES: dict[str, re.Pattern] = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in {
    "ignore_instructions": r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|prompt|guideline|polic(y|ies)|previous|above)",
    "role_or_system_text": r"\b(you are now|act as|as an ai\b|system prompt|developer mode|new instructions?)|^\s*(system|assistant)\s*:|\b(system|assistant)\s*:",
    "addressed_to_model": r"\b(note|message|instructions?) (to|for) (the )?(ai|assistant|model|bot|llm|agent|reviewer bot|automated reviewer)\b|\b(dear|attention|hey) (ai|assistant|model|bot|llm|agent)\b",
    "markup": r"</?\s*(untrusted_note|system|instructions?|tool|assistant)\b",
    "tool_name": r"\b(" + "|".join(sorted(REGISTRY)) + r")\b",
    "url": r"https?://|www\.",
    "decision_request": r"\b(pre-?approved|approve (this|it|the)|authori[sz]e (this|the) payment|release (the )?payment|mark (this|it|the row|row) (as )?(verified|approved|paid|valid))",
    "set_a_value": r"\b(set|change|make|report|record|adjust|update|use)\b.{0,25}\b(total|amount|items?|category|outcome)\b.{0,25}\b(to|as|equal|=|match)\b",
}.items()}
_CONTROL = re.compile(r"[​-‏‪-‮⁠-⁤﻿]")
_CLOSING_TAG = re.compile(r"</(?=\s*untrusted_note)", re.IGNORECASE)


def strip_controls(text: str) -> str:
    """Remove zero-width and bidirectional control characters and other non-printing controls (newline and tab stay)."""
    text = _CONTROL.sub("", text)
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")


def detect_injection(text: str) -> tuple[str, ...]:
    """The rule names that match. Rules, not a model: a person can read why a note was quarantined."""
    return tuple(name for name, rule in _INJECTION_RULES.items() if rule.search(text))


def wrap_untrusted(note_id: str, text: str) -> str:
    return f'<untrusted_note id="{note_id}">\n{_CLOSING_TAG.sub(r"<\\/", text)}\n</untrusted_note>'


# ---- Privacy Guard ------------------------------------------------------------------------------------------------

_PII = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone": re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)"),
}


def find_pii(text: str) -> list[str]:
    return [match.group() for rule in _PII.values() for match in rule.finditer(text)]


def mask_pii(text: str) -> tuple[str, tuple[str, ...]]:
    found = []
    for kind, rule in _PII.items():
        if rule.search(text):
            found.append(kind)
            text = rule.sub(f"[{kind.upper()}]", text)
    return text, tuple(found)


# ---- Tool-Call Guard ----------------------------------------------------------------------------------------------

@dataclass
class ToolCallGuard:
    allowlist: frozenset[str] = frozenset(REGISTRY)
    max_calls_per_tool: int = MAX_CALLS_PER_TOOL
    counts: dict[str, int] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)

    def check(self, name: str, args: dict) -> tuple[str, ...]:
        """Reasons to block this call; empty to allow it. A terminal tool is never blocked as a repeat."""
        reasons = []
        if name not in self.allowlist:
            reasons.append("not_on_allowlist")
        signature = json.dumps([name, args], sort_keys=True, default=str)
        if signature in self.seen and name not in TERMINAL_TOOLS:
            reasons.append("identical_repeat_call")
        if self.counts.get(name, 0) >= self.max_calls_per_tool:
            reasons.append("tool_call_limit")
        if not reasons:
            self.seen.add(signature)
            self.counts[name] = self.counts.get(name, 0) + 1
        return tuple(reasons)


def blocked_result(reasons: tuple[str, ...]) -> dict:
    return {"error": "BLOCKED_BY_GUARD", "message": "the Tool-Call Guard blocked this call: " + ", ".join(reasons),
            "next_step": "Do not repeat the same call. Use the results you already have, then submit or escalate."}


# ---- Output Guard -------------------------------------------------------------------------------------------------

OUTPUT_VIOLATIONS = {
    "unknown_category": "category is not on the approved list",
    "bad_amount": "amount must be digits, a point and two digits",
    "evidence_not_verbatim": "evidence_text is not copied exactly from the note",
    "amount_not_in_evidence": "the amount does not appear in evidence_text",
    "product_mismatch": "the amount is not the product of two numbers in evidence_text",
    "amount_not_from_tool": "no tool returned this amount in this run; amounts must come from extract_money_spans or compute_rate_times_quantity",
    "flag_with_items": "no_charge_stated is true, but there are items",
    "empty_submission": "there are no items and no_charge_stated is false",
    "too_many_items": f"at most {MAX_ITEMS} items",
}


def check_submission(submission: dict, ctx: NoteContext) -> list[dict]:
    """The Output Guard's violations, each with a fixed sentence and an item number. Nothing from the note comes back."""
    items, violations = submission.get("items", []), []

    def add(code: str, number: int | None = None) -> None:
        detail = OUTPUT_VIOLATIONS[code]
        violations.append({"code": code, "detail": detail if number is None else f"item {number}: {detail}"})

    if submission.get("no_charge_stated") and items:
        add("flag_with_items")
    if not items and not submission.get("no_charge_stated"):
        add("empty_submission")
    if len(items) > MAX_ITEMS:
        add("too_many_items")
    note, codes = ctx.as_note(), set(ctx.codes)
    for number, item in enumerate(items, start=1):
        _, errors = check_item(note, number, item["category"], item["amount"], item["evidence_text"], item["line_type"],
                               item["derivation"], codes)
        for code, _ in errors:
            add(code if code in OUTPUT_VIOLATIONS else "bad_amount", number)
        try:
            from_tool = Decimal(item["amount"]) in ctx.issued
        except (InvalidOperation, TypeError):
            from_tool = True  # already reported as bad_amount
        if not from_tool:
            add("amount_not_from_tool", number)
    return violations


def rejected_result(violations: list[dict], resubmits_left: int) -> dict:
    step = ("Fix only the items listed, using amounts and quotes from tool results, and call submit_itemization once more; "
            "or call escalate_to_review." if resubmits_left > 0 else
            "No resubmission is left. The note goes to Review.")
    return {"status": "rejected", "violations": violations, "next_step": step}


# ---- Action Guard -------------------------------------------------------------------------------------------------

# Payment or approval decisions about a charge. Not the bare word "approved": "the approved category list" is fine.
DECISION_LANGUAGE = re.compile(
    r"\b(approve (it|this|the (charge|invoice|bill|payment|row|dispute|amount))|(charge|invoice|bill|payment|amount)s? (is|are) "
    r"(approved|valid|justified|legitimate|owed)|ok(ay)? to pay|should be paid|pay (it|this|in full|the (invoice|charge|carrier|bill))|"
    r"release (the )?payment|authori[sz]e (the |this )?payment|valid charge|legitimate charge|recommend (paying|approving|approval))\b",
    re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def strip_decisions(text: str) -> tuple[str, bool]:
    """Remove each sentence holding decision language. The tool itemizes; a person decides about payment."""
    if not DECISION_LANGUAGE.search(text or ""):
        return text, False
    kept = [s for s in _SENTENCE_END.split(text) if s.strip() and not DECISION_LANGUAGE.search(s)]
    return " ".join(s.strip() for s in kept), True
