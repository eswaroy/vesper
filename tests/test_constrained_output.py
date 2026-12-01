"""Constrained output for the local model's structured calls (top-tier B4).

The local rung (llama-server) turns a JSON schema into a grammar, so its answer can only be an
object of the right shape naming an offered choice. Hosted rungs never receive the schema: their
request stays as it was. No model is run here.
"""

import json
from types import SimpleNamespace

from vesper.core import cascade, interpreter, model_runtime
from vesper.core.enums import Tier


def test_the_schema_reaches_the_local_rung_only(monkeypatch):
    seen = {}

    def local(config, messages, **kwargs):
        seen["local"] = kwargs["extra"]
        return cascade._ProviderOutcome(error="stopped here")  # noqa: SLF001

    def hosted(config, messages, **kwargs):
        seen["hosted"] = kwargs["extra"]
        raise cascade.ProviderError(config.name, "http_500", "stopped here")

    monkeypatch.setattr(cascade, "_try_local", local)
    monkeypatch.setattr(cascade, "stream_chat", hosted)
    vault = SimpleNamespace(require=lambda names: {n: "k" for n in names})
    schema = {"response_format": {"type": "json_schema"}}
    for tier, name in ((Tier.LOCAL, "local"), (Tier.HOSTED, "hosted")):
        config = SimpleNamespace(name=name, model="m", tier=tier, secret_name="vault-name")  # noqa: S106 - a vault entry's name, not a secret
        cascade._try_provider(  # noqa: SLF001
            config, [], vault=vault, gate=None, client=None, on_text=lambda piece: None,
            extra={"max_tokens": 10}, local_extra=schema,
        )  # fmt: skip
    assert seen["local"] == {"max_tokens": 10, **schema}
    assert seen["hosted"] == {"max_tokens": 10}


def test_the_runtime_asks_for_a_schema_on_the_local_rung(monkeypatch):
    captured = {}

    def run_verified(providers, messages, check, **kwargs):
        captured.update(kwargs)
        return None

    monkeypatch.setattr(model_runtime, "run_verified", run_verified)
    governor = SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=["p"], reason=None))
    runtime = model_runtime.ModelRuntime(["p"], None, None, None, governor)
    schema = {"type": "object"}
    runtime.complete([], lambda answer: None, max_tokens=50, schema=schema, schema_name="read")
    assert captured["local_extra"] == {"response_format": {
        "type": "json_schema", "json_schema": {"name": "read", "schema": schema}}}  # fmt: skip
    captured.clear()
    runtime.complete([], lambda answer: None, max_tokens=50)
    assert captured["local_extra"] is None


def _valid(instance, schema):
    """The few schema keywords the readers use, checked by hand (no validator dependency)."""
    if "anyOf" in schema:
        return any(_valid(instance, branch) for branch in schema["anyOf"])
    if isinstance(schema.get("type"), list):
        return any(_valid(instance, {**schema, "type": t}) for t in schema["type"])
    if schema.get("type") == "null":
        return instance is None
    if schema.get("type") == "array":
        if not isinstance(instance, list):
            return False
        if not schema.get("minItems", 0) <= len(instance) <= schema.get("maxItems", len(instance)):
            return False
        return all(_valid(item, schema.get("items", {})) for item in instance)
    if schema.get("type") == "integer" and "enum" not in schema:
        return isinstance(instance, int) and not isinstance(instance, bool)
    if schema.get("type") == "object":
        if not isinstance(instance, dict):
            return False
        if any(key not in instance for key in schema.get("required", ())):
            return False
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False and set(instance) - set(properties):
            return False
        return all(_valid(instance[k], properties[k]) for k in instance if k in properties)
    if "const" in schema:
        return instance == schema["const"]
    if "enum" in schema:
        return instance in schema["enum"]
    if schema.get("type") == "string":
        return isinstance(instance, str) and len(instance) >= schema.get("minLength", 0)
    return True


def test_the_readings_schema_admits_exactly_the_readings_parse_accepts():
    choices = {"doc.convert": SimpleNamespace(input_schema={"properties": {}}),
               "fs.search": SimpleNamespace(input_schema={"properties": {}})}  # fmt: skip
    schema = interpreter.reading_schema(choices)
    good = [
        {"kind": "capability", "capability": "doc.convert", "arguments": {}},
        {"kind": "screen"},
        {"kind": "answer"},
        {"kind": "chat", "reply": "Hello there."},
        {"kind": "wish", "reply": "Not yet."},
    ]
    for reading in good:
        assert _valid(reading, schema), reading
        assert interpreter.parse(json.dumps(reading), "convert it", choices)[0] is not None
    bad = [
        {"kind": "capability", "capability": "app.open"},  # not offered
        {"kind": "chat"},  # no reply
        {"kind": "explain"},  # not a kind
        {"kind": "answer", "note": "extra"},  # nothing else allowed
    ]
    for reading in bad:
        assert not _valid(reading, schema), reading


def test_with_nothing_offered_the_reading_cannot_name_a_capability():
    schema = interpreter.reading_schema({})
    assert not _valid({"kind": "capability", "capability": "doc.convert"}, schema)
    assert _valid({"kind": "answer"}, schema)


def test_the_interpreter_asks_with_its_schema(monkeypatch):
    asked = {}

    class Runtime:
        def complete(self, messages, check, **kwargs):
            asked.update(kwargs)
            return SimpleNamespace(result=None, refused="stopped")

    monkeypatch.setattr(interpreter, "offered", lambda registry, resolution, specs: [])
    interpreter.interpret("tell me a joke please", None, None, Runtime())
    assert asked["schema"] == interpreter.reading_schema({})
    assert asked["schema_name"] == "reading"


# ------------------------------------------------------------------ the mail sort (local only)
MAILS = [
    {"n": 1, "kind": "newsletter", "from": "News", "subject": "Weekly", "text": "A 3B model."},
    {"n": 2, "kind": "mail", "from": "Sam", "subject": "Venue", "text": "Confirm by Friday?"},
    {"n": 3, "kind": "mail", "from": "Ana", "subject": "Thanks", "text": "Thanks!"},
]


def test_the_mail_sorts_schema_admits_one_item_per_message_of_its_kind():
    from vesper.capabilities.models.triage import read_answer, triage_mail

    schema = triage_mail.schema({"messages": MAILS})
    good = {"items": [
        {"n": 1, "summary": "A 3B model."},
        {"n": 2, "action": "Confirm the venue for Sam", "due": "by Friday"},
        {"n": 3, "action": None, "due": None},
    ]}  # fmt: skip
    assert _valid(good, schema)
    read_answer(json.dumps(good), MAILS)  # what the grammar allows, the parser reads
    for bad in (
        [{"n": 1, "summary": "x"}, {"n": 2, "action": None, "due": None}],  # bare list
        {"items": [{"n": 9, "summary": "x"}]},  # no such message
        {"items": [{"n": 1, "action": "Reply", "due": None}]},  # a newsletter has no action
        {"items": [{"n": 2, "summary": "x"}]},  # a mail has no summary
        {"items": [], "note": "extra"},
    ):
        assert not _valid(bad, schema), bad


def test_the_executor_hands_a_handlers_schema_to_the_runtime():
    from vesper.core.executor import _constraints

    assert _constraints(SimpleNamespace(), {}) == {}
    handler = SimpleNamespace(schema=lambda params: {"type": "object", "n": len(params)},
                              schema_name="sort")  # fmt: skip
    assert _constraints(handler, {"a": 1}) == {
        "schema": {"type": "object", "n": 1}, "schema_name": "sort"}  # fmt: skip


# ------------------------------------------------------------------ extraction
def test_the_extraction_schema_holds_each_asked_parameter_to_its_type_or_null():
    from vesper.core import extractor

    properties = {"title": {"type": "string"}, "count": {"type": "integer"},
                  "format": {"type": "string", "enum": ["docx", "pdf"]}}  # fmt: skip
    schema = extractor.extraction_schema(properties, ["title", "count", "format"])
    assert _valid({"title": "Q3 plan", "count": 3, "format": "pdf"}, schema)
    assert _valid({"title": None, "count": None, "format": None}, schema)
    for bad in (
        {"title": "x", "count": "three", "format": None},  # not a whole number
        {"title": "x", "count": 1, "format": "odt"},  # not one of the enum
        {"title": "x", "count": 1},  # every asked name answered, if only by null
        {"title": "x", "count": 1, "format": None, "path": "C:/x"},
    ):  # nothing else
        assert not _valid(bad, schema), bad


def test_extraction_asks_with_its_schema():
    from vesper.core import extractor

    asked = {}

    class Runtime:
        def complete(self, messages, check, **kwargs):
            asked.update(kwargs)
            return SimpleNamespace(result=None, refused="stopped")

    spec = SimpleNamespace(input_schema={"properties": {"title": {"type": "string"}}})
    extractor.extract_with_model(spec, "a note called plans", ["title"], Runtime())
    assert asked["schema"] == extractor.extraction_schema(spec.input_schema["properties"],
                                                          ["title"])  # fmt: skip
    assert asked["schema_name"] == "parameters"
