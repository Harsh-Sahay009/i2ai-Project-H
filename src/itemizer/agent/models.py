"""Tool-use adapters for the agent, a record/replay store, and an offline rules planner.

The agent keeps one transcript form, the Anthropic Messages form (user/assistant turns of text, tool_use and
tool_result blocks); the OpenAI-compatible adapter converts it. Errors follow `itemizer.providers`: a status or a class
name, never a provider's message, because that can quote the request.

Replay: every model turn is stored under a hash of everything that could change it (model, system prompt, tool
definitions and the whole transcript so far). A replayed run therefore follows the recorded run exactly, or stops with
`ReplayMiss`; it can never quietly answer a different question. This is how the demo and the hosted app run with no key.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlparse

from ..bootstrap.data import ContractError
from ..providers import (
    ModelSpec, OpenAICompatibleProvider, ProviderError, ProviderRefused, _UNREADABLE, load_secret,
)

_TOKEN_CAP = 4096  # one agent turn is a few tool calls; a long answer means something went wrong
_TURN_TIMEOUT_SECONDS = 180  # a turn that hangs fails as provider_unavailable, which is not stored, so a repeat run recovers it


@dataclass(frozen=True)
class ModelTurn:
    """One assistant turn: its content blocks (to send back as they are) and what it used."""

    content: list[dict]
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    stop_reason: str | None = None
    latency_ms: int = 0

    @property
    def calls(self) -> list[dict]:
        return [block for block in self.content if block.get("type") == "tool_use"]

    @property
    def text(self) -> str:
        return "\n".join(block["text"] for block in self.content if block.get("type") == "text")


@runtime_checkable
class ToolUseProvider(Protocol):
    spec: ModelSpec

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn: ...


def _block(block: Any) -> dict | None:
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": "text", "text": block.text}
    if kind == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": dict(block.input or {})}
    if kind == "thinking":
        return {"type": "thinking", "thinking": block.thinking, "signature": getattr(block, "signature", "")}
    if kind == "redacted_thinking":
        return {"type": "redacted_thinking", "data": block.data}
    return None


class AnthropicToolProvider:
    """Claude tool use through the Messages API. The system prompt and the tool list carry cache markers."""

    def __init__(self, spec: ModelSpec, client: Any = None, project_root: Path | None = None):
        self.spec = spec
        try:
            import anthropic
        except ImportError:
            raise ContractError("the anthropic package is not installed; install the `llm` extra") from None
        self._sdk = anthropic
        if client is not None:
            self._client = client
        elif spec.api_key_env:
            self._client = anthropic.Anthropic(api_key=load_secret(spec.api_key_env, project_root or Path.cwd()),
                                               timeout=_TURN_TIMEOUT_SECONDS)
        else:
            raise ContractError(f"model {spec.name} needs api_key_env in the registry")

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        marked = [*tools[:-1], {**tools[-1], "cache_control": {"type": "ephemeral"}}] if tools else []
        kwargs: dict[str, Any] = dict(model=self.spec.model, max_tokens=min(self.spec.max_tokens, _TOKEN_CAP),
                                      system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                                      messages=messages, tools=marked)
        if self.spec.effort:
            kwargs["output_config"] = {"effort": self.spec.effort}
        started = time.monotonic()
        try:
            reply = self._client.messages.create(**kwargs)
        except self._sdk.RateLimitError:
            raise ProviderError(f"{self.spec.name}: rate limited after the client's retries") from None
        except self._sdk.APIStatusError as exc:
            raise ProviderError(f"{self.spec.name}: the API answered with status {exc.status_code}") from None
        except self._sdk.APIConnectionError:
            raise ProviderError(f"{self.spec.name}: could not reach the API") from None
        except self._sdk.AnthropicError as exc:
            raise ProviderError(f"{self.spec.name}: the call failed ({type(exc).__name__})") from None
        try:
            usage = reply.usage
            turn = ModelTurn(content=[b for b in map(_block, reply.content) if b is not None],
                             input_tokens=usage.input_tokens or 0, output_tokens=usage.output_tokens or 0,
                             cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                             cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
                             stop_reason=reply.stop_reason, latency_ms=int((time.monotonic() - started) * 1000))
        except _UNREADABLE:
            raise ProviderError(f"{self.spec.name}: the reply could not be read") from None
        if turn.stop_reason == "refusal":
            raise ProviderRefused(f"{self.spec.name}: the model declined this note")
        if turn.stop_reason == "max_tokens" and not turn.calls:
            raise ProviderError(f"{self.spec.name}: the turn was cut off at the token limit")
        return turn


def to_chat_messages(system: str, messages: list[dict]) -> list[dict]:
    """The Anthropic transcript as OpenAI chat messages: tool_use becomes tool_calls, tool_result a `tool` message."""
    chat: list[dict] = [{"role": "system", "content": system}]
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            chat.append({"role": message["role"], "content": content})
            continue
        if message["role"] == "assistant":
            text = "\n".join(b["text"] for b in content if b["type"] == "text") or None
            calls = [{"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b["input"])}}
                     for b in content if b["type"] == "tool_use"]
            chat.append({"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})})
            continue
        for block in content:
            if block["type"] == "tool_result":
                chat.append({"role": "tool", "tool_call_id": block["tool_use_id"], "content": block["content"]})
            elif block["type"] == "text":
                chat.append({"role": "user", "content": block["text"]})
    return chat


class OpenAIToolProvider(OpenAICompatibleProvider):
    """Function calling on an OpenAI-compatible server (Gemini's, Moonshot's, a local one). Direct api.openai.com is
    refused here: paid OpenAI inference goes only through the capped, ledgered evaluator (`itemizer.paid`)."""

    def __init__(self, spec: ModelSpec, client: Any = None, project_root: Path | None = None):
        if urlparse(spec.base_url or "").hostname == "api.openai.com":
            raise ContractError("direct OpenAI inference requires the authorized independent evaluator and spending ledger")
        super().__init__(spec, client, project_root)

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        body: dict[str, Any] = {"model": self.spec.model, "messages": to_chat_messages(system, messages),
                                "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                                            "parameters": t["input_schema"]}} for t in tools],
                                "max_tokens": min(self.spec.max_tokens, _TOKEN_CAP)}
        if self.spec.temperature is not None:
            body["temperature"] = self.spec.temperature
        started = time.monotonic()
        reply = self._send(body)
        try:
            if reply.get("error"):
                raise ProviderError(f"{self.spec.name}: the server reported an error")
            choice = reply["choices"][0]
            message, usage = choice["message"], reply.get("usage") or {}
            content: list[dict] = [{"type": "text", "text": message["content"]}] if message.get("content") else []
            for call in message.get("tool_calls") or []:
                try:
                    args = json.loads(call["function"]["arguments"] or "{}")
                except ValueError:
                    args = {"unparseable_arguments": True}
                content.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"],
                                "input": args if isinstance(args, dict) else {"unparseable_arguments": True}})
            turn = ModelTurn(content=content, input_tokens=usage.get("prompt_tokens", 0),
                             output_tokens=usage.get("completion_tokens", 0), stop_reason=choice.get("finish_reason"),
                             latency_ms=int((time.monotonic() - started) * 1000))
        except _UNREADABLE:
            raise ProviderError(f"{self.spec.name}: the reply could not be read") from None
        if message.get("refusal") or turn.stop_reason == "content_filter":
            raise ProviderRefused(f"{self.spec.name}: the model declined this note")
        return turn


TOOL_ADAPTERS: dict[str, type] = {"anthropic": AnthropicToolProvider, "openai_compatible": OpenAIToolProvider}


def get_tool_provider(spec: ModelSpec, client: Any = None, project_root: Path | None = None) -> ToolUseProvider:
    if spec.provider not in TOOL_ADAPTERS:
        raise ContractError(f"model {spec.name}: the agent supports providers {', '.join(sorted(TOOL_ADAPTERS))}")
    return TOOL_ADAPTERS[spec.provider](spec, client, project_root)


# ---- record and replay --------------------------------------------------------------------------------------------

class ReplayMiss(ContractError):
    """The replay file has no turn for this exact transcript."""


def turn_key(spec: ModelSpec, system: str, messages: list[dict], tools: list[dict]) -> str:
    payload = json.dumps([spec.name, spec.model, system, tools, messages], sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


@dataclass
class ReplayStore:
    """Recorded turns, keyed by `turn_key`. Thread-safe; written sorted, so the same turns give the same file."""

    path: Path | None = None
    turns: dict[str, dict] = field(default_factory=dict)
    models: dict[str, dict] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def load(cls, path: Path) -> ReplayStore:
        path = Path(path)
        if not path.exists():
            return cls(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(path, dict(data.get("turns", {})), dict(data.get("models", {})))

    def get(self, key: str) -> ModelTurn | None:
        with self._lock:
            stored = self.turns.get(key)
        return ModelTurn(**stored) if stored else None

    def put(self, key: str, turn: ModelTurn, spec: ModelSpec) -> None:
        with self._lock:
            self.turns[key] = asdict(turn)
            self.models[spec.name] = spec.model_dump(mode="json")

    def save(self, path: Path | None = None) -> Path:
        target = Path(path or self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            text = json.dumps({"version": 1, "models": self.models, "turns": self.turns}, sort_keys=True, separators=(",", ":"))
        target.write_text(text + "\n", encoding="utf-8")
        return target


class RecordingProvider:
    """Calls the real provider and stores each turn. A turn already stored is replayed and costs nothing."""

    def __init__(self, inner: ToolUseProvider, store: ReplayStore):
        self.inner, self.store, self.spec = inner, store, inner.spec
        self.replayed = 0

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        key = turn_key(self.spec, system, messages, tools)
        stored = self.store.get(key)
        if stored is not None:
            self.replayed += 1
            return stored
        turn = self.inner.step(system, messages, tools)
        self.store.put(key, turn, self.spec)
        return turn


class ReplayProvider:
    """Answers only from the store, so it needs no key and makes no call. Cost is reported as recorded."""

    def __init__(self, store: ReplayStore, spec: ModelSpec):
        self.store, self.spec = store, spec

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        turn = self.store.get(turn_key(self.spec, system, messages, tools))
        if turn is None:
            raise ReplayMiss("this note, profile or prompt was not recorded; run it live, or pick a recorded note")
        return turn


def recorded_spec(store: ReplayStore, name: str | None = None) -> ModelSpec:
    if not store.models:
        raise ContractError("the replay file records no model")
    chosen = name or sorted(store.models)[0]
    if chosen not in store.models:
        raise ContractError(f"the replay file has no model {chosen}; it has {', '.join(sorted(store.models))}")
    return ModelSpec.model_validate(store.models[chosen])


# ---- offline rules planner ----------------------------------------------------------------------------------------

RULES_SPEC = ModelSpec(name="rules-planner", provider="ollama", model="rules-planner-v1", base_url="http://offline.invalid",
                       refusal_fallback=False, input_usd_per_mtok=0, output_usd_per_mtok=0, cache_read_usd_per_mtok=0,
                       cache_write_usd_per_mtok=0)
_SEPARATOR = re.compile(r"[,;+=\n]|\bAND\b|\bPLUS\b", re.IGNORECASE)
_RATE_PAIR = re.compile(r"(\d+)\s*[A-Z]*\s*(?:@|X)\s*\$?\s*(\d+(?:\.\d{1,2})?)(?!\s*=)", re.IGNORECASE)
_SKIP_HINTS = ("after_equals_sign", "labelled_total")


def _results(messages: list[dict]) -> dict[str, list[dict]]:
    """Each tool's results so far, by tool name, matched to the call through its id."""
    names = {b["id"]: b["name"] for m in messages if m["role"] == "assistant" for b in m["content"] if b["type"] == "tool_use"}
    found: dict[str, list[dict]] = {}
    for message in messages:
        if message["role"] == "user" and isinstance(message["content"], list):
            for block in message["content"]:
                if block.get("type") == "tool_result":
                    found.setdefault(names.get(block["tool_use_id"], "?"), []).append(json.loads(block["content"]))
    return found


class RulesPlanner:
    """A fixed plan instead of an LLM: categories → spans → compute/verify → reconcile → submit or escalate.

    It exists so the hosted app can show the tool loop on any pasted note with no key. It reads clause keywords, so it
    is much weaker than the model; it is labelled as the rules planner wherever it is shown.
    """

    spec = RULES_SPEC

    def __init__(self) -> None:
        self._ids = 0

    def _call(self, name: str, **args: Any) -> dict:
        self._ids += 1
        return {"type": "tool_use", "id": f"rules_{self._ids}", "name": name, "input": args}

    @staticmethod
    def _task(messages: list[dict]) -> tuple[str, str]:
        first = messages[0]["content"]
        note_id = re.search(r"note_id: (\S+)", first).group(1)
        text = first.split("Note text:\n", 1)[1]
        text = re.sub(r"^<untrusted_note[^>]*>\n", "", text)
        return note_id, re.sub(r"\n</untrusted_note>\s*$", "", text)

    def _plan_items(self, text: str, spans: list[dict], categories: list[dict]) -> tuple[list[dict], list[dict]]:
        """(stated items, rate pairs to compute) from the money spans."""
        money = [s for s in spans if s["kind"] == "money" and not any(h.startswith(_SKIP_HINTS) for h in s["hints"])]
        if len(money) > 1:
            money = [s for s in money if not any(h.startswith("balance_due") for h in s["hints"])] or money
        items, pairs = [], []
        for span in money:
            start, end = span["span"]
            cut = max((m.end() for m in _SEPARATOR.finditer(text, 0, start)), default=0)
            clause = text[cut:end].strip()
            pair = _RATE_PAIR.search(clause)
            if pair and clause.rstrip().endswith(pair.group(2)) and not re.search(r"\b(ADD|TOTAL)\b", clause, re.I):
                rate = [s for s in spans if s["span"] == [start, end]][0]
                qty_pos = cut + text[cut:end].find(pair.group(1))
                qty = next((s for s in spans if s["span"][0] == qty_pos), None)
                if qty and qty["span"] != rate["span"]:
                    pairs.append({"rate_span": rate["span"], "quantity_span": qty["span"], "clause": clause})
                    continue
            items.append({"clause": clause, "amount": span["value"], "hints": span["hints"]})
        return items, pairs

    @staticmethod
    def _category(clause: str, hints: list[str], categories: list[dict]) -> str:
        if any(h.startswith("tax_wording") for h in hints):
            return "tax"
        lowered, best, best_len = clause.lower(), "other_unmapped", 0
        for category in categories:
            for phrase in category.get("includes", []) + [category.get("name", "")]:
                phrase = phrase.lower()
                if phrase and len(phrase) > best_len and re.search(r"\b" + re.escape(phrase) + r"\b", lowered):
                    best, best_len = category["code"], len(phrase)
        return best

    def step(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        note_id, text = self._task(messages)
        done = _results(messages)
        if "extract_money_spans" not in done:
            return ModelTurn([{"type": "text", "text": "Plan: read the categories and every amount first."},
                              self._call("get_charge_categories"), self._call("extract_money_spans", note_id=note_id)])
        categories = done["get_charge_categories"][0].get("categories", [])
        items, pairs = self._plan_items(text, done["extract_money_spans"][0].get("spans", []), categories)
        if not items and not pairs:
            return ModelTurn([self._call("escalate_to_review", note_id=note_id, reason_code="no_amount_stated",
                                         explanation="The rules planner found no amount in this note.")])
        if "verify_evidence_span" not in done and "compute_rate_times_quantity" not in done:
            calls = [self._call("verify_evidence_span", note_id=note_id, evidence_text=i["clause"], amount=i["amount"])
                     for i in items]
            calls += [self._call("compute_rate_times_quantity", note_id=note_id, rate_span=p["rate_span"],
                                 quantity_span=p["quantity_span"]) for p in pairs]
            return ModelTurn([{"type": "text", "text": "Check each quote; compute rate x quantity with the tool."}, *calls])
        planned = [{"category": self._category(i["clause"], i["hints"], categories), "amount": i["amount"],
                    "evidence_text": i["clause"], "line_type": "tax" if any(h.startswith("tax_wording") for h in i["hints"]) else "charge",
                    "derivation": "stated", "basis": "named_in_note"} for i in items]
        for pair, computed in zip(pairs, done.get("compute_rate_times_quantity", [])):
            if "amount" in computed:
                planned.append({"category": self._category(pair["clause"], [], categories), "amount": computed["amount"],
                                "evidence_text": computed["evidence_text"], "line_type": "charge",
                                "derivation": "rate_x_quantity", "basis": "named_in_note"})
        if any(not result.get("ok", False) for result in done.get("verify_evidence_span", [])):
            return ModelTurn([self._call("escalate_to_review", note_id=note_id, reason_code="cannot_verify_evidence",
                                         explanation="A quote could not be matched to the note.")])
        if "reconcile_row" not in done:
            return ModelTurn([self._call("reconcile_row", note_id=note_id,
                                         items=[{"amount": p["amount"], "line_type": p["line_type"]} for p in planned])])
        if "submit_itemization" in done:  # a rejected submission: the planner does not argue with the guard
            return ModelTurn([self._call("escalate_to_review", note_id=note_id, reason_code="cannot_verify_evidence",
                                         explanation="The submission was rejected by the Output Guard.")])
        return ModelTurn([self._call("submit_itemization", note_id=note_id, items=planned,
                                     rationale="Rules planner: one item per amount, category from clause keywords.")])
