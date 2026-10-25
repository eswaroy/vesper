"""The meta-schema: a malformed spec never becomes a CapabilitySpec.

Each test breaks exactly one thing in a spec that otherwise passes, and asserts
which rule complained. Dispatching the wrong capability is the most damaging
failure in the system; these rules are the first line against it.
"""

import pytest

from capability_fixtures import composite, tool, with_intent, with_property
from vesper.capabilities.spec import (
    CapabilityClass,
    CapabilitySpec,
    Confirmation,
    SpecError,
    Status,
    Trigger,
)
from vesper.core.enums import Sensitivity, SideEffectLevel


def parse(data):
    return CapabilitySpec.from_mapping(data, source="test.yaml")


def problems(data) -> str:
    with pytest.raises(SpecError) as raised:
        parse(data)
    assert raised.value.source == "test.yaml"
    return "\n".join(raised.value.problems)


# ------------------------------------------------------------------ happy paths
def test_a_valid_tool_spec_parses_into_typed_fields():
    spec = parse(tool())
    assert spec.id == "pdf.to_docx"
    assert spec.capability_class is CapabilityClass.TOOL
    assert spec.status is Status.ACTIVE
    assert spec.side_effects is SideEffectLevel.FILESYSTEM_WRITE
    assert spec.confirmation is Confirmation.AUTO
    assert spec.handler.module == "vesper.capabilities.tools.documents"
    assert spec.handler.function == "pdf_to_docx"
    assert spec.cost_model.latency_ms_p95 == 6000
    assert spec.intent.triggers[0].matches("Convert Report.PDF to word please")
    assert spec.resolvable


def test_a_valid_composite_parses_with_steps_and_no_handler():
    spec = parse(composite())
    assert spec.handler is None
    assert [step.id for step in spec.steps] == ["scan", "write"]
    assert spec.steps[0].produces == ("bundle",)


def test_derived_views():
    spec = parse(tool())
    assert spec.required_params == ("source_path",)
    assert spec.param_names == ("source_path", "output_path", "preserve_layout")
    assert spec.defaults == {"output_path": "<source>.docx", "preserve_layout": True}


def test_every_problem_is_reported_at_once():
    broken = tool(id="Bad ID", version="1.2", verifier=[])
    assert len(problems(broken).splitlines()) == 3


# ------------------------------------------------------------------ identity
@pytest.mark.parametrize("bad", ["PDF.to_docx", "pdf", "pdf.to-docx", "pdf.to_docx.v2", ""])
def test_id_must_be_domain_dot_verb_object(bad):
    assert "id" in problems(tool(id=bad))


@pytest.mark.parametrize("bad", ["1.2", "v1.2.0", "1.2.0-rc1", "01.2.0"])
def test_version_must_be_semver(bad):
    assert "semver" in problems(tool(version=bad))


def test_unknown_top_level_field_is_refused():
    assert "unknown field(s): retry_count" in problems(tool(retry_count=3))


@pytest.mark.parametrize("field", ["id", "version", "class", "intent", "input_schema", "verifier"])
def test_required_fields_are_required(field):
    assert problems(tool(**{field: None}))


# ------------------------------------------------------------------ intent
def test_too_few_examples():
    assert "at least 3 needed" in problems(with_intent(examples=["convert this pdf to word"]))


def test_duplicate_examples():
    assert "duplicates" in problems(with_intent(examples=["a pdf", "a pdf", "another pdf"]))


def test_an_example_may_not_also_be_an_anti_example():
    assert "both examples and anti_examples" in problems(
        with_intent(anti_examples=["convert this pdf to word"])
    )


def test_trigger_regex_must_compile():
    assert "invalid regex" in problems(with_intent(triggers=[{"regex": "convert ([a-z"}]))


def test_trigger_must_be_a_regex_mapping():
    assert "must be exactly {regex: ...}" in problems(
        with_intent(triggers=[{"regex": "a", "flags": "i"}])
    )


def test_a_trigger_may_also_need_a_reader_of_the_words_to_find_what_it_reads():
    """2026-10-25: "open camera" is a trigger only when the words name an app installed here."""
    spec = parse(with_intent(triggers=[{"regex": "^open ", "when": "app_opened_in_request"}]))
    assert spec.intent.triggers == (Trigger("^open ", when="app_opened_in_request"),)


def test_only_a_reader_made_to_gate_a_trigger_may_gate_one():
    assert "when" in problems(with_intent(triggers=[{"regex": "a", "when": "url_in_request"}]))


def test_unknown_intent_field():
    assert "intent: unknown field(s): keywords" in problems(with_intent(keywords=["pdf"]))


def test_triggers_are_case_insensitive_but_not_anchored():
    assert Trigger("convert .*pdf").matches("please CONVERT my PDF now")
    assert not Trigger("convert .*pdf").matches("summarise my pdf")


# ------------------------------------------------------------------ schemas
def test_optional_property_without_a_default_is_refused():
    # Without a default the extractor has to invent a value; that is how wrong
    # paths reach a write operation.
    assert "is optional and has no default" in problems(
        with_property("output_path", {"type": "string", "format": "file-path"})
    )


def test_required_must_name_a_real_property():
    broken = tool(
        input_schema={
            "type": "object",
            "required": ["missing"],
            "properties": {"source_path": {"type": "string"}},
        }
    )
    assert "which is not a property" in problems(broken)


def test_property_type_must_be_known():
    assert ".type must be one of" in problems(
        with_property("source_path", {"type": "filepath", "default": "x"})
    )


def test_format_typo_is_refused_because_it_silently_disables_extraction():
    assert "is not a known hint" in problems(
        with_property("source_path", {"type": "string", "format": "filepath"})
    )


def test_must_exist_requires_a_path_format():
    assert "must_exist needs format" in problems(
        with_property("source_path", {"type": "string", "must_exist": True})
    )


def test_output_schema_must_describe_something():
    assert "output_schema.properties" in problems(
        tool(output_schema={"type": "object", "properties": {}})
    )


# ------------------------------------------------------------------ preconditions
def test_unknown_precondition_is_refused_not_ignored():
    assert "unknown precondition 'gpu_available'" in problems(
        tool(preconditions=[{"gpu_available": "cuda"}])
    )


def test_precondition_argument_type_is_checked():
    assert "disk_free_mb needs int" in problems(tool(preconditions=[{"disk_free_mb": "100"}]))


def test_precondition_placeholder_must_name_an_input_property():
    assert "{sauce_path} is not an input_schema property" in problems(
        tool(preconditions=[{"file_exists": "{sauce_path}"}])
    )


# ------------------------------------------------------------------ safety rules
def test_verifier_may_not_be_empty():
    assert "invariant 2" in problems(tool(verifier=[]))


def test_irreversible_must_always_confirm():
    broken = tool(side_effects="IRREVERSIBLE", reversible=False, confirmation="CONFIRM")
    assert "must be ALWAYS_CONFIRM" in problems(broken)


def test_irreversible_may_not_claim_to_be_reversible():
    broken = tool(side_effects="IRREVERSIBLE", reversible=True, confirmation="ALWAYS_CONFIRM")
    assert "reversible is true" in problems(broken)


@pytest.mark.parametrize("field", ["reversible", "confirmation"])
@pytest.mark.parametrize("base", [tool, composite])
def test_reversibility_and_confirmation_have_no_defaults(field, base):
    """Silence used to mean "reversible, never ask", the least safe reading of it."""
    assert f"{field} must be stated explicitly" in problems(base(**{field: None}))


def test_app_state_may_not_be_auto():
    action = tool(**{"class": "ACTION"}, side_effects="APP_STATE", confirmation="AUTO")
    action["handler"] = dict(action["handler"], sandbox=False)
    assert "confirmation may not be AUTO" in problems(action)
    action["confirmation"] = "CONFIRM"
    assert parse(action).confirmation is Confirmation.CONFIRM


def test_network_side_effect_requires_the_network_flag():
    assert "requires_network is false" in problems(
        tool(side_effects="NETWORK", requires_network=False)
    )


def test_a_tool_may_not_declare_action_level_side_effects():
    assert "that is ACTION work" in problems(tool(side_effects="APP_STATE"))


def test_a_networked_capability_may_not_have_a_critical_ceiling():
    broken = tool(requires_network=True, max_sensitivity="CRITICAL")
    assert "sends anything anywhere" in problems(broken)


def test_sensitivity_ceiling_defaults_to_local_everything_network_normal():
    assert parse(tool()).max_sensitivity is Sensitivity.CRITICAL
    networked = parse(
        tool(requires_network=True, side_effects="NETWORK", egress="tools.web:fetch_egress")
    )
    assert networked.max_sensitivity is Sensitivity.NORMAL
    assert networked.allows(Sensitivity.NORMAL)
    assert not networked.allows(Sensitivity.HIGH)


def test_a_networked_capability_must_say_what_it_sends():
    silent = tool(requires_network=True, side_effects="NETWORK")
    assert "egress is required when requires_network is true" in problems(silent)
    assert "egress 'no colon'" in problems(
        tool(requires_network=True, side_effects="NETWORK", egress="no colon")
    )
    assert "requires_network is false" in problems(tool(egress="tools.web:fetch_egress"))


def test_secret_names_must_be_lowercase_identifiers():
    assert "must be a lowercase secret name" in problems(tool(requires_secrets=["GEMINI_API_KEY"]))


# ------------------------------------------------------------------ handler and steps
def test_a_sandboxed_handler_must_live_where_the_sandbox_allowlist_reaches():
    broken = tool(
        handler={"entrypoint": "scripts.convert:run", "sandbox": True},
    )
    assert "outside 'vesper.capabilities.'" in problems(broken)


def test_an_action_may_not_be_sandboxed():
    broken = tool(
        **{"class": "ACTION"},
        handler={"entrypoint": "vesper.capabilities.actions.filesystem:organise", "sandbox": True},
    )
    assert "an ACTION cannot be sandboxed" in problems(broken)


def test_a_model_handler_is_not_sandboxed_code():
    broken = tool(
        **{"class": "MODEL"},
        side_effects="NETWORK",
        requires_network=True,
        max_sensitivity="NORMAL",
        handler={"entrypoint": "vesper.capabilities.models.summarise:run", "sandbox": True},
    )
    assert "it is not sandboxed code" in problems(broken)


@pytest.mark.parametrize("bad", ["documents.pdf_to_docx", "module:", ":function", "mod:fn:extra"])
def test_entrypoint_shape(bad):
    assert "handler.entrypoint" in problems(tool(handler={"entrypoint": bad}))


def test_handler_timeout_must_be_positive():
    assert "positive number of seconds" in problems(
        tool(handler={"entrypoint": "vesper.capabilities.tools.documents:x", "timeout_s": 0})
    )


def test_a_tool_needs_a_handler():
    assert "handler is required" in problems(tool(handler=None))


def test_a_composite_has_steps_not_a_handler():
    broken = composite(handler={"entrypoint": "vesper.capabilities.tools.documents:x"})
    assert "a COMPOSITE has steps, not a handler" in problems(broken)


def test_a_tool_may_not_have_steps():
    assert "only valid on a COMPOSITE" in problems(tool(steps=[{"id": "a", "capability": "b.c"}]))


def test_a_composite_needs_at_least_one_step():
    assert "non-empty steps list" in problems(composite(steps=[]))


def test_duplicate_step_ids_are_refused():
    broken = composite(
        steps=[
            {"id": "scan", "capability": "code.context_bundle"},
            {"id": "scan", "capability": "text.diff_and_merge"},
        ]
    )
    assert "is used twice" in problems(broken)


# ------------------------------------------------------------------ cost model
def test_p95_may_not_be_below_p50():
    assert "latency_ms_p95 must be >=" in problems(
        tool(cost_model={"latency_ms_p50": 5000, "latency_ms_p95": 100})
    )


def test_money_must_not_be_negative():
    assert "money_usd must be a number >= 0" in problems(tool(cost_model={"money_usd": -1}))


def test_unknown_cost_field():
    assert "cost_model: unknown field(s): tokens" in problems(tool(cost_model={"tokens": 100}))


# ------------------------------------------------------------------ smoke test
def test_smoke_test_states_its_call():
    # Phase 6: a fixture and assertions were never enough to run one; the call is declared.
    assert "the call the smoke test makes" in problems(
        tool(smoke_test={"fixture": "tests/fixtures/three_page.pdf", "expect": {"page_count": 3}})
    )


def test_smoke_test_parses():
    spec = parse(
        tool(smoke_test={"fixture": "tests/fixtures/three_page.pdf",
                         "params": {"source_path": "{fixture}"}, "expect": {"page_count": 3}})
    )  # fmt: skip
    assert spec.smoke_test.expect == {"page_count": 3}
    assert spec.smoke_test.params == {"source_path": "{fixture}"}


# ------------------------------------------------------------------ enums and services
def test_an_enum_must_be_a_non_empty_list():
    assert "enum must be a non-empty list" in problems(
        with_property("output_path", {"type": "string", "enum": [], "default": "a"})
    )


def test_an_enum_default_must_be_one_of_its_values():
    assert "is not one of its enum values" in problems(
        with_property("output_path", {"type": "string", "enum": ["a", "b"], "default": "c"})
    )


def test_a_service_precondition_is_known():
    assert parse(tool(preconditions=[{"service_available": "office"}])).preconditions
