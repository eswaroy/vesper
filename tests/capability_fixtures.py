"""A valid spec, and a way to break exactly one thing in it.

Every validation test starts from a spec that passes, so a failure means the rule
under test fired — not that the fixture drifted.
"""

from copy import deepcopy
from typing import Any

VALID_TOOL: dict[str, Any] = {
    "id": "pdf.to_docx",
    "version": "1.2.0",
    "class": "TOOL",
    "status": "ACTIVE",
    "intent": {
        "description": "Convert a PDF file into an editable Word document",
        "examples": [
            "convert this pdf to word",
            "make report.pdf editable",
            "turn the pdf into a docx",
        ],
        "anti_examples": ["extract the text from this pdf", "summarise this pdf"],
        "triggers": [{"regex": r"convert .*\.pdf.*(docx|word)"}],
    },
    "input_schema": {
        "type": "object",
        "required": ["source_path"],
        "properties": {
            "source_path": {"type": "string", "format": "file-path", "must_exist": True},
            "output_path": {"type": "string", "format": "file-path", "default": "<source>.docx"},
            "preserve_layout": {"type": "boolean", "default": True},
        },
    },
    "output_schema": {
        "type": "object",
        "properties": {"artifact": {"type": "file"}, "page_count": {"type": "integer"}},
    },
    "preconditions": [
        {"file_exists": "{source_path}"},
        {"binary_available": "soffice"},
        {"disk_free_mb": 100},
    ],
    "side_effects": "FILESYSTEM_WRITE",
    "reversible": True,
    "confirmation": "AUTO",
    "requires_network": False,
    "requires_secrets": [],
    "cost_model": {
        "money_usd": 0.0,
        "latency_ms_p50": 2200,
        "latency_ms_p95": 6000,
        "runs_local": True,
    },
    "verifier": ["file_exists", "output_non_empty", "output_matches_schema"],
    "handler": {
        "type": "python",
        "entrypoint": "vesper.capabilities.tools.documents:pdf_to_docx",
        "sandbox": True,
        "timeout_s": 120,
    },
}

VALID_COMPOSITE: dict[str, Any] = {
    "id": "project.scaffold_docs",
    "version": "0.1.0",
    "class": "COMPOSITE",
    "intent": {
        "description": "Write a readme and architecture notes for a repository",
        "examples": [
            "write a readme for this project",
            "document the architecture of this codebase",
            "generate documentation for my repository",
        ],
    },
    "input_schema": {
        "type": "object",
        "required": ["repo_path"],
        "properties": {"repo_path": {"type": "string", "format": "dir-path", "must_exist": True}},
    },
    "output_schema": {"type": "object", "properties": {"readme": {"type": "file"}}},
    "side_effects": "FILESYSTEM_WRITE",
    "reversible": True,
    "confirmation": "AUTO",
    "verifier": ["file_exists"],
    "cost_model": {"runs_local": True},
    "steps": [
        {"id": "scan", "capability": "code.context_bundle", "produces": ["bundle"]},
        {"id": "write", "capability": "docx.create_from_markdown", "params": {"text": "$bundle"}},
    ],
}


def tool(**overrides: Any) -> dict[str, Any]:
    """The valid TOOL spec with top-level fields replaced or removed (value ``None``)."""
    data = deepcopy(VALID_TOOL)
    for key, value in overrides.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return data


def composite(**overrides: Any) -> dict[str, Any]:
    data = deepcopy(VALID_COMPOSITE)
    for key, value in overrides.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    return data


def with_intent(**overrides: Any) -> dict[str, Any]:
    """The valid TOOL spec with fields of ``intent`` replaced or removed."""
    intent = deepcopy(VALID_TOOL["intent"])
    for key, value in overrides.items():
        if value is None:
            intent.pop(key, None)
        else:
            intent[key] = value
    return tool(intent=intent)


def with_property(name: str, prop: Any) -> dict[str, Any]:
    """The valid TOOL spec with one input_schema property replaced or removed."""
    schema = deepcopy(VALID_TOOL["input_schema"])
    if prop is None:
        schema["properties"].pop(name, None)
    else:
        schema["properties"][name] = prop
    return tool(input_schema=schema)
