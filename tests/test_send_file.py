"""``telegram.send_file`` (the Telegram plan's T5): one of the owner's files to their own phone.
The Bot API is a stand-in and every folder is scratch."""

import hashlib

import pytest

from vesper.capabilities.actions import known_folders
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import sendfile
from vesper.core import telegramchannel
from vesper.core.parameters import _file_to_phone


class Bot:
    def __init__(self):
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def send_document(self, chat_id, name, data):
        self.sent.append((chat_id, name, data))
        return 5


@pytest.fixture
def bound():
    telegramchannel.save(owner_id=1111, on=True)


def test_the_file_goes_to_the_owner_and_the_check_holds_it(bound, tmp_path):
    from vesper.verify.checks.sendfile import file_sent_as_asked

    made, bot = tmp_path / "notes.md", Bot()
    made.write_bytes(b"# B-trees")
    result = sendfile.send_file(str(made), session=bot)
    assert bot.sent == [(1111, "notes.md", b"# B-trees")]
    assert result["sha256"] == hashlib.sha256(b"# B-trees").hexdigest()
    assert file_sent_as_asked(result, {"path": str(made)}, None).passed
    made.write_bytes(b"changed")
    assert not file_sent_as_asked(result, {"path": str(made)}, None).passed


def test_switched_off_nothing_is_read_or_sent(tmp_path):
    made, bot = tmp_path / "notes.md", Bot()
    made.write_bytes(b"x")
    telegramchannel.save(owner_id=1111, on=False)
    for call in (lambda: sendfile.send_file(str(made), session=bot),
                 lambda: sendfile.send_file_egress(str(made))):  # fmt: skip
        with pytest.raises(PreconditionError, match="vesper telegram on"):
            call()
    assert bot.sent == []


def test_what_is_in_it_is_checked_before_the_owner_is_asked(bound, tmp_path):
    made = tmp_path / "notes.md"
    made.write_bytes(b"pay with 4111 1111 1111 1111")
    with pytest.raises(PreconditionError, match="payment_card") as refused:
        sendfile.send_file_egress(str(made))
    assert "4111" not in str(refused.value)
    made.write_bytes(b"nothing private")
    assert sendfile.send_file_egress(str(made)) == [("the file notes.md, 1 KB", "Telegram")]


def test_pictures_are_said_to_be_unchecked(bound, tmp_path):
    made = tmp_path / "chart.png"
    made.write_bytes(bytes.fromhex("89504e470d0a1a0a") + b"0" * 64)
    assert "cannot be checked" in sendfile.send_file_egress(str(made))[0][0]


@pytest.mark.parametrize("name", [".env.txt", "credentials.json", "secrets.txt"])
def test_a_file_of_keys_never_goes(bound, tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="keys or passwords"):
        sendfile.may_send(tmp_path / name)


def test_vespers_own_folders_never_go_but_what_it_made_does():
    from vesper.core.paths import data_dir

    for folder, allowed in (("runs/r1", True), ("uploads/b1", True), ("memory", False),
                            ("tasks/t1/runs/r1", True), ("tasks/t1", False)):  # fmt: skip
        path = data_dir() / folder / "a.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        if allowed:
            assert sendfile.may_send(path) == path.resolve()
        else:
            with pytest.raises(PreconditionError, match="^a.md is one of vesper's own private"):
                sendfile.may_send(path)


# ------------------------------------------------------------------ which file
@pytest.fixture
def folders(tmp_path, monkeypatch):
    for name in ("Downloads", "Documents", "Desktop", "here"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(known_folders, "location", lambda name: tmp_path / name)
    return tmp_path


def find(words, folders):
    return _file_to_phone("path", words, folders / "here")


def test_a_bare_name_is_looked_up_in_the_usual_folders(folders):
    (folders / "Documents" / "my cv 2026.pdf").write_bytes(b"x")
    value, _, problem = find("send me cv 2026.pdf", folders)
    assert value is None and "is not in your Downloads, Documents, Desktop" in problem
    (folders / "Documents" / "cv 2026.pdf").write_bytes(b"x")
    assert find("send me cv 2026.pdf", folders)[0].endswith("cv 2026.pdf")


def test_two_files_of_one_name_are_a_question(folders):
    for place in ("Downloads", "Desktop"):
        (folders / place / "a.pdf").write_bytes(b"x")
    value, _, problem = find("send me a.pdf", folders)
    assert value is None and "Downloads and in Desktop" in problem
    assert "Desktop" in find("send me a.pdf from my desktop", folders)[0]


def test_a_written_path_is_that_path_or_a_question(folders):
    (folders / "Downloads" / "a.pdf").write_bytes(b"x")
    value, _, problem = find(f'send me "{folders / "Documents" / "a.pdf"}"', folders)
    assert value is None and problem.startswith("a.pdf is not at")


def test_it_is_the_sessions_to_read(folders):
    from vesper.core.parameters import UNSPECIFIED

    assert find("send it to my phone", folders) == (None, "", UNSPECIFIED)


def test_a_refusal_ends_the_request_before_anyone_is_asked(bound, tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.orchestrator import _sends
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    spec, made = Registry.load().get("telegram.send_file"), tmp_path / "notes.md"
    made.write_bytes(b"pay with 4111 1111 1111 1111")
    sends, why = _sends(EgressGate(Redactor()), spec, {"path": str(made)})
    assert sends == [] and "payment_card" in why
    made.write_bytes(b"nothing private")
    sends, why = _sends(EgressGate(Redactor()), spec, {"path": str(made)})
    assert sends and why is None
