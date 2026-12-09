"""DECISION-008: the Messages API backend of llm.run (config "llm": "api"). No network: the SDK client is a fake."""

import json
import types
from pathlib import Path

import anthropic
import httpx2 as httpx
import pytest

from tgsolver.modules.solve.domain import llm_api_rules
from tgsolver.modules.solve.domain.llm_errors import LLMError
from tgsolver.modules.solve.infrastructure import llm, llm_api
from tgsolver.modules.storage.domain import retry_policy

SCHEMA = {
    "type": "object",
    "required": ["verdict", "items"],
    "properties": {
        "verdict": {"type": "string", "enum": ["a", "b"], "minLength": 1},
        "items": {
            "type": "array",
            "minItems": 0,
            "items": {
                "type": "object",
                "required": ["n"],
                "properties": {
                    "n": {"type": "integer", "minimum": 1, "maximum": 9},
                    "minimum": {"type": "string"},
                },
            },
        },
    },
}


class Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class Msg:
    def __init__(self, body, stop="end_turn", usage=None, category=None):
        self.content = [Block(body)]
        self.stop_reason = stop
        self.stop_details = types.SimpleNamespace(category=category)
        self.usage = usage or types.SimpleNamespace(
            input_tokens=1000,
            output_tokens=500,
            cache_read_input_tokens=2000,
            cache_creation_input_tokens=3000,
        )


class Stream:
    def __init__(self, owner, kwargs):
        self.owner, self.kwargs = owner, kwargs

    def __enter__(self):
        self.owner.calls.append(self.kwargs)
        if self.owner.error:
            raise self.owner.error
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(["e1", "e2"])

    def get_final_message(self):
        return self.owner.message


class Fake:
    def __init__(self, message=None, error=None):
        self.calls, self.options, self.message, self.error = (
            [],
            [],
            message or Msg('{"verdict": "a", "items": []}'),
            error,
        )
        self.messages = self

    def with_options(self, **kw):
        self.options.append(kw)
        return self

    def stream(self, **kwargs):
        return Stream(self, kwargs)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_SOLVER_ANTHROPIC_API_KEY", raising=False)
    llm.configure({"llm": "api", "api_daily_budget_usd": 1.0}, tmp_path)
    fake = Fake()
    llm_api._state["client"] = fake
    yield fake
    llm.configure({"llm": "cli"}, tmp_path)
    llm_api._state["client"] = None


def run(**kw):
    return llm.run(kw.pop("model", "sonnet"), "SYSTEM", "hello", SCHEMA, **kw)


# ---------- request shape ----------
def test_the_request_uses_the_model_alias_cached_system_schema_and_effort(api):
    out = run(effort="medium", max_budget_usd=1.0)
    assert out == {"verdict": "a", "items": []}
    call = api.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["system"] == [
        {"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}
    ]
    assert call["output_config"]["effort"] == "medium"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["messages"] == [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]
    for banned in (
        "temperature",
        "top_p",
        "top_k",
        "thinking",
        "tool_choice",
    ):  # 400 on the 5.5 models
        assert banned not in call
    assert api.options[0]["timeout"] == 600


@pytest.mark.parametrize(
    "alias, model",
    [
        ("haiku", "claude-haiku-5-5"),
        ("opus", "claude-opus-5-5"),
        ("claude-opus-5-5", "claude-opus-5-5"),
    ],
)
def test_model_aliases(api, alias, model):
    run(model=alias)
    assert api.calls[0]["model"] == model


def test_no_effort_means_the_models_default(api):
    run()
    assert "effort" not in api.calls[0]["output_config"]


def test_an_unknown_effort_fails_loudly(api):
    with pytest.raises(LLMError, match="unknown effort"):
        run(effort="turbo")
    assert api.calls == []


def test_images_go_in_as_base64_before_the_text(api, tmp_path):
    png = tmp_path / "a.jpg"
    png.write_bytes(bytes([0x89]) + b"PNG\r\n\x1a\n" + b"x" * 10)  # a PNG under a .jpg name
    run(images=[png])
    parts = api.calls[0]["messages"][0]["content"]
    assert parts[0]["type"] == "image" and parts[0]["source"]["media_type"] == "image/png"
    assert parts[-1] == {"type": "text", "text": "hello"}


@pytest.mark.parametrize(
    "budget, model, expected",
    [
        (None, "claude-opus-5-5", 16000),
        (1.0, "claude-opus-5-5", 25000),
        (1.0, "claude-sonnet-5-5", 32000),
        (0.01, "claude-haiku-5-5", 10000),
        (0.0001, "claude-opus-5-5", 4096),
    ],
)
def test_the_budget_guard_becomes_a_max_tokens_cap(budget, model, expected):
    assert llm_api_rules.max_tokens_for(model, budget) == expected


# ---------- schema ----------
def test_strict_schema_closes_objects_and_drops_unsupported_keywords():
    s = llm_api_rules.strict_schema(SCHEMA)
    assert s["additionalProperties"] is False
    item = s["properties"]["items"]["items"]
    assert item["additionalProperties"] is False
    assert (
        "minLength" not in s["properties"]["verdict"] and "minItems" not in s["properties"]["items"]
    )
    assert "minimum" not in item["properties"]["n"] and "maximum" not in item["properties"]["n"]
    assert "minimum" in item["properties"]  # a property that is NAMED "minimum" stays
    assert s["properties"]["verdict"]["enum"] == ["a", "b"]
    assert "minLength" in SCHEMA["properties"]["verdict"]  # the original is not touched


def test_every_service_schema_is_accepted_in_shape():
    from tgsolver import service
    from tgsolver.modules.solve.domain.langcheck_rules import LANG_FIX_SCHEMA

    for sch in (
        service.TRIAGE_SCHEMA,
        service.FIRST_LOOK_SCHEMA,
        service.SOLVE_SCHEMA,
        service.VERIFY_SCHEMA,
        service.REPAIR_SCHEMA,
        LANG_FIX_SCHEMA,
    ):
        text = json.dumps(llm_api_rules.strict_schema(sch))
        for bad in (
            "minLength",
            "maxLength",
            '"pattern"',
            "minItems",
            "maxItems",
            "exclusiveMinimum",
        ):
            assert bad not in text


# ---------- usage and cost ----------
def test_usage_and_cost_are_recorded(api):
    run()
    u = llm.usage_here()
    assert (u["input"], u["output"], u["cache_read"], u["cache_create"]) == (1000, 500, 2000, 3000)
    # sonnet 5.5: 1000*2 + 500*10 + 2000*0.10 + 3000*2.5 per million
    assert u["cost"] == pytest.approx((2000 + 5000 + 200 + 7500) / 1e6)


def test_spend_is_booked_per_day_and_stops_the_calls_at_the_ceiling(api):
    for _ in range(3):
        run(model="opus")
        assert llm_api.spent_today() > 0
    llm_api._state["daily_budget"] = llm_api.spent_today() - 0.000001
    n = len(api.calls)
    with pytest.raises(LLMError, match="budget exceeded"):
        run()
    assert len(api.calls) == n  # no request left the machine
    assert (
        retry_policy.classify_error("haiku: budget exceeded (daily API budget $1 reached)")
        == "budget"
    )


# ---------- results ----------
def test_a_refusal_is_a_content_failure_and_still_booked(api):
    api.message = Msg('{"verdict": "a", "items": []}', stop="refusal", category="cyber")
    with pytest.raises(LLMError, match="refusal") as e:
        run()
    assert retry_policy.classify_error(e.value) == "content"
    assert llm.usage_here()["cost"] > 0


def test_a_cut_answer_is_reported_not_parsed(api):
    api.message = Msg('{"verdict": "a", "it', stop="max_tokens")
    with pytest.raises(LLMError, match="max_tokens"):
        run()


@pytest.mark.parametrize("body", ["not json", "[1, 2]", ""])
def test_a_body_that_is_not_an_object_is_an_error(api, body):
    api.message = Msg(body)
    with pytest.raises(LLMError, match="invalid json|not an object"):
        run()


# ---------- errors wear the words retry_policy.classify_error reads ----------
def _resp(code):
    return httpx.Response(
        code, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"), json={}
    )


@pytest.mark.parametrize(
    "error, cls",
    [
        (anthropic.RateLimitError("slow down", response=_resp(429), body=None), "infra"),
        (anthropic.InternalServerError("overloaded", response=_resp(529), body=None), "infra"),
        (anthropic.InternalServerError("boom", response=_resp(500), body=None), "infra"),
        (anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), "infra"),
        (anthropic.APITimeoutError(request=httpx.Request("POST", "https://x")), "timeout"),
        (anthropic.AuthenticationError("bad key", response=_resp(401), body=None), "permanent"),
        (anthropic.PermissionDeniedError("no", response=_resp(403), body=None), "permanent"),
        (
            anthropic.BadRequestError(
                "Your credit balance is too low to access the Anthropic API",
                response=_resp(400),
                body=None,
            ),
            "permanent",
        ),
        (
            anthropic.BadRequestError("messages: bad shape", response=_resp(400), body=None),
            "content",
        ),
    ],
)
def test_errors_are_classified_for_the_retry_queue(api, error, cls):
    api.error = error
    with pytest.raises(LLMError) as e:
        run(model="opus")
    assert retry_policy.classify_error(e.value) == cls, str(e.value)
    assert str(e.value).startswith("opus:")


def test_the_overall_deadline_is_enforced(api, monkeypatch):
    t = iter([0, 0, 1000, 1000, 1000])
    monkeypatch.setattr(llm_api.time, "monotonic", lambda: next(t))
    with pytest.raises(LLMError, match="timeout after 5s") as e:
        run(model="haiku", timeout=5)
    assert retry_policy.classify_error(e.value) == "timeout"


# ---------- key and mode ----------
def test_no_key_is_a_permanent_error(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_SOLVER_ANTHROPIC_API_KEY", raising=False)
    llm.configure({"llm": "api"}, tmp_path)
    llm_api._state["client"] = None
    try:
        with pytest.raises(LLMError, match="api key rejected") as e:
            llm.run("haiku", "s", "t", SCHEMA)
        assert retry_policy.classify_error(e.value) == "permanent"
    finally:
        llm.configure({"llm": "cli"}, tmp_path)


def test_the_key_is_read_from_the_user_file_and_never_from_the_config(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_SOLVER_ANTHROPIC_API_KEY", raising=False)
    (tmp_path / "anthropic_api_key").write_text("sk-ant-api03-test\n", encoding="ascii")
    llm.configure({"llm": "api", "api_key": "sk-ant-api03-IN-CONFIG"}, tmp_path)
    try:
        assert llm_api.api_key() == "sk-ant-api03-test"
        monkeypatch.setenv("TG_SOLVER_ANTHROPIC_API_KEY", "sk-ant-api03-env")
        assert llm_api.api_key() == "sk-ant-api03-env"
    finally:
        llm.configure({"llm": "cli"}, tmp_path)


def test_the_default_mode_is_the_cli_and_a_bad_mode_is_refused(tmp_path):
    llm.configure({}, tmp_path)
    assert llm.MODE == "cli"
    with pytest.raises(LLMError, match="must be"):
        llm.configure({"llm": "gpt"}, tmp_path)
    llm.configure({}, tmp_path)


def test_with_the_fallback_a_failed_api_call_runs_claude_p(api, monkeypatch):
    api.error = anthropic.RateLimitError("slow", response=_resp(429), body=None)
    llm.configure({"llm": "api", "llm_fallback_cli": True}, Path(llm_api._state["data_dir"]))
    llm_api._state["client"] = api
    monkeypatch.setattr(llm, "run_cli", lambda *a, **k: {"verdict": "b", "items": []})
    assert run() == {"verdict": "b", "items": []}


def test_without_the_fallback_the_error_surfaces(api, monkeypatch):
    api.error = anthropic.RateLimitError("slow", response=_resp(429), body=None)
    monkeypatch.setattr(llm, "run_cli", lambda *a, **k: pytest.fail("the CLI must not run"))
    with pytest.raises(LLMError, match="rate limit"):
        run()


# ---------- big nested items (the figure spec) ----------
BIG = {
    "type": "object",
    "required": ["a", "b"],
    "properties": {
        "a": {"type": "string"},
        "b": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["k" + str(i) for i in range(60)],
                "properties": {"k" + str(i): {"type": "string"} for i in range(60)},
            },
        },
    },
}
OUTER = {
    "type": "object",
    "required": ["status", "figures"],
    "properties": {
        "status": {"type": "string"},
        "figures": {"type": "array", "items": BIG},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}


def test_big_array_items_are_packed_into_json_strings_with_the_schema_in_the_description():
    packed, paths = llm_api_rules.pack_schema(OUTER)
    assert [p for p, _ in paths] == [["figures"]]
    assert packed["properties"]["figures"]["items"]["type"] == "string"
    assert '"required"' in packed["properties"]["figures"]["items"]["description"]
    assert packed["properties"]["tags"]["items"] == {"type": "string"}  # small items stay
    assert (
        OUTER["properties"]["figures"]["items"]["type"] == "object"
    )  # the original is not touched


def test_small_schemas_are_not_packed():
    assert llm_api_rules.pack_schema(SCHEMA)[1] == []


def test_packed_items_are_decoded_and_checked_against_the_original_schema():
    _, paths = llm_api_rules.pack_schema(OUTER)
    good = json.dumps({"a": "x", "b": [{"k" + str(i): "v" for i in range(60)}]})
    out = llm_api_rules.unpack({"status": "ok", "figures": [good]}, paths, "opus")
    assert out["figures"][0]["a"] == "x"
    with pytest.raises(LLMError, match="invalid json inside figures"):
        llm_api_rules.unpack({"status": "ok", "figures": ["{not json"]}, paths, "opus")
    with pytest.raises(LLMError, match="schema mismatch inside figures"):
        llm_api_rules.unpack({"status": "ok", "figures": [json.dumps({"a": 1})]}, paths, "opus")


def test_run_sends_the_packed_schema_and_returns_decoded_figures(api):
    good = json.dumps({"a": "x", "b": []})
    api.message = Msg(json.dumps({"status": "ok", "figures": [good]}))
    out = llm.run("sonnet", "S", "t", OUTER)
    assert out["figures"] == [{"a": "x", "b": []}]
    sent = api.calls[0]["output_config"]["format"]["schema"]
    assert (
        sent["properties"]["figures"]["items"]["type"] == "string"
        and sent["additionalProperties"] is False
    )


def test_the_real_service_schema_packs_only_the_figures():
    from tgsolver import service

    packed, paths = llm_api_rules.pack_schema(service.SOLVE_SCHEMA)
    assert [p for p, _ in paths] == [["figures"]]
    # 8.2k since the scheme kinds of DECISION-009 (2026-11-20); that schema compiled on the real API the same day
    assert len(json.dumps(llm_api_rules.strict_schema(packed))) < 9000


def test_a_required_property_the_model_dropped_is_filled_in_empty():
    _, paths = (
        llm.pack_schema(OUTER) if hasattr(llm, "pack_schema") else llm_api_rules.pack_schema(OUTER)
    )
    out = llm_api_rules.unpack(
        {"status": "ok", "figures": [json.dumps({"a": "x"})]}, paths, "sonnet"
    )
    assert out["figures"][0] == {"a": "x", "b": []}
    # a wrong type is still a content failure: only absent properties are filled
    with pytest.raises(LLMError, match="schema mismatch inside figures"):
        llm_api_rules.unpack({"status": "ok", "figures": [json.dumps({"a": 5})]}, paths, "sonnet")
