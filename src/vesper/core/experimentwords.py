"""Explicit W11 commands: one bounded request, no inferred file or compute budget."""

import re

CAPABILITIES = (
    "experiments.register",
    "experiments.start",
    "experiments.observe",
    "experiments.compare",
    "experiments.recipe",
    "code.validate_agent_changes",
)
GATES = {"experiment_" + cap.rsplit(".", 1)[1] + "_in_request": cap for cap in CAPABILITIES}


def parse(text):
    patterns = (
        (r'register experiment "([^"\r\n]+)"', CAPABILITIES[0], ("source_path",)),
        (r"start experiment ([1-9][0-9]{0,8})", CAPABILITIES[1], ("experiment_id",)),
        (
            r'record experiment ([1-9][0-9]{0,8}) result "([^"\r\n]+)"',
            CAPABILITIES[2],
            ("experiment_id", "source_path"),
        ),
        (r"compare experiments ([0-9,]+) against ([0-9,]+)", CAPABILITIES[3], ("first", "second")),
        (r"reproduce experiment ([1-9][0-9]{0,8})", CAPABILITIES[4], ("experiment_id",)),
        (
            r'validate agent changes ([1-9][0-9]{0,8})(?: using "([^"\r\n]+)")?',
            CAPABILITIES[5],
            ("run", "acceptance"),
        ),
    )
    for expression, cap, names in patterns:
        match = re.fullmatch(expression, text.strip(), re.I)
        if match is None:
            continue
        params = {k: v for k, v in zip(names, match.groups(), strict=True) if v is not None}
        for name in ("experiment_id", "run"):
            if name in params:
                params[name] = int(params[name])
        if cap == CAPABILITIES[3]:
            for name in ("first", "second"):
                parts = params[name].split(",")
                if len(parts) > 50 or any(not re.fullmatch(r"[1-9][0-9]{0,8}", p) for p in parts):
                    return None
                params[name] = [int(p) for p in parts]
            combined = params["first"] + params["second"]
            if len(set(combined)) != len(combined):
                return None
        return cap, params
    return None
