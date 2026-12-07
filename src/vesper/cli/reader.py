"""``vesper reader`` — the local reader's training set and its teacher (top-tier C3).

    vesper reader status            how many examples, by source, kind and split, what was left
                                    out and why, and how much the teacher has read (counts only)
    vesper reader teach [--limit N] Groq's gpt-oss-120b reads what no rule labels, 10 s apart
                                    (the free tier); a stopped pass resumes where it was
    vesper reader script            writes the Kaggle training script into vesper's own folder
                                    and says its path, size and the payload's hash
    vesper reader trained RUN       what a Kaggle run trained: the file's size and SHA-256 and its
                                    dev scores, read from the run's own log; downloads nothing
    vesper reader install FILE --run RUN
                                    the file the owner downloaded from the run's page, placed in
                                    models/ only when it hashes to what the run's log said

The owner's answers (2026-12-04): the golden set's words and requests written by rule from the
specs' own examples, never the owner's own requests; Groq alone as the teacher; the fresh slice
(``golden/reader_fresh.yaml``) never trained on. Training runs on Kaggle through ``kaggle.run``,
asked like any run; nothing is downloaded until the owner has seen the file's name, size and hash.
"""

import argparse
import hashlib
import json
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

TEACHER_FILE = "teacher.jsonl"


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "reader",
        help="the local reader's training set, its teacher and its Kaggle script",
        description="Build the training set that teaches the local model to read requests "
        "(golden and rule-written words only), have Groq read what no rule labels, and write "
        "the Kaggle script. Counts only; never the owner's requests.",
    )
    sub = parser.add_subparsers(dest="reader_command")
    status = sub.add_parser("status", help="what the set holds (counts only)")
    status.add_argument("--json", action="store_true", help="machine-readable")
    teach = sub.add_parser("teach", help="Groq reads what no rule labels (paced, resumable)")
    teach.add_argument("--limit", type=int, default=None, help="at most this many readings")
    sub.add_parser("script", help="write the Kaggle training script")
    trained = sub.add_parser("trained", help="what a run trained: file, size, hash (reads its log)")
    trained.add_argument("run", help="the Kaggle run, owner/slug")
    placed = sub.add_parser(
        "install", help="check a downloaded adapter against its run and place it"
    )
    placed.add_argument("file", help="the reader-lora.gguf you downloaded from the run's page")
    placed.add_argument("--run", required=True, help="the Kaggle run that trained it, owner/slug")
    fetched = sub.add_parser(
        "fetch", help="download the adapter a run trained, check it against its log, place it"
    )
    fetched.add_argument("--run", required=True, help="the Kaggle run that trained it, owner/slug")
    parser.set_defaults(handler=_run)


def folder() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "training" / "reader"


def _inputs() -> tuple[Any, Any, Any, list[str]]:
    from vesper.cli.replay import _load
    from vesper.eval.golden import GOLDEN_DIR, load_golden

    registry, embedder = _load()
    fresh = [entry.request for entry in load_golden(GOLDEN_DIR / "reader_fresh.yaml").entries]
    return registry, embedder, load_golden(), fresh


def _built(registry: Any, embedder: Any, golden: Any, fresh: list[str]) -> Any:
    from vesper.training import reader, teacher

    kept = teacher.load(folder() / TEACHER_FILE)
    return reader.build(registry, golden, short=reader.short_from(registry, embedder),
                        teacher=kept, fresh=fresh)  # fmt: skip


def teach_pass(
    texts: Iterable[str], *, short: Callable[[str], Sequence[Any]], runtime: Any, writer: Any,
    path: Path, limit: int | None = None, sleep: Callable[[float], None] = time.sleep,
    records: Callable[..., list[Any]] | None = None,
    progress: Callable[[Any], None] | None = None,
) -> Any:  # fmt: skip
    """One teacher pass as one trace row (``reader.teach``: counts, never words), each call to
    Groq a child row beneath it with what it cost."""
    from vesper.core.enums import (
        Outcome,
        ResolutionPath,
        RetentionClass,
        Route,
        Sensitivity,
        SideEffectLevel,
    )
    from vesper.core.orchestrator import model_call_records
    from vesper.memory.traces import TraceRecord
    from vesper.training import teacher

    make = records or model_call_records
    started = time.perf_counter()
    parent = TraceRecord(
        entry_point="cli", raw_text="vesper reader teach", resolution_path=ResolutionPath.NONE,
        propensity=1.0, executed="reader.teach", route=Route.MODEL,
        side_effect_level=SideEffectLevel.NETWORK, sensitivity=Sensitivity.NORMAL,
        retention_class=RetentionClass(Sensitivity.NORMAL.value),
        decision_detail={"route_reason": "the owner's command: the reader's teacher"},
    )  # fmt: skip
    rows: list[Any] = []

    def on_call(call: Any, duration_ms: float) -> None:
        rows.extend(make(parent, executed="teacher@interpret", call=call,
                         duration_ms=duration_ms, params={"teacher": teacher.TEACHER}))  # fmt: skip

    try:
        done = teacher.teach(texts, short=short, runtime=runtime, path=path, sleep=sleep,
                             limit=limit, progress=progress, on_call=on_call)  # fmt: skip
    finally:
        parent.latency_ms_total = round((time.perf_counter() - started) * 1000)
    parent.outcome = Outcome.EXECUTED if done.read or not rows else Outcome.FAILED
    parent.outcome_reason = None if parent.outcome is Outcome.EXECUTED else "nothing was read"
    parent.output_text = json.dumps(done.as_dict())
    writer.submit(parent)
    for row in rows:
        writer.submit(row)
    return done


def write_script(data: Mapping[str, Any], into: Path) -> Path:
    """The Kaggle script, named by its payload's hash (the same set is the same file)."""
    from vesper.training import reader

    text = reader.script(data)
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()
    into.mkdir(parents=True, exist_ok=True)
    out = into / f"reader-{digest[:12]}.py"
    if not out.exists():
        out.write_bytes(text.encode("utf-8"))
    return out


def trained_from_log(log: str) -> dict[str, Any] | None:
    """The trained file's hash, size and dev scores, as the script's last line printed them in
    the run's own log (read through Kaggle's API); None when the run did not get there."""
    text = log
    try:
        entries = json.loads(log)
    except ValueError:
        entries = None
    if isinstance(entries, list):
        text = "".join(str(e.get("data", "")) for e in entries if isinstance(e, dict))
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith('{"sha256"'):
            try:
                found = json.loads(line)
            except ValueError:
                continue
            if isinstance(found, dict) and {"sha256", "bytes"} <= found.keys():
                return found
    return None


def install(downloaded: Path, said: Mapping[str, Any], into: Path) -> Path:
    """Copy the file the owner downloaded into the family's ``adapters/`` folder, only when it
    is exactly the file the run's log named (size, then SHA-256); never over a file."""
    if downloaded.stat().st_size != int(said["bytes"]):
        raise ValueError("it is not the file the run trained (its size differs)")
    digest = hashlib.sha256()
    with downloaded.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != said["sha256"]:
        raise ValueError("it is not the file the run trained (its SHA-256 differs)")
    into.mkdir(parents=True, exist_ok=True)
    target = into / "reader-lora.gguf"
    with target.open("xb") as out, downloaded.open("rb") as source:  # never over a file
        for block in iter(lambda: source.read(1 << 20), b""):
            out.write(block)
    return target


def fetch(session: Any, owner: str, slug: str, *, download: Any, downloads: Path,
          into: Path) -> Path:  # fmt: skip
    """Download the adapter the run trained and place it (``vesper reader fetch``; the owner's
    word of 2026-12-06). Its size and SHA-256 come from the run's own log first; only that one
    file is fetched, at most that many bytes, and ``install`` places it only when it hashes to
    what the log said. ``download(url, target, max_bytes)`` is ``web.download``'s guarded path."""
    from vesper.capabilities.tools import kaggle

    _files, log = kaggle.run_output(session, owner, slug)
    said = trained_from_log(log)
    if said is None:
        raise ValueError("that run has not written its adapter (still running, failed, or not "
                         "this script)")  # fmt: skip
    url = kaggle.output_address(session, owner, slug, "reader-lora.gguf")
    if url is None:
        raise ValueError("the run's outputs hold no reader-lora.gguf")
    downloads.mkdir(parents=True, exist_ok=True)
    target = downloads / f"{slug}-reader-lora.gguf"
    if not target.exists():
        download(url, target, int(said["bytes"]))
    return install(target, said, into)


def _fetch(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools import kaggle, web
    from vesper.core import local_llm

    owner, _, slug = args.run.partition("/")
    if not owner or not slug:
        print("error: name the run as owner/slug (vesper kaggle runs lists them)")
        return 1
    client = web.open_client("*/*")
    try:
        with kaggle.session() as session:
            placed = fetch(
                session, owner, slug,
                download=lambda url, target, most: web.download(
                    client, url, target, max_bytes=most, what="adapter"),
                downloads=folder() / "downloads",
                into=local_llm.shared().folder(local_llm.QWEN) / "adapters",
            )  # fmt: skip
    except (ValueError, FileExistsError) as error:
        print(f"Not placed: {error}.")
        return 1
    finally:
        client.close()
    print(f"placed: {placed} (it hashes to what the run's log said)")
    return 0


def _run_log(run: str) -> str:
    from vesper.capabilities.tools import kaggle

    owner, _, slug = run.partition("/")
    if not owner or not slug:
        raise SystemExit("error: name the run as owner/slug (vesper kaggle runs lists them)")
    with kaggle.session() as session:
        _files, log = kaggle.run_output(session, owner, slug)
    return log


def _trained(args: argparse.Namespace) -> int:
    said = trained_from_log(_run_log(args.run))
    if said is None:
        print("That run has not written its adapter (still running, failed, or not this script).")
        return 1
    print(f"the run trained reader-lora.gguf: {said['bytes']:,} bytes, sha256 {said['sha256']}")
    print(f"  dev  {json.dumps(said.get('dev'))}   took {said.get('seconds')} s")
    print("  Nothing has been downloaded. To use it: download reader-lora.gguf from the run's "
          f"page, then  vesper reader install FILE --run {args.run}")  # fmt: skip
    return 0


def _install(args: argparse.Namespace) -> int:
    from vesper.core import local_llm

    said = trained_from_log(_run_log(args.run))
    if said is None:
        print("That run has not written its adapter: nothing to check the file against.")
        return 1
    model = local_llm.shared()
    into = model.folder(local_llm.QWEN) / "adapters"
    try:
        placed = install(Path(args.file), said, into)
    except (ValueError, FileExistsError) as error:
        print(f"Not installed: {error}.")
        return 1
    print(f"installed: {placed}")
    print("  It is loaded only once pinned in core/local_llm.ADAPTERS:")
    print(f'  Adapter("reader", "{placed.name}", "{said["sha256"]}", {said["bytes"]})')
    return 0


def _status(args: argparse.Namespace) -> int:
    from vesper.training import reader, teacher

    registry, embedder, golden, fresh = _inputs()
    found = _built(registry, embedder, golden, fresh)
    need = reader.needs_teacher(golden, specs=reader._readable_specs(registry))
    kept = teacher.load(folder() / TEACHER_FILE)
    read = sum(reader.key(text) in kept for text in need)
    counts = {**found.counts(), "teacher": {"to_read": len(need), "read": read}}
    if args.json:
        print(json.dumps(counts, indent=1))
        return 0
    print(f"the reader's set: {counts['examples']} examples, train {counts['train']}, "
          f"dev {counts['dev']}")  # fmt: skip
    print(f"  by source  {counts['by_source']}")
    print(f"  by kind    {counts['by_kind']}")
    print(f"  left out   {counts['dropped']}")
    print(f"  teacher    {counts['teacher']['read']} of {counts['teacher']['to_read']} read")
    return 0


def _teach(args: argparse.Namespace) -> int:
    import httpx

    from vesper.cli import secrets as secrets_cli
    from vesper.core.cascade import TraceBreaker
    from vesper.core.governor import Governor
    from vesper.core.model_runtime import ModelRuntime
    from vesper.core.provider_config import PROVIDERS
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.training import reader, teacher

    registry, embedder, golden, _fresh = _inputs()
    need = reader.needs_teacher(golden, specs=reader._readable_specs(registry))
    short_ids = reader.short_from(registry, embedder)
    vault = secrets_cli.vault_factory()
    gate = EgressGate(vault.redactor())

    def said(done: Any) -> None:
        if done.read % 10 == 0:
            print(f"  read {done.read} (refused {done.refused}, unusable {done.unusable})",
                  flush=True)  # fmt: skip

    with (
        httpx.Client() as client,
        TraceWriter(redactor=gate.redactor) as writer,
        TraceStore(writer.db_path) as store,
    ):
        runtime = ModelRuntime(ladder=[PROVIDERS[teacher.TEACHER]], vault=vault, gate=gate,
                               client=client, governor=Governor(store.spend_since),
                               breaker=TraceBreaker(store.recent_provider_attempts))  # fmt: skip
        print(f"the teacher ({teacher.TEACHER}) reads up to {len(need)} requests, "
              f"{teacher.PACE_S:.0f} s apart", flush=True)  # fmt: skip
        done = teach_pass(need, short=lambda text: [registry.get(i) for i in short_ids(text)],
                          runtime=runtime, writer=writer, path=folder() / TEACHER_FILE,
                          limit=args.limit, progress=said)  # fmt: skip
    print(f"done: {json.dumps(done.as_dict())}")
    if done.stopped:
        print("The teacher kept refusing (the free tier's quota): run it again later.")
    return 0


def _script(args: argparse.Namespace) -> int:
    from vesper.training import reader

    registry, embedder, golden, fresh = _inputs()
    found = _built(registry, embedder, golden, fresh)
    data = reader.payload(found, registry)
    out = write_script(data, folder())
    print(f"written: {out}")
    print(f"  {out.stat().st_size:,} bytes; {json.dumps(data['counts'])}")
    print(f'  to train on Kaggle: vesper "run {out} on kaggle with a t4"')
    return 0


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    command = getattr(args, "reader_command", None) or "status"
    if command == "status" and not hasattr(args, "json"):
        args.json = False
    commands = {"status": _status, "teach": _teach, "script": _script, "trained": _trained,
                "install": _install, "fetch": _fetch}  # fmt: skip
    return commands[command](args)
