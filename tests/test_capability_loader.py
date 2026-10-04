"""Loading specs from disk: what the registry does at startup, and what it refuses.

A capability that cannot be reached is worse than one that does not exist, because
the failure surfaces mid-request. Everything here fails at load instead.
"""

import textwrap

import pytest
import yaml

from capability_fixtures import composite, tool
from vesper.capabilities import loader
from vesper.capabilities.spec import CapabilitySpec, SpecError

# A real, importable, callable target — the loader only checks reachability.
REAL_ENTRYPOINT = "vesper.memory.schema:migrate"


def write(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture
def specs_root(tmp_path):
    root = tmp_path / "specs"
    root.mkdir()
    return root


# ------------------------------------------------------------------ reading files
def test_loads_a_spec_and_records_where_it_came_from(specs_root):
    write(specs_root, "tools/pdf_to_docx.yaml", tool())
    (spec,) = loader.load_specs(specs_root)
    assert spec.id == "pdf.to_docx"
    assert spec.source.replace("\\", "/") == "tools/pdf_to_docx.yaml"


def test_specs_are_sorted_by_id(specs_root):
    write(specs_root, "tools/a.yaml", tool(id="zeta.one"))
    write(specs_root, "tools/b.yaml", tool(id="alpha.two"))
    assert [spec.id for spec in loader.load_specs(specs_root)] == ["alpha.two", "zeta.one"]


def test_yml_and_yaml_are_both_read(specs_root):
    write(specs_root, "tools/a.yml", tool(id="one.a"))
    write(specs_root, "tools/b.yaml", tool(id="two.b"))
    assert len(loader.load_specs(specs_root)) == 2


def test_rollback_copies_in_dot_directories_are_not_registered(specs_root):
    write(specs_root, "tools/current.yaml", tool(version="2.0.0"))
    write(specs_root, ".versions/pdf.to_docx-1.2.0/spec.yaml", tool(version="1.2.0"))
    (spec,) = loader.load_specs(specs_root)
    assert spec.version == "2.0.0"


def test_a_missing_specs_directory_is_an_error_not_an_empty_registry(tmp_path):
    with pytest.raises(FileNotFoundError):
        loader.load_specs(tmp_path / "nope")


def test_the_projects_own_specs_load():
    # Empty today; the moment a spec lands this becomes a real check.
    assert isinstance(loader.load_specs(), tuple)


# ------------------------------------------------------------------ YAML hazards
def test_a_duplicate_yaml_key_is_refused_rather_than_silently_dropped(specs_root):
    # PyYAML keeps the last occurrence. A second `verifier:` would delete every
    # check above it without a word.
    path = specs_root / "broken.yaml"
    path.write_text(
        textwrap.dedent("""
            id: pdf.to_docx
            verifier: [file_exists, docx_opens]
            verifier: []
        """),
        encoding="utf-8",
    )
    with pytest.raises(loader.SpecCollectionError, match="duplicate key"):
        loader.load_specs(specs_root)


def test_invalid_yaml_names_the_file(specs_root):
    (specs_root / "broken.yaml").write_text("id: [unclosed\n", encoding="utf-8")
    with pytest.raises(loader.SpecCollectionError, match="broken.yaml: invalid YAML"):
        loader.load_specs(specs_root)


def test_an_empty_file_is_refused(specs_root):
    (specs_root / "empty.yaml").write_text("\n", encoding="utf-8")
    with pytest.raises(loader.SpecCollectionError, match="file is empty"):
        loader.load_specs(specs_root)


# ------------------------------------------------------------------ across files
def test_two_specs_with_the_same_id_are_refused_and_both_files_are_named(specs_root):
    write(specs_root, "tools/a.yaml", tool())
    write(specs_root, "tools/b.yaml", tool(version="2.0.0"))
    with pytest.raises(loader.SpecCollectionError) as raised:
        loader.load_specs(specs_root)
    (problem,) = raised.value.problems
    assert "duplicate id 'pdf.to_docx'" in problem
    assert "a.yaml" in problem and "b.yaml" in problem


def test_problems_from_every_file_are_reported_together(specs_root):
    # Fixing a set of specs one exception per run is the friction that stops
    # people adding capabilities at all.
    write(specs_root, "tools/a.yaml", tool(id="Bad"))
    write(specs_root, "tools/b.yaml", tool(id="also.bad", verifier=[]))
    with pytest.raises(loader.SpecCollectionError) as raised:
        loader.load_specs(specs_root)
    reported = "\n".join(raised.value.problems).replace("\\", "/")
    assert len(raised.value.problems) == 2
    assert "tools/a.yaml" in reported and "tools/b.yaml" in reported


# ------------------------------------------------------------------ entrypoints
def parse(data):
    return CapabilitySpec.from_mapping(data, source="test.yaml")


def test_resolve_entrypoint_returns_the_function():
    spec = parse(tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    assert callable(loader.resolve_entrypoint(spec))


def test_an_unimportable_module_fails_at_load():
    spec = parse(tool(handler={"entrypoint": "vesper.capabilities.tools.nope:run"}))
    with pytest.raises(SpecError, match="cannot import"):
        loader.resolve_entrypoint(spec)


def test_a_missing_function_fails_at_load():
    spec = parse(tool(handler={"entrypoint": "vesper.memory.schema:not_a_function"}))
    with pytest.raises(SpecError, match="has no attribute"):
        loader.resolve_entrypoint(spec)


def test_a_non_callable_target_fails_at_load():
    spec = parse(tool(handler={"entrypoint": "vesper.memory.schema:SCHEMA_VERSION"}))
    with pytest.raises(SpecError, match="not callable"):
        loader.resolve_entrypoint(spec)


def test_resolving_a_composite_says_it_has_no_handler():
    with pytest.raises(SpecError, match="has no handler"):
        loader.resolve_entrypoint(parse(composite()))


def test_check_handlers_reports_every_broken_one_and_skips_composites():
    specs = [
        parse(tool(id="good.one", handler={"entrypoint": REAL_ENTRYPOINT})),
        parse(tool(id="bad.one", handler={"entrypoint": "vesper.nope:run"})),
        parse(composite()),
    ]
    (problem,) = loader.check_handlers(specs)
    assert problem.startswith("bad.one: handler.entrypoint: cannot import")


# ------------------------------------------------------------------ cross-spec checks
def test_composite_steps_must_name_capabilities_that_exist():
    specs = [parse(composite())]
    assert len(loader.check_composite_references(specs)) == 2

    specs += [
        parse(tool(id="code.context_bundle", handler={"entrypoint": REAL_ENTRYPOINT})),
        parse(tool(id="docx.create_from_markdown", handler={"entrypoint": REAL_ENTRYPOINT})),
    ]
    assert loader.check_composite_references(specs) == []


def test_missing_smoke_test_fixtures_are_reported(tmp_path):
    smoke = {"fixture": "tests/fixtures/three.pdf", "params": {"source_path": "{fixture}"},
             "expect": {"pages": 3}}  # fmt: skip
    spec = parse(tool(smoke_test=smoke))
    (problem,) = loader.check_fixtures([spec], tmp_path)
    assert "three.pdf" in problem

    (tmp_path / "tests" / "fixtures").mkdir(parents=True)
    (tmp_path / "tests" / "fixtures" / "three.pdf").write_bytes(b"%PDF")
    assert loader.check_fixtures([spec], tmp_path) == []
