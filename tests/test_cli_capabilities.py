"""`vesper capabilities`: the registry's startup checks, runnable before you commit."""

import pytest
import yaml

from capability_fixtures import composite, tool
from test_capability_registry import WordEmbedder, intent
from vesper.cli import capabilities as capabilities_cli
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


# ------------------------------------------------------------------ match
@pytest.fixture
def matchable(specs, monkeypatch, tmp_path):
    """Two neighbouring capabilities, a fake embedder, and a scratch vector cache."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(capabilities_cli, "embedder_factory", WordEmbedder)
    write(
        specs,
        "tools/convert.yaml",
        tool(
            id="doc.convert",
            handler={"entrypoint": REAL_ENTRYPOINT},
            intent=intent(
                "Convert documents",
                ["convert pdf to word", "convert the pdf", "pdf to docx"],
                anti_examples=["extract the text from this pdf"],
                triggers=[{"regex": "convert .*[.]pdf.*(docx|word)"}],
            ),
        ),
    )
    write(
        specs,
        "tools/extract.yaml",
        tool(
            id="pdf.extract_text",
            handler={"entrypoint": REAL_ENTRYPOINT},
            intent=intent(
                "Extract text from a pdf",
                ["extract the text from this pdf", "get the pdf text", "pdf text please"],
            ),
        ),
    )
    return specs


def ranked_ids(out: str) -> list[str]:
    """The capability ids from the ranked block, best first."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith("capability")) + 1
    ranked = []
    for line in lines[start:]:
        if not line.strip():
            break  # the table ends at the first blank line
        ranked.append(line.split()[0])
    return ranked


def test_match_shows_triggers_and_ranked_scores(matchable, capsys):
    assert run(["capabilities", "match", "convert report.pdf to word"], matchable) == 0
    out = capsys.readouterr().out
    assert "Exact trigger: doc.convert" in out
    assert "no thresholds applied" in out
    assert ranked_ids(out) == ["doc.convert", "pdf.extract_text"]  # best first


def test_match_reports_when_no_trigger_fires_and_marks_the_anti_example(matchable, capsys):
    assert run(["capabilities", "match", "extract the text from this pdf"], matchable) == 0
    out = capsys.readouterr().out
    assert "Exact triggers: none" in out
    assert "penalised by an anti_example" in out
    assert ranked_ids(out)[0] == "pdf.extract_text"  # the anti_example redirected it


def test_match_honours_the_limit(matchable, capsys):
    assert run(["capabilities", "match", "convert this pdf", "--limit", "1"], matchable) == 0
    assert ranked_ids(capsys.readouterr().out) == ["doc.convert"]


def test_match_says_so_when_nothing_is_registered(specs, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(capabilities_cli, "embedder_factory", WordEmbedder)
    assert run(["capabilities", "match", "anything"], specs) == 0
    assert "No capabilities registered yet." in capsys.readouterr().out


def test_match_prints_the_resolver_decision_without_executing(matchable, capsys):
    assert run(["capabilities", "match", "convert report.pdf to word"], matchable) == 0
    out = capsys.readouterr().out
    assert "Decision: dispatch doc.convert via trigger" in out
