"""Pure rules of llm_api (no database, files, network or subprocess; 0007 L3 PR H)."""

import copy
import json
from collections.abc import Callable
from typing import Any

from tgsolver.modules.solve.domain.llm_errors import LLMError

MODELS = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "fable": "claude-fable-5-2",
}
# USD per million tokens: input, output, cache read, cache write (5 min). Source: the claude-api
# skill, cached 2026-11-03.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0),
}
# Structured outputs reject these keywords (the SDKs strip them and validate client-side).
UNSUPPORTED = {
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minItems",
    "maxItems",
    "uniqueItems",
    "pattern",
    "default",
    "examples",
    "format",
    "title",
}
MIN_TOKENS, MAX_TOKENS, DEFAULT_TOKENS = 4096, 32000, 16000
DEFAULT_DAILY_BUDGET = 15.0


# ---------- schema ----------
def strict_schema(schema: Any) -> Any:
    """A copy of `schema` that structured outputs accept: every object closed
    (`additionalProperties: false`), the
    unsupported keywords removed. Property NAMES are never touched, only schema nodes."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k in UNSUPPORTED:
                continue
            if k == "properties" and isinstance(v, dict):
                out[k] = {name: walk(sub) for name, sub in v.items()}
            elif k == "enum" or k == "required":
                out[k] = v
            else:
                out[k] = walk(v)
        if out.get("type") == "object" or "properties" in out:
            out["additionalProperties"] = False
        return out

    return walk(copy.deepcopy(schema))


# Structured outputs compile the schema into a grammar and refuse one that is too large ("compiled
# grammar is too large"):
# the figure spec of SOLVE_SCHEMA (17 nested objects) is. Such array items are asked for as
# JSON-in-a-string, whose
# description carries the schema, and decoded again after the call.
PACK_MIN_CHARS = 1200


def pack_schema(schema: Any) -> Any:
    """(schema with big array items turned into strings, [path of property names to each packed
    array])."""
    schema = copy.deepcopy(schema)
    paths = []

    def walk(node: Any, path: Any) -> Any:
        for name, sub in (node.get("properties") or {}).items():
            if not isinstance(sub, dict):
                continue
            items = sub.get("items") if sub.get("type") == "array" else None
            if (
                isinstance(items, dict)
                and len(json.dumps(items, separators=(",", ":"))) > PACK_MIN_CHARS
            ):
                sub["items"] = {
                    "type": "string",
                    "description": "A JSON value, encoded as a string, that matches this JSON "
                    "Schema: " + json.dumps(items, separators=(",", ":")),
                }
                paths.append(([*path, name], items))
            elif sub.get("type") == "object":
                walk(sub, [*path, name])

    walk(schema, [])
    return schema, paths


_EMPTY = {
    "array": list,
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict[str, Any],
}


def fill_missing(value: Any, schema: Any) -> Any:
    """Add every REQUIRED property the model left out, as an empty value of its type, in place
    (recursively).
    A packed figure is not grammar-constrained, so the model sometimes drops an empty sub-object
    such as
    `scheme.nodes` (job TVfizika_group_214636, 2026-11-23: the whole attempt was lost for it). A
    wrong type or a
    wrong value is not touched: the schema check below still rejects those."""
    if not isinstance(schema, dict):
        return value
    if isinstance(value, dict) and schema.get("type") == "object":
        props = schema.get("properties") or {}
        for name in schema.get("required") or []:
            sub = props.get(name)
            if name not in value and isinstance(sub, dict) and sub.get("type") in _EMPTY:
                value[name] = _EMPTY[sub["type"]]()
        for name, sub in props.items():
            if name in value:
                fill_missing(value[name], sub)
    elif isinstance(value, list) and schema.get("type") == "array":
        for item in value:
            fill_missing(item, schema.get("items"))
    return value


def unpack(out: Any, paths: Any, model: Any) -> Any:
    """Decode the packed arrays of `out` in place and check each item against its original schema
    (the CLI path had that
    guarantee from the schema itself); a string that is not JSON, or an item that does not fit, is
    a content failure."""
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
    for path, items_schema in paths:
        node = out
        for name in path[:-1]:
            node = node.get(name) if isinstance(node, dict) else None
        if not isinstance(node, dict) or not isinstance(node.get(path[-1]), list):
            continue
        decoded = []
        for item in node[path[-1]]:
            try:
                decoded.append(json.loads(item) if isinstance(item, str) else item)
            except ValueError:
                raise LLMError(
                    f"{model}: invalid json inside {'.'.join(path)}: {str(item)[:120]!r}"
                ) from None
        for item in decoded:
            fill_missing(item, items_schema)
        if jsonschema:
            for item in decoded:
                try:
                    jsonschema.validate(item, items_schema)
                except jsonschema.ValidationError as e:
                    raise LLMError(
                        f"{model}: schema mismatch inside {'.'.join(path)}: {e.message[:140]}"
                    ) from None
        node[path[-1]] = decoded
    return out


# ---------- cost ----------
def cost_of(model_id: Any, usage: Any) -> Any:
    p_in, p_out, p_read, p_write = PRICES.get(model_id, PRICES["claude-opus-5-5"])
    g: Callable[[str], Any] = lambda name: getattr(usage, name, 0) or 0
    return (
        g("input_tokens") * p_in
        + g("output_tokens") * p_out
        + g("cache_read_input_tokens") * p_read
        + g("cache_creation_input_tokens") * p_write
    ) / 1e6


def max_tokens_for(model_id: Any, max_budget_usd: Any) -> Any:
    if not max_budget_usd:
        return DEFAULT_TOKENS
    p_out = PRICES.get(model_id, PRICES["claude-opus-5-5"])[1]
    return int(min(MAX_TOKENS, max(MIN_TOKENS, max_budget_usd / p_out * 1e6 * 0.5)))


# ---------- errors ----------
def translate(model: Any, exc: Any, timeout: Any) -> Any:
    """LLMError worded for retry.classify_error: infra (retry), timeout, budget/permanent (never),
    content."""
    import anthropic

    if isinstance(exc, anthropic.APITimeoutError):
        return LLMError(f"{model}: timeout after {timeout}s")
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMError(f"{model}: connection error ({type(exc).__name__}): {str(exc)[:160]}")
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError(f"{model}: rate limit (429): {str(exc)[:160]}")
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return LLMError(f"{model}: api key rejected ({exc.status_code}): {str(exc)[:160]}")
    if isinstance(exc, anthropic.APIStatusError):
        text = str(exc)[:240]
        if exc.status_code == 529 or exc.status_code >= 500:
            return LLMError(
                f"{model}: service unavailable / overloaded ({exc.status_code}): {text}"
            )
        if "credit balance" in text.lower():
            return LLMError(f"{model}: credit balance is too low: {text}")
        return LLMError(f"{model}: api error {exc.status_code}: {text}")
    return LLMError(f"{model}: {type(exc).__name__}: {str(exc)[:200]}")
