"""`vesper capabilities`: the registry's startup checks, runnable before you commit."""

import pytest
import yaml

from capability_fixtures import composite, tool
from vesper.cli.main import main

REAL_ENTRYPOINT = "vesper.memory.schema:migrate"


@pytest.fixture
def specs(tmp_path):
    root = tmp_path / "specs"
    (root / "tools").mkdir(parents=True)
    return root


def write(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def run(args, specs):
    return main([*args, "--specs", str(specs)])


def test_list_shows_one_line_per_capability(specs, capsys):
    write(specs, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    write(specs, "tools/b.yaml", tool(id="text.diff", status="DEPRECATED"))
    assert run(["capabilities", "list"], specs) == 0
    out = capsys.readouterr().out
    assert "2 capabilities" in out
    assert "pdf.to_docx" in out and "TOOL" in out and "FILESYSTEM_WRITE" in out
    assert "! text.diff" in out  # not resolvable


def test_list_says_so_when_nothing_is_registered(specs, capsys):
    assert run(["capabilities", "list"], specs) == 0
    assert "No capabilities registered yet." in capsys.readouterr().out


def test_check_passes_when_handlers_import(specs, capsys):
    write(specs, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    assert run(["capabilities", "check"], specs) == 0
    assert "1 spec(s) valid" in capsys.readouterr().out


def test_check_fails_on_an_unreachable_handler(specs, capsys):
    write(specs, "tools/a.yaml", tool(handler={"entrypoint": "vesper.nope:run"}))
    assert run(["capabilities", "check"], specs) == 1
    assert "cannot import" in capsys.readouterr().out


def test_check_fails_on_a_composite_step_that_names_nothing(specs, capsys):
    write(specs, "composites/scaffold.yaml", composite())
    assert run(["capabilities", "check"], specs) == 1
    assert "calls unknown capability" in capsys.readouterr().out


def test_a_malformed_spec_is_reported_with_its_file_and_exits_nonzero(specs, capsys):
    write(specs, "tools/a.yaml", tool(verifier=[]))
    assert run(["capabilities", "check"], specs) == 1
    out = capsys.readouterr().out
    assert "a.yaml" in out and "invariant 2" in out


def test_check_fails_when_a_spec_names_a_check_nothing_registers(specs, capsys):
    write(specs, "tools/a.yaml", tool(verifier=["file_exists", "page_count_matches_source"]))
    assert run(["capabilities", "check"], specs) == 1
    out = capsys.readouterr().out
    assert "verifier names no such check: page_count_matches_source" in out


def test_a_missing_specs_directory_is_reported(tmp_path, capsys):
    assert main(["capabilities", "list", "--specs", str(tmp_path / "nope")]) == 1
    assert "does not exist" in capsys.readouterr().out
