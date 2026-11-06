"""W11 integrity checks derived from immutable local records."""

from vesper.verify.contract import CheckResult, check
from vesper.verify.goal import Finding, goal_check


@goal_check("coding_acceptance_passed")
def coding_acceptance_passed(result, params, context):
    state = result.get("acceptance", result.get("state", "pending"))
    if state == "passed":
        return [
            Finding(
                "coding_acceptance",
                "the owner acceptance tests passed",
                True,
                "The exact snapshot passed the selected tests in the offline container",
            )
        ]
    return [
        Finding(
            "coding_acceptance",
            "the owner acceptance tests passed",
            None,
            f"Acceptance is {state}. Review the patch and validate it before applying; "
            "an agent's final message does not establish correctness",
            over_to_you=True,
        )
    ]


@check("experiment_record_holds")
def experiment_record_holds(result, params, context):
    from vesper.capabilities.tools.experiments import get

    row = get(params.get("experiment_id") or result.get("experiment_id"))
    valid = row["id"] == result.get("experiment_id")
    if "identity" in result:
        valid &= result["identity"] == row["packet"]["identity"] and row["state"] == "prepared"
    if "receipt_hash" in result:
        valid &= row["observed"] is not None and result["state"] == row["state"]
    if "started" in result:
        submitted = row["submitted"] or {}
        valid &= bool(result["started"]) and row["state"] == "submitted"
        if result["started"]:
            valid &= result["started"][0].get("run_id") == submitted.get("run_id")
    return (
        CheckResult.ok("experiment record matches")
        if valid
        else CheckResult.failed("experiment record differs")
    )


@check("experiment_comparison_holds")
def experiment_comparison_holds(result, params, context):
    from vesper.capabilities.tools.experiments import get
    from vesper.core.experiments import compare

    expected = compare([get(n) for n in params["first"]], [get(n) for n in params["second"]])
    if result.get("comparison") != expected:
        return CheckResult.failed("comparison differs")
    return CheckResult.ok("comparison recomputed")


@check("experiment_recipe_holds")
def experiment_recipe_holds(result, params, context):
    from pathlib import Path

    from vesper.capabilities.tools.experiments import recipe_packet
    from vesper.core.experiments import read_json

    body, _ = read_json(Path(result["artifact"]))
    valid = body == recipe_packet(params["experiment_id"])["recipe"]
    return CheckResult.ok("recipe matches") if valid else CheckResult.failed("recipe differs")


@check("experiment_recipe_packet_holds")
def experiment_recipe_packet_holds(result, params, context):
    from vesper.capabilities.tools.experiments import recipe_packet

    body = result.get("recipe") or {}
    if body != recipe_packet(params["experiment_id"])["recipe"]:
        return CheckResult.failed("recipe packet differs")
    return CheckResult.ok("recipe packet matches immutable inputs")


@check("experiment_recipe_written")
def experiment_recipe_written(result, params, context):
    from pathlib import Path

    from vesper.core.experiments import read_json

    body, _ = read_json(Path(result["artifact"]))
    if body != params["recipe"]:
        return CheckResult.failed("written recipe differs from its packet")
    return CheckResult.ok("recipe bytes match the selected packet")


@check("agent_acceptance_holds")
def agent_acceptance_holds(result, params, context):
    from vesper.core.code_acceptance import require_passed
    from vesper.memory import agentruns

    with agentruns.AgentStore(key=agentruns.store_key()) as store:
        row = store.get(params["run"])
    if row is None or row.validation.get("state") != result.get("state"):
        return CheckResult.failed("acceptance record differs")
    if result["state"] == "passed":
        require_passed(row)
    return CheckResult.ok("acceptance status matches; failed/unavailable does not permit apply")
