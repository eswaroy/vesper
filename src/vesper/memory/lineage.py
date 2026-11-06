"""Content-free trace dependencies for current-memory context and transitive erasure."""

import json
from collections import defaultdict, deque
from typing import Any

MAX_CONTEXT_ANCESTORS = 2000
_META = """SELECT id, parent_id, matched_capability, executed,
 json_extract(decision_detail, '$.facts.surfaced') AS fact_ids,
 json_extract(plan_json, '$.conversation.turns') AS turns,
 json_extract(plan_json, '$.conversation.earlier') AS earlier,
 json_extract(plan_json, '$.cache.source') AS cache_source,
 json_extract(plan_json, '$.past.sources') AS past_sources,
 json_extract(plan_json, '$.past.turns') AS past_chunks,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END,
 '$.communication_sources') AS communication_sources,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END,
 '$.experiment_sources') AS experiment_sources,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END,
 '$.agent_sources') AS agent_sources,
 json_extract(decision_detail, '$.communications.sources') AS communication_inputs,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END, '$.fact_id')
 AS made_fact,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END, '$.already')
 AS read_fact,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END, '$.fact_root')
 AS fact_root,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END, '$.fact_scope')
 AS fact_scope,
 json_extract(CASE WHEN json_valid(output_text) THEN output_text ELSE '{}' END, '$.project_id')
 AS made_project
 FROM traces
"""


def array(value: Any) -> list:
    try:
        result = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return []
    return result if isinstance(result, list) else []


def references(row: Any) -> set[str]:
    return {
        v
        for v in [
            *array(row["turns"]),
            *array(row["earlier"]),
            *array(row["past_sources"]),
            *array(row["communication_sources"]),
            *array(row["experiment_sources"]),
            *array(row["agent_sources"]),
            *array(row["communication_inputs"]),
            row["cache_source"],
        ]
        if isinstance(v, str) and v
    }


def memory_operation(row: Any) -> bool:
    return row["matched_capability"] == "memory.remember" or (row["executed"] or "").startswith(
        "maintenance.memory."
    )


def fact_dependencies(row: Any) -> list[Any]:
    """A duplicate read depends on a fact without becoming its creator."""
    values = array(row["fact_ids"])
    if memory_operation(row) and row["read_fact"] is not None:
        values.append(row["read_fact"])
    return values


def made_fact(row: Any) -> int | None:
    value = row["made_fact"]
    return value if memory_operation(row) and type(value) is int else None


def invalid_context(conn: Any, ids: set[str], valid_facts: frozenset[int]) -> set[str]:
    """Follow only these candidate turns' recorded context, bounded; missing ancestry fails shut.

    No raw request, answer or parameter is selected. Reaching the limit with unresolved
    ancestry drops dependent context instead of assuming an old fact is still applicable.
    """
    pending = set(ids)
    rows: dict[str, Any] = {}
    missing: set[str] = set()
    children: dict[str, str] = {}
    overflow: set[str] = set()
    while pending and len(rows) + len(missing) < MAX_CONTEXT_ANCESTORS:
        batch = sorted(pending)[: min(400, MAX_CONTEXT_ANCESTORS - len(rows) - len(missing))]
        pending.difference_update(batch)
        found = {
            row["id"]: row
            for row in conn.execute(
                _META + " WHERE id IN (" + ",".join("?" for _ in batch) + ")", batch
            )
        }
        rows.update(found)
        missing.update(set(batch) - set(found))
        for row in found.values():
            pending.update(references(row) - rows.keys() - missing)
        if found:
            marks = ",".join("?" for _ in found)
            contained = conn.execute(
                f"SELECT id, parent_id FROM traces WHERE parent_id IN ({marks}) LIMIT ?",  # noqa: S608 - placeholders only; IDs bound
                [*found, MAX_CONTEXT_ANCESTORS + 1],
            ).fetchall()
            if len(contained) > MAX_CONTEXT_ANCESTORS:
                overflow.update(found)
            for child, parent in contained[:MAX_CONTEXT_ANCESTORS]:
                children[child] = parent
                if child not in rows and child not in missing:
                    pending.add(child)
    invalid = missing | pending | overflow
    dependents: dict[str, set[str]] = defaultdict(set)
    for child, parent in children.items():
        dependents[child].add(parent)
    for identity, row in rows.items():
        if array(row["past_chunks"]) and not array(row["past_sources"]):
            invalid.add(identity)  # legacy past answer lacks source ancestry to validate
        if any(type(v) is not int or v not in valid_facts for v in fact_dependencies(row)):
            invalid.add(identity)
        written = made_fact(row)
        if written is not None and written not in valid_facts:
            invalid.add(identity)
        for source in references(row):
            dependents[source].add(identity)
    work = deque(invalid)
    while work:
        for child in dependents[work.popleft()] - invalid:
            invalid.add(child)
            work.append(child)
    return invalid & ids


def request_tree(
    conn: Any,
    roots: set[str],
    fact_links: list[dict] | None = None,
    chunk_origins: dict[str, str] | None = None,
) -> list[str]:
    """Trace children, fact versions and answers actually derived from them; no text matching.

    This runs only on explicit erasure/retention, not the request path. The fact store's
    origin IDs bridge a crash before the result row's fact ID was committed.
    """
    rows = {r["id"]: r for r in conn.execute(_META)}
    edges: dict[str, set[str]] = defaultdict(set)
    families: dict[int, set[str]] = defaultdict(set)
    producers: dict[int, set[str]] = defaultdict(set)
    projects: dict[int, set[str]] = defaultdict(set)
    scoped: dict[int, set[str]] = defaultdict(set)
    for identity, row in rows.items():
        if row["parent_id"]:
            edges[row["parent_id"]].add(identity)
            edges[identity].add(row["parent_id"])  # the parent result contains its step's data
        for source in references(row):
            edges[source].add(identity)
        for chunk in array(row["past_chunks"]):
            if source := (chunk_origins or {}).get(chunk):
                edges[source].add(identity)
        if (written := made_fact(row)) is not None:
            root = row["fact_root"] or written
            families[root].add(identity)
            producers[written].add(identity)
            if row["fact_scope"]:
                scoped[row["fact_scope"]].add(identity)
        if row["made_project"] and row["matched_capability"] == "project.switch":
            projects[row["made_project"]].add(identity)
    for link in fact_links or ():
        if source := link["source_trace_id"]:
            families[link["root_id"]].add(source)
            producers[link["id"]].add(source)
            if link["project_id"] is not None:
                scoped[link["project_id"]].add(source)
    for members in families.values():
        anchor = min(members)
        for member in members:
            edges[anchor].add(member)
            edges[member].add(anchor)
    for identity, row in rows.items():
        for fact in fact_dependencies(row):
            for source in producers.get(fact, ()):
                edges[source].add(identity)
    for project, sources in projects.items():
        for source in sources:
            edges[source].update(scoped.get(project, ()))
    found = set(roots)
    pending = deque(roots)
    while pending:
        for child in edges[pending.popleft()] - found:
            found.add(child)
            pending.append(child)
    return sorted(found & rows.keys())


def fact_requests(conn: Any, facts: set[int]) -> set[str]:
    """Source/derived trace IDs for an explicitly forgotten memory family, no content reads."""
    return {
        r["id"]
        for r in conn.execute(_META)
        if made_fact(r) in facts or any(i in facts for i in fact_dependencies(r))
    }
