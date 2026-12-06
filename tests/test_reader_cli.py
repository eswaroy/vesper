"""``vesper reader`` (top-tier C3): the teacher pass is traced, the script is written into
vesper's own folder, and nothing it prints or keeps holds a request's words. Fakes only."""

import json
from types import SimpleNamespace

from vesper.cli import reader as reader_cli
from vesper.core.provider_config import PROVIDERS
from vesper.eval import holdout, metrics
from vesper.memory import conversation_memory


class Runtime:
    ladder = [PROVIDERS["groq"]]

    def complete(self, messages, check, **kwargs):
        verdict = check('{"kind": "wish", "reply": "vesper cannot do that yet."}')
        result = SimpleNamespace(value=verdict.value, config=PROVIDERS["groq"], succeeded=True,
                                 error=None)  # fmt: skip
        return SimpleNamespace(result=result, refused=None)


class Writer:
    def __init__(self):
        self.rows = []

    def submit(self, row):
        self.rows.append(row)


def test_a_teacher_pass_is_one_content_free_row_with_its_calls_beneath(tmp_path):
    writer = Writer()
    children = []

    def records(parent, **kwargs):
        children.append(kwargs["executed"])
        return [SimpleNamespace(parent_id=parent.id)]

    done = reader_cli.teach_pass(
        ["order me a large pizza", "book a table for two"], short=lambda text: [],
        runtime=Runtime(), writer=writer, path=tmp_path / "teacher.jsonl",
        sleep=lambda s: None, records=records,
    )  # fmt: skip
    assert done.read == 2
    parent, *rows = writer.rows
    assert parent.executed == "reader.teach" and str(parent.outcome) == "executed"
    assert "pizza" not in json.dumps([parent.output_text, parent.raw_text])
    assert children == ["teacher@interpret", "teacher@interpret"] and len(rows) == 2


def test_the_teacher_pass_is_one_of_vespers_own_commands():
    for listed in (metrics.OWN_COMMANDS, holdout.OWN_COMMANDS, conversation_memory.OWN_COMMANDS):
        assert "reader.teach" in listed


def test_the_script_goes_into_vespers_own_folder_named_by_its_payload(tmp_path):
    written = reader_cli.write_script({"version": 1, "train": [], "dev": []}, tmp_path)
    assert written.parent == tmp_path and written.name.startswith("reader-")
    assert written.suffix == ".py" and "__VESPER_READER_PAYLOAD__" not in written.read_text(
        encoding="utf-8"
    )
    assert reader_cli.write_script({"version": 1, "train": [], "dev": []}, tmp_path) == written


SAID = {"sha256": "ab" * 32, "bytes": 12, "dev": {"rows": 3, "right": 3, "wrong_picks": 0,
                                                  "unusable": 0}, "seconds": 99}  # fmt: skip


def test_the_trained_files_hash_is_read_from_the_runs_own_log():
    entries = [{"stream_name": "stdout", "time": 1.0, "data": "$ pip install\n"},
               {"stream_name": "stdout", "time": 9.0, "data": json.dumps(SAID) + "\n"}]  # fmt: skip
    assert reader_cli.trained_from_log(json.dumps(entries)) == SAID
    assert reader_cli.trained_from_log("loading\n" + json.dumps(SAID) + "\n") == SAID
    assert reader_cli.trained_from_log("the loss became NaN at step 40") is None


def test_install_copies_only_the_file_the_log_named_and_never_over_one(tmp_path):
    body = b"twelve bytes"
    said = {**SAID, "sha256": __import__("hashlib").sha256(body).hexdigest(), "bytes": len(body)}
    downloaded = tmp_path / "reader-lora.gguf"
    downloaded.write_bytes(body)
    into = tmp_path / "models" / "adapters"
    placed = reader_cli.install(downloaded, said, into)
    assert placed.read_bytes() == body and placed.parent == into
    other = tmp_path / "other.gguf"
    other.write_bytes(b"not the same")
    import pytest

    with pytest.raises(ValueError, match="not the file"):
        reader_cli.install(other, said, tmp_path / "elsewhere")
    with pytest.raises(FileExistsError):
        reader_cli.install(downloaded, said, into)


# ------------------------------------------------------------------ fetching the trained file
class Outputs:
    """Kaggle's ListKernelSessionOutput in pages: the adapter is on the second."""

    def __init__(self, log):
        self.log, self.asked = log, []

    def call(self, method, body):
        assert method == "ListKernelSessionOutput"
        self.asked.append(body.get("pageToken"))
        if body.get("pageToken") is None:
            return {"files": [{"fileName": "adapter/README.md", "url": "https://k/1"}],
                    "log": self.log, "nextPageToken": "two"}  # fmt: skip
        return {"files": [{"fileName": "reader-lora.gguf", "url": "https://k/2"}], "log": self.log}


def _said_for(body):
    import hashlib

    return {**SAID, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}


def test_fetch_downloads_only_the_adapter_the_log_named_and_installs_it(tmp_path):
    body = b"twelve bytes"
    session = Outputs(json.dumps(_said_for(body)) + "\n")
    fetched = []

    def download(url, target, max_bytes):
        fetched.append((url, max_bytes))
        target.write_bytes(body)

    placed = reader_cli.fetch(session, "me", "reader-1", download=download,
                              downloads=tmp_path / "dl", into=tmp_path / "adapters")  # fmt: skip
    assert fetched == [("https://k/2", len(body))]
    assert placed == tmp_path / "adapters" / "reader-lora.gguf" and placed.read_bytes() == body
    assert session.asked == [None, None, "two"]  # the log read first, then every page


def test_fetch_never_places_a_file_that_is_not_the_one_trained(tmp_path):
    import pytest

    session = Outputs(json.dumps(_said_for(b"twelve bytes")) + "\n")

    def download(url, target, max_bytes):
        target.write_bytes(b"other bytes!")

    with pytest.raises(ValueError, match="not the file"):
        reader_cli.fetch(session, "me", "reader-1", download=download,
                         downloads=tmp_path / "dl", into=tmp_path / "adapters")  # fmt: skip
    assert not (tmp_path / "adapters").exists()


def test_fetch_downloads_nothing_when_the_run_wrote_no_adapter(tmp_path):
    import pytest

    session = Outputs("the loss became NaN at step 40")
    with pytest.raises(ValueError, match="has not written"):
        reader_cli.fetch(session, "me", "reader-1", download=lambda *a: pytest.fail("fetched"),
                         downloads=tmp_path / "dl", into=tmp_path / "adapters")  # fmt: skip
