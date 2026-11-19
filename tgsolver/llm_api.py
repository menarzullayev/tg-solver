"""Anthropic Messages API backend for `llm.run` (owner's decision 2026-11-19: the `claude -p` weekly limit ran low).

Same contract as the CLI path: a system prompt, one user turn (images + text) and a JSON schema in, a dict that matches
the schema out; `llm.record_usage` gets what the call spent. What differs:
- the key comes from the environment (`TG_SOLVER_ANTHROPIC_API_KEY`) or a user-only file, never from the config;
- a DAILY spend ceiling (`api_daily_budget_usd`, default 15) stops calls with "budget exceeded", which `retry` never
  retries (an API key has no weekly limit that stops it, so this is the only brake);
- the per-call guard `max_budget_usd` becomes a `max_tokens` cap (thinking tokens count against it);
- every failure is worded so that `retry.classify_error` puts it in the right class.
"""
import base64
import copy
import datetime
import json
import os
import threading
import time
from pathlib import Path

from . import llm
from .llm import LLMError

MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "fable": "claude-fable-5-2"}
# USD per million tokens: input, output, cache read, cache write (5 min). Source: the claude-api skill, cached 2026-11-03.
PRICES = {"claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125), "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
          "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0), "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0)}
# Structured outputs reject these keywords (the SDKs strip them and validate client-side).
UNSUPPORTED = {"minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
               "minItems", "maxItems", "uniqueItems", "pattern", "default", "examples", "format", "title"}
MIN_TOKENS, MAX_TOKENS, DEFAULT_TOKENS = 4096, 32000, 16000
DEFAULT_DAILY_BUDGET = 15.0

_lock = threading.Lock()
_state = {"data_dir": None, "key_file": None, "daily_budget": DEFAULT_DAILY_BUDGET, "client": None}


def configure(data_dir, key_file=None, daily_budget=None):
    with _lock:
        _state.update(data_dir=Path(data_dir), key_file=Path(key_file) if key_file else None,
                      daily_budget=DEFAULT_DAILY_BUDGET if daily_budget is None else float(daily_budget), client=None)


def api_key():
    key = (os.environ.get("TG_SOLVER_ANTHROPIC_API_KEY") or "").strip()
    if key:
        return key
    path = _state["key_file"] or (Path(_state["data_dir"]) / "anthropic_api_key" if _state["data_dir"] else None)
    if path and Path(path).exists():
        return Path(path).read_text(encoding="ascii", errors="ignore").strip()
    return ""


def client():
    with _lock:
        if _state["client"] is None:
            key = api_key()
            if not key:
                raise LLMError("api key rejected: no key (set TG_SOLVER_ANTHROPIC_API_KEY or put it in anthropic_api_key)")
            import anthropic
            _state["client"] = anthropic.Anthropic(api_key=key, max_retries=0)    # tg-solver's own retry queue decides
        return _state["client"]


# ---------- schema ----------
def strict_schema(schema):
    """A copy of `schema` that structured outputs accept: every object closed (`additionalProperties: false`), the
    unsupported keywords removed. Property NAMES are never touched, only schema nodes."""
    def walk(node):
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        out = {}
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


# ---------- daily spend ----------
def _spend_path():
    return Path(_state["data_dir"]) / "api_spend.json" if _state["data_dir"] else None


def _today():
    return datetime.date.today().isoformat()


def spent_today():
    path = _spend_path()
    if not path or not path.exists():
        return 0.0
    try:
        return float(json.loads(path.read_text(encoding="utf-8")).get(_today(), 0.0))
    except (ValueError, OSError):
        return 0.0


def book(cost):
    path = _spend_path()
    if not path or not cost:
        return
    with _lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (ValueError, OSError):
            data = {}
        data = {d: v for d, v in data.items() if d >= (datetime.date.today() - datetime.timedelta(days=30)).isoformat()}
        data[_today()] = round(float(data.get(_today(), 0.0)) + cost, 6)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)


def check_budget(model):
    limit = _state["daily_budget"]
    if limit and spent_today() >= limit:
        raise LLMError(f"{model}: budget exceeded (daily API budget ${limit:g} reached, spent ${spent_today():.2f})")


# ---------- cost ----------
def cost_of(model_id, usage):
    p_in, p_out, p_read, p_write = PRICES.get(model_id, PRICES["claude-opus-5-5"])
    g = lambda name: getattr(usage, name, 0) or 0
    return (g("input_tokens") * p_in + g("output_tokens") * p_out + g("cache_read_input_tokens") * p_read
            + g("cache_creation_input_tokens") * p_write) / 1e6


def max_tokens_for(model_id, max_budget_usd):
    if not max_budget_usd:
        return DEFAULT_TOKENS
    p_out = PRICES.get(model_id, PRICES["claude-opus-5-5"])[1]
    return int(min(MAX_TOKENS, max(MIN_TOKENS, max_budget_usd / p_out * 1e6 * 0.5)))


# ---------- errors ----------
def translate(model, exc, timeout):
    """LLMError worded for retry.classify_error: infra (retry), timeout, budget/permanent (never), content."""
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
            return LLMError(f"{model}: service unavailable / overloaded ({exc.status_code}): {text}")
        if "credit balance" in text.lower():
            return LLMError(f"{model}: credit balance is too low: {text}")
        return LLMError(f"{model}: api error {exc.status_code}: {text}")
    return LLMError(f"{model}: {type(exc).__name__}: {str(exc)[:200]}")


# ---------- the call ----------
def run(model, system, text, schema, images=(), timeout=600, effort=None, max_budget_usd=None):
    if effort is not None and effort not in llm.EFFORTS:
        raise LLMError(f"{model}: unknown effort {effort!r}")
    model_id = MODELS.get(model, model)
    check_budget(model)
    content = []
    for path in images:
        path = Path(path)
        data = path.read_bytes()
        content.append({"type": "image", "source": {"type": "base64", "media_type": llm.media_type(data, path.suffix),
                                                    "data": base64.b64encode(data).decode()}})
    content.append({"type": "text", "text": text})
    output_config = {"format": {"type": "json_schema", "schema": strict_schema(schema)}}
    if effort:
        output_config["effort"] = effort
    kwargs = dict(model=model_id, max_tokens=max_tokens_for(model_id, max_budget_usd),
                  system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                  messages=[{"role": "user", "content": content}], output_config=output_config)
    deadline = time.monotonic() + timeout
    message = None
    try:
        with client().with_options(timeout=timeout).messages.stream(**kwargs) as stream:
            for _event in stream:
                if time.monotonic() > deadline:
                    raise LLMError(f"{model}: timeout after {timeout}s")
            message = stream.get_final_message()
    except LLMError:
        raise
    except Exception as e:                      # the SDK's typed errors; anything else is reported as it is
        raise translate(model, e, timeout) from None
    cost = cost_of(model_id, message.usage)
    u = message.usage
    llm.record_usage({"input": getattr(u, "input_tokens", 0) or 0, "cache_create": getattr(u, "cache_creation_input_tokens", 0) or 0,
                      "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0, "output": getattr(u, "output_tokens", 0) or 0,
                      "cost": cost})
    book(cost)
    if message.stop_reason == "refusal":
        category = getattr(getattr(message, "stop_details", None), "category", None)
        raise LLMError(f"{model}: refusal ({category}); cannot_solve: the model declined the request")
    if message.stop_reason == "max_tokens":
        raise LLMError(f"{model}: output cut at max_tokens={kwargs['max_tokens']} (invalid json, raise the budget)")
    body = "".join(b.text for b in message.content if getattr(b, "type", "") == "text").strip()
    try:
        out = json.loads(body)
    except ValueError:
        raise LLMError(f"{model}: invalid json from the API: {body[:160]!r}") from None
    if not isinstance(out, dict):
        raise LLMError(f"{model}: structured_output is not an object: {body[:160]!r}")
    return out
