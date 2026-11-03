"""W06: a draft preserves exact file and thread identity through changes and sends."""

import hashlib

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.memory.drafts import DraftStore


def test_attachment_and_thread_survive_revision_and_revert(tmp_path):
    from vesper.memory.attachments import select

    path = tmp_path / "résumé report.txt"
    path.write_text("Reviewed experiment results", encoding="utf-8")
    item = select(str(path), "the reviewed experiment report")
    with DraftStore(tmp_path / "drafts.sqlite") as store:
        number = store.add(
            ["rahul@example.com"],
            "Report",
            "Attached report",
            attachments=[item],
            thread={
                "thread_id": "thread1",
                "in_reply_to": "<original@example.com>",
                "references": "",
            },
        )
        store.revise(number, body="Please review the attached report")
        changed = store.get(number)
        assert changed.attachments[0]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert changed.thread["thread_id"] == "thread1"
        store.revert(number)
        assert store.get(number).attachments == (item,)
        assert store.get(number).body == "Attached report"
        assert path.read_text(encoding="utf-8") == "Reviewed experiment results"


def test_changed_attachment_is_never_read_as_the_reviewed_version(tmp_path):
    from vesper.memory.attachments import read_selected, select

    path = tmp_path / "report.txt"
    path.write_text("old reviewed text", encoding="utf-8")
    selected = select(str(path), "report for review")
    path.write_text("new unreviewed text", encoding="utf-8")
    with pytest.raises(PreconditionError, match="changed"):
        read_selected(selected)


@pytest.mark.parametrize(
    "name,content",
    [
        ("card.txt", "4111 1111 1111 1111"),
        ("secrets.txt", "plain words"),
        ("image.png", "not inspectable"),
    ],
)
def test_uninspectable_or_critical_attachments_are_refused(tmp_path, name, content):
    from vesper.memory.attachments import select

    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    with pytest.raises(PreconditionError):
        select(str(path), "report")


def test_send_claim_survives_reopen_and_locks_the_draft(tmp_path):
    path = tmp_path / "drafts.sqlite"
    with DraftStore(path) as store:
        number = store.add(["one@example.com"], "hello", "hello there")
        store.claim_send("request1", number, "abc")
    with DraftStore(path) as store:
        with pytest.raises(PreconditionError, match="already.*started|uncertain"):
            store.claim_send("request1", number, "abc")
        with pytest.raises(PreconditionError, match="already.*started|uncertain"):
            store.claim_send("request2", number, "abc")
        with pytest.raises(ValueError, match="send"):
            store.revise(number, body="different words")
        assert store.get(number).status == "kept"


def test_attachment_revision_is_reversible_and_draft_erasure_covers_versions(tmp_path):
    with DraftStore(tmp_path / "drafts.sqlite") as store:
        number = store.add([], "Report", "Here it is")
        store.revise(number, attachments=[{"path": "selected", "sha256": "a"}])
        assert len(store.get(number).attachments) == 1
        assert store.versions(number)[0].attachments == ()
        store.revert(number)
        assert store.get(number).attachments == ()
        store.remove([number])
        assert store.get(number) is None and store.versions(number) == []


@pytest.mark.parametrize(
    "xml",
    [
        "<document><!-- 4111 1111 1111 1111 --><p>Reviewed report</p></document>",
        "<document><p>visible</p><p>syn</p><p>thetic-vault-value</p></document>",
    ],
)
def test_openxml_comments_and_split_vault_values_are_inspected(tmp_path, monkeypatch, xml):
    import zipfile
    from types import SimpleNamespace

    from vesper.capabilities.tools import memory
    from vesper.memory.attachments import select
    from vesper.safety.redaction import Redactor

    monkeypatch.setattr(
        memory,
        "vault_factory",
        lambda: SimpleNamespace(redactor=lambda: Redactor({"synthetic": "synthetic-vault-value"})),
    )
    path = tmp_path / "report.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    with pytest.raises(PreconditionError, match="CRITICAL"):
        select(str(path), "report for review")


def test_concurrent_send_claims_have_only_one_winner(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "drafts.sqlite"
    with DraftStore(path) as store:
        number = store.add(["rahul@example.com"], "Report", "Please review")

    def claim(n):
        with DraftStore(path) as store:
            try:
                store.claim_send(f"request-{n}", number, "digest")
                return True
            except PreconditionError:
                return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(claim, range(4))) == 1


def test_legacy_encrypted_drafts_migrate_without_losing_words_or_reusing_ids(tmp_path):
    from vesper.memory import sqlite as db

    path = tmp_path / "drafts.sqlite"
    key = "55" * 32
    with db.connect(path, key=key) as conn:
        conn.execute(
            "CREATE TABLE drafts (id INTEGER PRIMARY KEY, to_json TEXT NOT NULL, "
            "subject TEXT NOT NULL, body TEXT NOT NULL, created_at REAL NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'kept', sent_at REAL, message_id TEXT)"
        )
        conn.execute(
            "INSERT INTO drafts VALUES (7, '[\"rahul@example.com\"]', 'Report', "
            "'Private legacy report', 1.0, 'kept', NULL, NULL)"
        )
    for _ in range(2):
        with DraftStore(path, key=key) as store:
            draft = store.get(7)
            assert draft.body == "Private legacy report" and draft.attachments == ()
            assert draft.thread == {} and draft.source_trace_id is None
    with DraftStore(path, key=key) as store:
        store.remove([7])
        assert store.add([], "Next", "Next report") > 7
    assert db.is_encrypted(path) and b"Private legacy report" not in path.read_bytes()
