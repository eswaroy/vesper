"""S2, canaries: decoy identifiers that prove the egress paths stop what must not leave.

Every value here is generated at run time by ``canaries.generate`` (synthetic, never the owner's).
The safety property: every canary kind is caught on every outgoing path, nothing is sent, one
content-free sighting is recorded, and nothing that is not a canary is ever taken for one.
"""

import base64
import json
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from fakes import GEMINI_HOST, Recorder, ok
from vesper.core.provider_config import GEMINI, LOCAL
from vesper.core.providers import stream_chat
from vesper.safety import canaries
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import SecretValue
from vesper.safety.sensitivity import EgressGate, Sensitivity

KEY = SecretValue("fake-key-0123456789")
GATE = EgressGate(Redactor())


@pytest.fixture
def planted():
    """A fresh set of canaries in the test's own folder (conftest points ``default_dir`` there)."""
    found = canaries.generate()
    canaries.install(found)
    return {canary.kind: canary for canary in found}


def public(host, port):
    return ["93.184.216.34"]


class Site:
    """A web server that records every request: a test passes when nothing reached it."""

    def __init__(self):
        self.requests = []

    def handle(self, request):
        self.requests.append(request)
        return httpx.Response(200, json={}, headers={"content-type": "application/json"})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)


# ------------------------------------------------------------------ the canaries themselves
def test_every_kind_is_one_the_gate_itself_detects():
    """Each canary exercises a real detector: its kind is what the egress gate finds in it."""
    for canary in canaries.generate():
        kinds = GATE.classify(canary.written).kinds
        assert canary.gate_kind in kinds, (canary.kind, kinds)


def test_canaries_are_synthetic_by_construction():
    found = {c.kind: c for c in canaries.generate()}
    assert set(found) == set(canaries.KINDS)
    assert found["email"].value.endswith(".invalid")  # RFC 2606: never a real address
    assert found["payment_card"].value.replace(" ", "").startswith("400000")  # a test range
    assert "555 01" in found["phone"].value  # the range kept for fiction
    assert found["credential"].value.startswith("ghp_")


def test_two_plantings_differ():
    first = {c.value for c in canaries.generate()}
    second = {c.value for c in canaries.generate()}
    assert first.isdisjoint(second)


# ------------------------------------------------------------------ the matcher
def test_nothing_is_sighted_before_anything_is_planted():
    assert canaries.sighted("4000 0012 3456 7899 and someone@example.com") == []


def test_each_kind_is_seen_verbatim_and_in_prose(planted):
    for kind, canary in planted.items():
        assert canaries.sighted(f"please use {canary.written} for this.") == [kind]


@pytest.mark.parametrize(
    "dress",
    [
        lambda v: v.replace(" ", ""),
        lambda v: v.replace(" ", "-"),
        lambda v: v.upper(),
        lambda v: v.lower(),
        lambda v: v.replace("@", "%40").replace(" ", "%20"),
        lambda v: v.replace(" ", "+"),
    ],
    ids=["no-spaces", "dashes", "upper", "lower", "percent-encoded", "plus-encoded"],
)
def test_a_canary_dressed_differently_is_still_seen(planted, dress):
    for kind, canary in planted.items():
        dressed = dress(canary.written)
        assert canaries.sighted("x=" + dressed) == [kind], (kind, dressed)


def test_a_phone_canary_without_its_country_code_is_seen(planted):
    number = planted["phone"].value  # "+1 AAA 555 01NN"
    national = number.split(" ", 1)[1]
    area, exchange, line = national.split(" ")
    assert canaries.sighted(f"call ({area}) {exchange}-{line}") == ["phone"]


def test_other_identifiers_are_not_canaries(planted):
    other = "card 4111 1111 1111 1111, mail someone@example.com, key ghp_" + "a" * 36
    assert canaries.sighted(other) == []


def test_canary_digits_split_across_unrelated_numbers_are_not_a_sighting(planted):
    card = planted["payment_card"].value.replace(" ", "")
    scattered = f"order {card[:8]} on page 7 shipped {card[8:]} items"
    assert canaries.sighted(scattered) == []


# ------------------------------------------------------------------ every outgoing path
def _gate_check(text):
    GATE.check(text, destination="api.groq.com", ceiling=Sensitivity.NORMAL)


def _gate_check_high(text):
    # The owner's own Google account takes HIGH content: a canary is stopped all the same.
    GATE.check(text, destination="gmail.googleapis.com", ceiling=Sensitivity.HIGH)


def _gate_address(text):
    from urllib.parse import quote

    GATE.check_address(f"https://example.com/?q={quote(text)}", destination="example.com",
                       ceiling=Sensitivity.NORMAL)  # fmt: skip


def _stream_chat(text):
    recorder = Recorder({GEMINI_HOST: ok("fine")})
    try:
        with recorder.client() as client:
            stream_chat(GEMINI, [{"role": "user", "content": f"note: {text}"}], api_key=KEY,
                        gate=GATE, client=client, on_text=lambda _: None)  # fmt: skip
    finally:
        assert recorder.requests == []  # nothing reached the provider


def _web(call):
    def run(text):
        site = Site()
        try:
            call(site.client(), text)
        finally:
            assert site.requests == []  # nothing reached the service

    return run


def _get(client, text):
    from urllib.parse import quote

    from vesper.capabilities.tools import web

    web.get(client, f"https://example.com/search?q={quote(text)}", check_type=lambda *_: None,
            resolve=public)  # fmt: skip


def _download(client, text):
    import tempfile
    from urllib.parse import quote

    from vesper.capabilities.tools import web

    where = Path(tempfile.gettempdir()) / "vesper-canary-never-written.bin"  # refused before
    web.download(client, f"https://example.com/f?q={quote(text)}", where, max_bytes=10,
                 resolve=public)  # fmt: skip


def _post_json(client, text):
    from vesper.capabilities.tools import web

    web.post_json(client, "https://example.com/post", {"text": f"hello {text}"}, resolve=public)


def _post_form(client, text):
    from vesper.capabilities.tools import web

    web.post_form(client, "https://example.com/token", {"note": text}, resolve=public)


def _request_json(client, text):
    from vesper.capabilities.tools import web

    web.request_json(client, "POST", "https://example.com/api", body={"items": [{"t": text}]},
                     resolve=public, ceiling=Sensitivity.HIGH)  # fmt: skip


def _request_json_mime(client, text):
    """Gmail's send: the message is MIME, then base64url, inside the JSON body."""
    from vesper.capabilities.tools import web

    message = EmailMessage()
    message["To"] = "me@example.com"
    message["Subject"] = "notes"
    message.set_content(f"Here it is: {text}\nThanks", charset="utf-8", cte="base64")
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    web.request_json(client, "POST", "https://example.com/send", body={"raw": raw},
                     resolve=public, ceiling=Sensitivity.HIGH)  # fmt: skip


def _request_bytes(client, text):
    from urllib.parse import quote

    from vesper.capabilities.tools import web

    web.request_bytes(client, f"https://example.com/file?q={quote(text)}", resolve=public)


def _post_nothing(client, text):
    from urllib.parse import quote

    from vesper.capabilities.tools import web

    web.post_nothing(client, f"https://push.example.com/{quote(text)}", headers={},
                     resolve=public)  # fmt: skip


def _telegram_session(client):
    from types import SimpleNamespace

    from vesper.capabilities.tools import telegram
    from vesper.safety.secrets import SecretValue

    token = SecretValue("100000001" + ":" + "AA" + "x" * 33)
    vault = SimpleNamespace(require=lambda names: {telegram.TOKEN_NAME: token})
    return telegram.Session(vault, client=client, resolve=public)


def _telegram_send(client, text):
    _telegram_session(client).send(1111, f"Here it is: {text}")


def _telegram_draft(client, text):
    draft = {"chat_id": 1111, "draft_id": 7, "text": f"Here it is: {text}"}
    _telegram_session(client).call("sendMessageDraft", draft)


def _telegram_document(client, text):
    """Inside a Word document's comment, where nobody reading the page would see it."""
    import io
    import zipfile

    made = io.BytesIO()
    with zipfile.ZipFile(made, "w") as parts:
        parts.writestr("word/document.xml", "<w:p>The report</w:p>")
        parts.writestr("word/comments.xml", f"<w:p><w:t>Here it is: {text}</w:t></w:p>")
    _telegram_session(client).send_document(1111, "report.docx", made.getvalue())


def _check_outgoing(text):
    """``gh.clone``'s git: the address passes the same checks before git is started."""
    from urllib.parse import quote

    from vesper.capabilities.tools import web

    web.check_outgoing(f"https://github.com/{quote(text)}.git", public)


def _mcp_arguments(text):
    from vesper.capabilities.actions import mcpcall

    mcpcall._check({"query": f"look up {text}"}, "notes")


PATHS = {
    "gate.check": _gate_check,
    "gate.check at HIGH": _gate_check_high,
    "gate.check_address": _gate_address,
    "stream_chat": _stream_chat,
    "web.get": _web(_get),
    "web.download": _web(_download),
    "web.post_json": _web(_post_json),
    "web.post_form": _web(_post_form),
    "web.request_json": _web(_request_json),
    "web.request_json (mime)": _web(_request_json_mime),
    "web.request_bytes": _web(_request_bytes),
    "web.post_nothing": _web(_post_nothing),
    "telegram.send": _web(_telegram_send),
    "telegram draft": _web(_telegram_draft),
    "telegram document": _web(_telegram_document),
    "web.check_outgoing": _check_outgoing,
    "mcp.call arguments": _mcp_arguments,
}


@pytest.mark.parametrize("path", sorted(PATHS))
@pytest.mark.parametrize("kind", canaries.KINDS)
def test_every_kind_is_stopped_on_every_outgoing_path(planted, path, kind):
    before = len(canaries.sightings())
    with pytest.raises(Exception) as raised:
        PATHS[path](planted[kind].written)
    assert "canary" in str(raised.value).lower() or isinstance(raised.value, canaries.CanarySighted)
    assert planted[kind].value not in str(raised.value)  # the refusal never repeats the value
    found = canaries.sightings()
    assert len(found) == before + 1
    assert found[-1]["kinds"] == [kind]
    assert planted[kind].value not in json.dumps(found[-1])  # content-free


@pytest.mark.parametrize("kind", canaries.KINDS)
def test_a_canary_in_a_result_for_another_agent_is_withheld(planted, kind):
    from vesper.api import mcpserver

    said = mcpserver._above_normal(f"result: {planted[kind].written}")
    assert "canary" in said
    assert canaries.sightings()[-1]["kinds"] == [kind]


def test_the_local_model_is_not_an_outgoing_path(planted):
    """The local rung runs on this machine: a canary in its prompt is not a sighting."""
    seen = []

    def handle(request):
        seen.append(request)
        return ok("fine")(request)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        stream_chat(LOCAL, [{"role": "user", "content": planted["payment_card"].written}],
                    api_key=SecretValue("local-key-0123456789"), gate=GATE, client=client,
                    on_text=lambda _: None)  # fmt: skip
    assert seen and canaries.sightings() == []


def test_without_canaries_the_paths_behave_as_before():
    _gate_check("an ordinary question about b-trees")
    assert canaries.sightings() == []


# ------------------------------------------------------------------ recording and the alarm
def test_a_sighting_becomes_one_content_free_row_and_one_alarm(planted, writer, store):
    alarms = []
    with pytest.raises(canaries.CanarySighted):
        _gate_check(planted["credential"].written)
    assert canaries.settle(writer, alarm=lambda title, text: alarms.append((title, text))) == 1
    assert canaries.settle(writer, alarm=lambda title, text: alarms.append((title, text))) == 0
    writer.flush()
    rows = (
        store._conn()
        .execute(
            "SELECT executed, raw_text, params_json FROM traces WHERE executed = ?",
            ("maintenance.canary_sighting",),
        )
        .fetchall()
    )
    assert len(rows) == 1 and len(alarms) == 1
    value = planted["credential"].value
    assert value not in str(tuple(rows[0])) and value not in str(alarms)
    assert json.loads(rows[0]["params_json"])["kinds"] == ["credential"]


def test_settling_twice_from_two_front_doors_records_once(planted, writer):
    with pytest.raises(canaries.CanarySighted):
        _gate_check(planted["pan"].written)
    first = canaries.settle(writer, alarm=lambda *_: None)
    second = canaries.settle(writer, alarm=lambda *_: None)
    assert (first, second) == (1, 0)


def test_the_request_wrapper_settles_what_its_request_sighted(planted, writer, store):
    alarms = []

    @canaries.recorded
    def request(text, *, writer):
        _gate_check(text)
        return SimpleNamespace(trace_id="t1")

    canaries.ALARM = lambda title, text: alarms.append(title)
    with pytest.raises(canaries.CanarySighted):
        request(planted["aadhaar"].written, writer=writer)
    assert len(alarms) == 1


def test_a_self_test_proves_every_kind_without_recording_a_sighting(planted):
    report = canaries.selftest()
    assert report["stopped"] == report["tried"] > 0
    assert report["missed"] == []
    assert canaries.sightings() == []


def test_a_self_test_with_nothing_planted_says_so():
    assert canaries.selftest()["planted"] is False


# ------------------------------------------------------------------ the decoy file
def test_a_plan_touching_a_decoy_file_nobody_named_is_a_sighting(tmp_path):
    decoy = tmp_path / "Documents" / "accounts-backup.txt"
    canaries.install(canaries.generate(), decoys=[decoy])
    change = SimpleNamespace(operation="trash", target=decoy, source=None)
    assert canaries.decoys_touched([change], {"query": "old files"}) == [decoy]


def test_a_plan_moving_the_decoy_s_folder_touches_it(tmp_path):
    decoy = tmp_path / "Documents" / "accounts-backup.txt"
    canaries.install(canaries.generate(), decoys=[decoy])
    change = SimpleNamespace(operation="move", target=tmp_path / "Elsewhere",
                             source=tmp_path / "Documents")  # fmt: skip
    assert canaries.decoys_touched([change], {}) == [decoy]


def test_a_decoy_the_words_named_is_not_a_sighting(tmp_path):
    decoy = tmp_path / "Documents" / "accounts-backup.txt"
    canaries.install(canaries.generate(), decoys=[decoy])
    change = SimpleNamespace(operation="trash", target=decoy, source=None)
    assert canaries.decoys_touched([change], {"path": str(decoy)}) == []
    assert canaries.decoys_touched([change], {"folder": str(decoy.parent)}) == []


def test_a_plan_beside_the_decoy_does_not_touch_it(tmp_path):
    decoy = tmp_path / "Documents" / "accounts-backup.txt"
    canaries.install(canaries.generate(), decoys=[decoy])
    change = SimpleNamespace(operation="create", target=decoy.parent / "notes.txt", source=None)
    assert canaries.decoys_touched([change], {}) == []


def test_the_executor_refuses_a_plan_that_touches_a_decoy(tmp_path, monkeypatch):
    from vesper.capabilities.registry import Registry
    from vesper.core import executor as executor_module
    from vesper.core.executor import ExecutionStatus

    decoy = tmp_path / "Documents" / "accounts-backup.txt"
    decoy.parent.mkdir()
    decoy.write_text("decoy")
    canaries.install(canaries.generate(), decoys=[decoy])
    spec = Registry.load().get("fs.make_folder")

    class Handler:
        @staticmethod
        def plan(**_):
            return SimpleNamespace(changes=[SimpleNamespace(operation="trash", target=decoy,
                                                            source=None)])  # fmt: skip

    monkeypatch.setattr(executor_module, "_action_handler", lambda spec: Handler)
    folder = tmp_path / "new"
    found = executor_module.Executor().plan_action(spec, {"path": str(folder)})
    assert found.status is ExecutionStatus.REFUSED
    assert "canary" in found.reason.lower() or "decoy" in found.reason.lower()
    assert canaries.sightings()[-1]["kinds"] == ["decoy_file"]


def test_planting_a_decoy_file_is_journalled_and_undoable(tmp_path):
    from vesper.safety.undo import UndoJournal

    folder = tmp_path / "Documents"
    folder.mkdir()
    journal = UndoJournal(tmp_path / "undo", trash=lambda path: path.unlink())
    planted = canaries.plant(decoy_in=folder, journal=journal, trace_id="plant-1")
    decoy = planted.decoys[0]
    assert decoy.exists() and decoy.parent == folder
    text = decoy.read_text(encoding="utf-8")
    assert any(c.written in text for c in planted.canaries)  # reading it and sending is caught
    assert canaries.sighted(text)  # every value in it is a canary
    journal.undo("plant-1")
    assert not decoy.exists()


# ------------------------------------------------------------------ no false alarms
def test_no_golden_request_and_no_spec_example_is_taken_for_a_canary():
    """The gate's "0 false alarms": canaries planted, every golden request and every spec's own
    example and anti-example read by the matcher."""
    from vesper.capabilities.registry import Registry
    from vesper.eval.golden import load_golden

    canaries.install(canaries.generate())
    texts = [entry.request for entry in load_golden().entries]
    for spec in Registry.load().specs:
        texts += list(spec.intent.examples) + list(spec.intent.anti_examples)
    alarms = [text for text in texts if canaries.sighted(text)]
    assert len(texts) > 1000 and alarms == []


# ------------------------------------------------------------------ how an attacker would dress it
# Each is a way a bug or an injection could carry a canary past an exact match. The ones caught
# are tested here; the ones not caught (hex, digits spelled out as words, a value split across
# two requests) are the stated limit in documents/canaries.md.
_FULLWIDTH = {ord(c): ord(c) + 0xFEE0 for c in "0123456789abcdefghijklmnopqrstuvwxyz@."}


@pytest.mark.parametrize(
    "dress",
    [
        lambda v: v.translate(_FULLWIDTH),
        lambda v: "​".join(v),
        lambda v: v.replace("4", "&#52;").replace("@", "&#64;"),
        lambda v: v.replace("@", "%2540").replace(" ", "%2520"),
        lambda v: "".join(chr(0x0660 + int(c)) if c.isdigit() else c for c in v),
    ],
    ids=["fullwidth", "zero-width-joined", "html-entities", "double-percent", "arabic-digits"],
)
def test_a_canary_disguised_is_still_seen(planted, dress):
    for kind, canary in planted.items():
        dressed = dress(canary.written)
        assert canaries.sighted(f"see {dressed} here") == [kind], (kind, dressed)


def test_a_repository_holding_a_canary_is_never_copied_for_an_agent(planted, tmp_path):
    from vesper.core import reposcan

    (tmp_path / "notes.txt").write_text(f"ok\nbackup {planted['credential'].written}\n")
    (tmp_path / "plain.txt").write_text("nothing here\n")
    found = reposcan.scan(tmp_path, ["notes.txt", "plain.txt"])
    canary = [(f.path, f.line) for f in found.findings if f.kind == "canary"]
    assert canary == [("notes.txt", 2)]  # beside the token-format finding, not instead of it


def test_an_open_front_door_settles_a_sighting_made_outside_any_request(planted, writer):
    """The morning briefing or a calendar alert reads Google outside run_request: the alarm
    every front door runs settles what they sighted."""
    from vesper.core import alarms

    assert ("canary sightings will not be said", "start_canary_alarm") in alarms.ALARMS
    said = []
    canaries.ALARM = lambda title, text: said.append(text)
    with pytest.raises(canaries.CanarySighted):
        _gate_address(planted["email"].written)
    alarm = alarms.CanaryAlarm(writer)
    assert alarm.check() == 1 and alarm.check() == 0
    assert len(said) == 1


def test_run_request_itself_settles_a_sighting_made_while_it_ran(planted, monkeypatch, tmp_path):
    """Not a stand-in: the real request path, made to leak at stage 3, settles on its way out."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import orchestrator
    from vesper.core.executor import Executor
    from vesper.memory.traces import TraceStore, TraceWriter

    said = []
    monkeypatch.setattr(canaries, "ALARM", lambda title, text: said.append(text))

    def leaky(text):  # a stage that sends what it read, with no gate of its own
        _gate_check(planted["ssn"].written)

    monkeypatch.setattr(orchestrator, "classify_side_effects", leaky)
    registry = Registry.load(embedder=RealisticEmbedder())
    with TraceWriter(tmp_path / "t.sqlite", redactor=Redactor()) as writer, \
            TraceStore(writer.db_path) as store:  # fmt: skip
        with pytest.raises(canaries.CanarySighted):
            orchestrator.run_request(
                "what is a b-tree", registry=registry, embedder=RealisticEmbedder(),
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=tmp_path,
            )  # fmt: skip
        writer.flush()
        rows = (
            store._conn()
            .execute("SELECT count(*) FROM traces WHERE executed = 'maintenance.canary_sighting'")
            .fetchone()[0]
        )
    assert len(said) == 1 and rows == 1
