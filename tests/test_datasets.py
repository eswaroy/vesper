"""The dataset and model toolbox (2026-10-17, feature 8 of the engineer features): data.inspect,
data.split, data.convert, ml.memory_estimate, hf.dataset_info, and the licence verdicts.

Every dataset is a scratch file; tokenizers are built here and found in a scratch models folder
(conftest's never_the_owners_model_folders); the journal is scratch; Hugging Face is recorded."""

import json
from pathlib import Path

import httpx
import pytest

from vesper.capabilities.actions import datasets as actions
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import datasets, gpumemory, licences
from vesper.core import datawords as dw

ROWS = [
    {"prompt": "What is the capital of France?", "answer": "Paris", "tags": ["geo"]},
    {"prompt": "2 + 2?", "answer": 4, "tags": []},
    {"prompt": "Write to ana@example.com about the meeting", "answer": "Done", "tags": ["mail"]},
    {"prompt": "What is the capital of France?", "answer": "Paris", "tags": ["geo"]},
    {"prompt": "Call me on +44 7700 900123", "answer": None, "tags": []},
    {"prompt": "Name a prime", "answer": 7, "tags": ["math"], "extra": True},
]


@pytest.fixture
def jsonl(tmp_path):
    path = tmp_path / "data" / "train.jsonl"
    path.parent.mkdir()
    lines = [json.dumps(r) for r in ROWS]
    lines.insert(2, "not json at all")
    lines.insert(4, "")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def csv_file(tmp_path):
    path = tmp_path / "data" / "sales.csv"
    path.parent.mkdir(exist_ok=True)
    path.write_text("region,amount,note\nnorth,10,ok\nsouth,,\neast,7,\"a, b\"\n",
                    encoding="utf-8")  # fmt: skip
    return path


@pytest.fixture
def journal(tmp_path):
    """A scratch journal whose Recycle Bin is a scratch folder (never the real one)."""
    from vesper.safety.undo import UndoJournal

    binned = tmp_path / "recycled"
    binned.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(binned / p.name)) as kept:
        yield kept


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("inspect D:/data/train.jsonl", True), ("how many rows are in D:/data/train.jsonl", True),
    ("does D:/data/chats.jsonl have duplicates", True),
    ("what columns does D:/data/sales.csv have", True),
    ("check D:/data/train.jsonl for personal data", True),
    ("convert D:/data/train.jsonl to csv", False), ("split D:/data/train.jsonl 90/10", False),
    ("inspect my budget.xlsx", False), ("what is a jsonl file", False),
    ("open D:/data/train.jsonl", False),
    ("what fields does D:/data/reviews.json have", True),
    ("does D:/data/support.csv have any emails in it", True),
    ("which columns are in D:/data/sales.csv", True),
    ("what columns should my D:/data/users.csv have", False),
])  # fmt: skip
def test_inspecting_is_asked_for(words, asked):
    assert (dw.inspect_asked(words) is not None) is asked


@pytest.mark.parametrize(("words", "ratios"), [
    ("split D:/data/train.jsonl 90/10", "90/10"), ("split D:/data/a.csv into 80/10/10", "80/10/10"),
    ("split D:/data/a.jsonl with 20% test", "80/20"), ("split D:/data/a.jsonl 70-30", "70/30"),
    ("split D:/data/a.jsonl", None),
])  # fmt: skip
def test_the_split_asked(words, ratios):
    assert dw.split_asked(words) is not None and dw.split_ratios(words) == ratios
    assert dw.split_asked("split the bill 50/50") is None


@pytest.mark.parametrize(("words", "to"), [
    ("convert D:/data/train.jsonl to csv", "csv"),
    ("convert D:/data/x.csv into json lines", "jsonl"),
    ("turn D:/data/x.json into parquet", "parquet"), ("save D:/data/x.csv as tsv", "tsv"),
    ("convert D:/data/x.csv to xlsx", None), ("convert D:/data/train.jsonl to jsonl", None),
    ("convert report.docx to pdf", None),
])  # fmt: skip
def test_the_format_to_convert_to(words, to):
    assert dw.convert_to(words) == to


@pytest.mark.parametrize(("words", "model", "method", "precision", "gpu"), [
    ("will qwen3 8b fit for qlora on a t4", "qwen3 8b", "qlora", "", "t4"),
    ("how much vram to fine-tune a 70b model", "70b", "train", "", ""),
    ("can I run llama 3 70b in 4-bit on a 4090", "llama 3 70b", "inference", "int4", "4090"),
    ("will mixtral 8x7b fit on an a100 80gb", "mixtral 8x7b", "inference", "", "a100 80gb"),
    ("will it fit on kaggle: qwen2.5 7b lora", "qwen2.5 7b", "lora", "", "t4"),
    ("can a 13b model run on my gpu", "13b", "inference", "", "this machine"),
    ("can I fully fine-tune a 1.5b model on kaggle", "1.5b", "full", "", "t4"),
    ("is a 24gb card enough memory for a 34b model in 4-bit", "34b", "inference", "int4", "24gb"),
])  # fmt: skip
def test_a_memory_question_is_read(words, model, method, precision, gpu):
    assert dw.memory_asked(words) is not None
    assert (dw.model_words(words), dw.method(words), dw.precision(words), dw.gpu(words)) == (
        model, method, precision, gpu)  # fmt: skip


def test_a_mixture_of_experts_counts_what_its_experts_share_once():
    assert gpumemory.params_from("mixtral 8x7b") == 46.7  # published, not 56
    assert gpumemory.params_from("mixtral 8x22b") == 141.0  # published, not 176
    assert gpumemory.params_from("a 4x3b model") == 10.0  # 3 x (0.22 + 0.78 x 4) = 10.02
    found = gpumemory.memory_estimate(asked="fit", model="mixtral 8x7b", gpu="a100 80gb")
    assert found["params_b"] == 46.7 and any(
        "mixture of experts" in a for a in found["assumptions"]
    )


@pytest.mark.parametrize("words", ["how much ram do I have", "will this fit in my suitcase",
                                   "is 8b better than 7b", "which gpu should I buy",
                                   "the 3b plan will run late",
                                   "what size dataset do I need to fine-tune a 7b model",
                                   "does a 70b model run faster than a 7b one",
                                   # 2026-10-18 (golden v53): time, speed, cost; a card's own memory
                                   "how many gpu hours does a 7b fine-tune take on kaggle",
                                   "how long does it take to fine-tune a 7b model on kaggle",
                                   "how fast does a 7b model run on a 4090",
                                   "how much does it cost to run a 70b model on an a100",
                                   "what latency does a 13b model have on a t4",
                                   "how much vram does an a100 have",
                                   "does a t4 have enough vram"])  # fmt: skip
def test_not_a_memory_question(words):
    assert dw.memory_asked(words) is None


@pytest.mark.parametrize("words", [
    "how much vram and how long to fine-tune a 7b model on kaggle",  # memory words still count
    "will a 7b model fit on a t4 and how fast will it run",  # so does "fit"
    "does a t4 have enough vram for a model",  # a model without its size: asked for the size
])  # fmt: skip
def test_memory_said_outright_stays_a_memory_question(words):
    assert dw.memory_asked(words) is not None


def test_a_hugging_face_dataset_is_named_with_the_word_dataset():
    assert dw.hf_dataset("dataset info for tatsu-lab/alpaca") == "tatsu-lab/alpaca"
    assert dw.hf_dataset("is openai/gsm8k dataset ok for commercial use") == "openai/gsm8k"
    assert dw.hf_dataset("info for meta-llama/Llama-3.1-8B") is None


# ------------------------------------------------------------------ inspecting
def test_a_jsonl_file_inspected(jsonl):
    found = datasets.inspect(str(jsonl))
    assert found["rows"] == 6 and found["bad_lines"] == 1 and found["duplicates"] == 1
    assert found["format"] == "jsonl" and len(found["columns"]) == 4
    answer = next(c for c in found["columns"] if c.startswith("answer:"))
    assert "text/number" in answer or "number/text" in answer
    assert found["personal_rows"] == 2 and any("email" in p for p in found["personal"])
    assert "ana@example.com" not in json.dumps(found)  # a kind and a count, never a value
    assert found["tokens"]["how"] == "about 4 characters a token"
    assert found["said"].startswith("train.jsonl: 6 rows, 4 columns; 1 exact duplicate; 1 line "
                                    "not a row; about ")  # fmt: skip


def _many(tmp_path, rows, every):
    """``rows`` rows, a synthetic address in each ``every``-th, spread to the very end."""
    path = tmp_path / "many.jsonl"
    path.write_text("".join(json.dumps({"n": n, "text": f"row {n}" + (
        f" write to person{n}@example.com" if n % every == every - 1 else "")}) + "\n"
        for n in range(rows)), encoding="utf-8")  # fmt: skip
    return path


def test_personal_data_is_sampled_across_the_whole_file(tmp_path, monkeypatch):
    monkeypatch.setattr(datasets, "SCAN_ROWS", 50)
    path = _many(tmp_path, 400, 2)  # half the rows hold an address
    first = datasets.inspect(str(path), "inspect")
    assert first["scanned_rows"] == 50 and "50 rows sampled across the file" in first["said"]
    assert 10 < first["personal_rows"] < 40  # a sample of the whole file, not its first rows
    assert datasets.inspect(str(path), "inspect") == first  # seeded: the same file, the same answer


def test_every_row_is_looked_at_when_there_are_fewer_than_the_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(datasets, "SCAN_ROWS", 500)
    found = datasets.inspect(str(_many(tmp_path, 400, 400)), "inspect")  # only the last row
    assert found["scanned_rows"] == 400 and found["personal_rows"] == 1
    assert "personal data in 1 of 400 rows (" in found["said"]


def test_asking_about_personal_data_looks_at_more_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(datasets, "SCAN_ROWS", 50)
    monkeypatch.setattr(datasets, "SCAN_ROWS_ASKED", 300)
    path = _many(tmp_path, 400, 1000)  # no address at all
    asked = dw.inspect_asked(f"check {path} for personal data")
    assert asked == "check for personal data"
    found = datasets.inspect(str(path), asked)
    assert found["scanned_rows"] == 300
    assert "no personal data found in the 300 rows sampled across the file" in found["said"]
    assert dw.inspect_asked(f"does {path} have any emails in it") == "have any emails"
    assert datasets.inspect(str(path), "have any emails")["scanned_rows"] == 300


def test_csv_and_json_files(csv_file, tmp_path):
    found = datasets.inspect(str(csv_file))
    assert found["rows"] == 3 and found["columns"][1].startswith("amount: text, 2 of 3 filled")
    wrapped = tmp_path / "data" / "wrapped.json"
    wrapped.write_text(json.dumps({"version": 1, "data": ROWS[:3]}), encoding="utf-8")
    assert datasets.inspect(str(wrapped))["rows"] == 3


def test_tokens_with_a_tokenizer_on_this_machine(jsonl, tmp_path, monkeypatch):
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace

    folder = tmp_path / "models" / "tiny-qwen-local"
    folder.mkdir(parents=True)
    vocabulary = {"[UNK]": 0, "what": 1}
    tokenizer = Tokenizer(WordLevel(vocabulary, unk_token="[UNK]"))  # noqa: S106 - a word, not a key
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.save(str(folder / "tokenizer.json"))
    (tmp_path / "models" / "qwen-embed-local").mkdir()
    tokenizer.save(str(tmp_path / "models" / "qwen-embed-local" / "tokenizer.json"))
    monkeypatch.setattr(datasets, "tokenizer_roots", lambda: [tmp_path / "models"])
    assert datasets.find_tokenizer("qwen")[0] == "tiny-qwen-local"  # never the embedder first
    found = datasets.inspect(str(jsonl), tokenizer="qwen")
    assert found["tokens"]["how"] == "with tiny-qwen-local's tokenizer"
    assert found["tokens"]["total"] > 0 and "about" not in found["tokens"]["said"]
    missing = datasets.inspect(str(jsonl), tokenizer="llama")
    assert "no tokenizer for llama on this machine" in missing["tokens"]["how"]


def test_what_is_refused(tmp_path):
    with pytest.raises(PreconditionError, match="written out in full"):
        datasets.inspect("train.jsonl")
    sheet = tmp_path / "budget.xlsx"
    sheet.write_bytes(b"x")
    with pytest.raises(PreconditionError, match="not a dataset file"):
        datasets.inspect(str(sheet))
    nothing = tmp_path / "list.json"
    nothing.write_text('{"a": 1}', encoding="utf-8")
    with pytest.raises(PreconditionError, match="no array of objects"):
        datasets.inspect(str(nothing))


def test_parquet_needs_pyarrow_or_is_read(tmp_path):
    path = tmp_path / "rows.parquet"
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        path.write_bytes(b"PAR1")
        with pytest.raises(PreconditionError, match="pip install"):
            datasets.inspect(str(path))
        return
    rows = [{"prompt": "a", "answer": "b", "n": 1}, {"prompt": "c", "answer": "d", "n": 2}]
    pq.write_table(pa.Table.from_pylist(rows), path)
    found = datasets.inspect(str(path))
    assert found["rows"] == 2 and found["format"] == "parquet"


def test_parquet_round_trip_and_a_mixed_column_refused(jsonl, tmp_path, journal):
    pytest.importorskip("pyarrow")
    from vesper.verify.checks.datasets import conversion_holds

    with pytest.raises(PlanError, match=r"Parquet holds one type a column, and answer \("):
        actions.convert.plan(str(jsonl), to="parquet")  # answer holds text and numbers
    clean = tmp_path / "clean.jsonl"
    clean.write_text("\n".join(json.dumps({"q": f"question {n}", "n": n}) for n in range(5)),
                     encoding="utf-8")  # fmt: skip
    result = actions.convert.apply(actions.convert.plan(str(clean), to="parquet"),
                                   journal=journal, trace_id="pq1")  # fmt: skip
    assert conversion_holds(result, {}, None).passed
    assert datasets.inspect(str(clean.with_suffix(".parquet")))["rows"] == 5


def test_the_inspection_check(jsonl):
    from vesper.verify.checks.datasets import dataset_inspection_holds

    found = datasets.inspect(str(jsonl))
    assert dataset_inspection_holds(found, {}, None).passed
    assert not dataset_inspection_holds({**found, "rows": 9}, {}, None).passed


# ------------------------------------------------------------------ splitting
def test_a_split_is_reproducible_disjoint_and_undoable(jsonl, journal):
    from vesper.safety.undo import UndoJournal  # noqa: F401 - the journal fixture's own
    from vesper.verify.checks.actions import changes_are_journalled, changes_took_effect
    from vesper.verify.checks.datasets import split_holds

    plan = actions.split.plan(str(jsonl), ratios="50/50")
    again = actions.split.plan(str(jsonl), ratios="50/50")
    assert [c.rows for c in plan.changes] == [c.rows for c in again.changes]
    assert sum(c.rows for c in plan.changes) == 6
    assert [c.target.name for c in plan.changes] == ["train-train.jsonl", "train-test.jsonl"]
    result = actions.split.apply(plan, journal=journal, trace_id="t1")
    assert split_holds(result, {}, None).passed
    assert changes_are_journalled(result, {}, None).passed
    assert changes_took_effect(result, {}, None).passed
    duplicates = [line for c in plan.changes for line in c.target.read_text().splitlines()
                  if "France" in line]  # fmt: skip
    homes = {c.target.name for c in plan.changes if "France" in c.target.read_text()}
    assert len(duplicates) == 2 and len(homes) == 1  # an exact duplicate never straddles
    with pytest.raises(PlanError, match="already exists"):
        actions.split.plan(str(jsonl), ratios="50/50")
    journal.undo("t1")
    assert not any(c.target.exists() for c in plan.changes)


def test_a_split_by_hash_ignores_the_order_of_rows(tmp_path):
    first, second = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    rows = [{"n": n, "text": f"row {n}"} for n in range(200)]
    first.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    second.write_text("\n".join(json.dumps(r) for r in reversed(rows)), encoding="utf-8")
    shares = actions.ratios("80/10/10")
    for row in rows:
        assert actions.part_of(datasets.row_key(row), shares) == actions.part_of(
            datasets.row_key(dict(reversed(list(row.items())))), shares)  # fmt: skip
    a = actions.split.plan(str(first), ratios="80/10/10")
    b = actions.split.plan(str(second), ratios="80/10/10")
    assert [c.rows for c in a.changes] == [c.rows for c in b.changes]


@pytest.mark.parametrize(("ratios", "problem"), [
    ("90/20", "adding to 100"), ("100", "two or three parts"), ("50/x", "not a split"),
])  # fmt: skip
def test_ratios_must_add_up(ratios, problem):
    with pytest.raises(PlanError, match=problem):
        actions.ratios(ratios)


def test_a_source_changed_since_planned_is_never_written_from(jsonl, journal):
    plan = actions.split.plan(str(jsonl), ratios="50/50")
    jsonl.write_text(jsonl.read_text(encoding="utf-8") + '{"prompt": "late"}\n', encoding="utf-8")
    with pytest.raises(PlanError, match="changed since it was planned"):
        actions.split.apply(plan, journal=journal, trace_id="t2")
    assert not any(c.target.exists() for c in plan.changes)


def test_too_few_rows_for_a_part(tmp_path):
    one = tmp_path / "one.jsonl"
    one.write_text('{"a": 1}\n', encoding="utf-8")
    with pytest.raises(PlanError, match="would hold no rows"):
        actions.split.plan(str(one), ratios="50/50")


# ------------------------------------------------------------------ converting
def test_jsonl_to_csv_and_back(jsonl, journal):
    from vesper.verify.checks.datasets import conversion_holds

    plan = actions.convert.plan(str(jsonl), to="csv")
    assert plan.changes[0].target.name == "train.csv" and "written as JSON text" in plan.changes[
        0].what  # fmt: skip
    result = actions.convert.apply(plan, journal=journal, trace_id="c1")
    assert conversion_holds(result, {}, None).passed
    written = plan.changes[0].target.read_text(encoding="utf-8").splitlines()
    assert written[0] == "prompt,answer,tags,extra" and written[1].endswith(',"[""geo""]",')
    with pytest.raises(PlanError, match="already exists"):  # train.jsonl is the original
        actions.convert.plan(str(plan.changes[0].target), to="jsonl")


def test_csv_to_json_and_what_is_refused(csv_file, journal):
    from vesper.verify.checks.datasets import conversion_holds

    result = actions.convert.apply(actions.convert.plan(str(csv_file), to="json"),
                                   journal=journal, trace_id="c2")  # fmt: skip
    assert conversion_holds(result, {}, None).passed
    assert (
        json.loads(csv_file.with_suffix(".json").read_text(encoding="utf-8"))[2]["note"] == "a, b"
    )
    with pytest.raises(PlanError, match="already csv"):
        actions.convert.plan(str(csv_file), to="csv")
    with pytest.raises(PlanError, match="not a dataset format"):
        actions.convert.plan(str(csv_file), to="xlsx")


def test_a_tampered_conversion_fails_its_check(csv_file, journal):
    from vesper.verify.checks.datasets import conversion_holds

    result = actions.convert.apply(actions.convert.plan(str(csv_file), to="jsonl"),
                                   journal=journal, trace_id="c3")  # fmt: skip
    target = csv_file.with_suffix(".jsonl")
    target.write_text(target.read_text(encoding="utf-8").replace("north", "west"),
                      encoding="utf-8")  # fmt: skip
    assert not conversion_holds(result, {}, None).passed


# ------------------------------------------------------------------ the memory calculator
def test_the_published_cases():
    from vesper.eval import memory_fit

    found = memory_fit.score()
    assert found["agree"] == found["cases"] == 12, found["disagree"]


def test_training_with_no_method_named_is_answered_three_ways():
    found = gpumemory.memory_estimate("will it fit", "8b", "train", gpu="t4")
    assert [e["method"] for e in found["estimates"]] == ["full", "lora", "qlora"]
    assert [e["verdict"] for e in found["estimates"]] == ["does not fit", "does not fit", "fits"]
    assert found["said"].startswith("8b on t4 (16 GB): full fine-tuning in bf16 needs about ")


def test_a_model_on_this_machine_gives_its_shape(tmp_path, monkeypatch):
    folder = tmp_path / "models" / "tiny-llm-1b-local"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text(json.dumps({"num_hidden_layers": 16, "hidden_size": 2048}),
                                        encoding="utf-8")  # fmt: skip
    embed = tmp_path / "models" / "tiny-llm-1b-embed"
    embed.mkdir()
    (embed / "config.json").write_text(json.dumps({"num_hidden_layers": 2, "hidden_size": 64}),
                                       encoding="utf-8")  # fmt: skip
    monkeypatch.setattr(gpumemory, "model_roots", lambda: [tmp_path / "models"])
    found = gpumemory.memory_estimate("fit", "tiny-llm 1b", "inference", gpu="t4")
    assert found["estimates"][0]["layers"] == 16
    assert found["estimates"][0]["shape_from"] == "config.json of tiny-llm-1b-local"


def test_this_machines_gpu_and_an_unknown_card(monkeypatch):
    monkeypatch.setattr(gpumemory, "gpu_reader", lambda: 2.0)
    found = gpumemory.memory_estimate(
        "fit", "8b", "inference", precision="int4", gpu="this machine"
    )
    assert (
        found["estimates"][0]["gpu_gb"] == 2.0
        and found["estimates"][0]["verdict"] == "does not fit"
    )
    with pytest.raises(PreconditionError, match="does not know"):
        gpumemory.memory_estimate("fit", "8b", gpu="quantum card")
    with pytest.raises(PreconditionError, match="model's size"):
        gpumemory.memory_estimate("fit", "some model")


def test_the_estimate_check():
    from vesper.verify.checks.datasets import memory_estimate_holds

    found = gpumemory.memory_estimate("fit", "70b", "qlora", gpu="24gb")
    assert memory_estimate_holds(found, {}, None).passed
    tampered = {**found, "estimates": [{**found["estimates"][0], "verdict": "fits"}]}
    assert not memory_estimate_holds(tampered, {}, None).passed


# ------------------------------------------------------------------ licences and Hugging Face
@pytest.mark.parametrize(("licence", "kind"), [
    ("apache-2.0", "permissive"), ("cc-by-nc-4.0", "non-commercial"),
    ("cc-by-nd-4.0", "no-derivatives"), ("llama3.1", "custom"), ("openrail", "use-restricted"),
    ("gpl-3.0", "share-alike"), (None, "none"), ("weird-terms-x", "unknown"),
])  # fmt: skip
def test_what_a_licence_allows(licence, kind):
    assert licences.classify(licence)[0] == kind


def _recorded(body):
    return httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=body)))  # fmt: skip


def test_a_dataset_on_hugging_face():
    from vesper.capabilities.tools import lookup

    body = json.loads(Path("tests/fixtures/lookup/hf_dataset.json").read_text(encoding="utf-8"))
    found = lookup.hf_dataset_info("example-org/qa-pairs", client=_recorded(body),
                                   resolve=lambda host, port: ["93.184.216.34"])  # fmt: skip
    assert found["licence_class"] == "permissive" and found["formats"] == ["json", "parquet"]
    assert found["said"].startswith("example-org/qa-pairs: apache-2.0: permissive")


def _hub(record, siblings, asked):
    """A recorded Hub: the fields-only record, or the file list when it is asked for."""

    def answer(request):
        asked.append(str(request.url))
        if "siblings" in str(request.url):
            return httpx.Response(200, json={"id": record["id"], "siblings": siblings})
        return httpx.Response(200, json=record)

    return httpx.Client(transport=httpx.MockTransport(answer))


_PUBLIC = {"resolve": lambda host, port: ["93.184.216.34"]}


def test_a_datasets_format_tag_is_enough_and_its_file_list_never_read():
    from vesper.capabilities.tools import lookup

    asked: list[str] = []
    record = {
        "id": "a/b",
        "tags": ["format:parquet", "license:mit"],
        "cardData": {"license": "mit"},
    }
    found = lookup.hf_dataset_info("a/b", client=_hub(record, [], asked), **_PUBLIC)
    assert found["formats"] == ["parquet"] and "files" not in found
    assert len(asked) == 1 and "expand" in asked[0]  # the fields said, never every file's name


def test_without_a_format_tag_the_file_names_say_it():
    from vesper.capabilities.tools import lookup

    asked: list[str] = []
    record = {"id": "a/c4", "tags": ["license:odc-by"], "cardData": {"license": "odc-by"}}
    names = [{"rfilename": "en/c4-train.00000-of-01024.json.gz"}, {"rfilename": "README.md"},
             {"rfilename": "raw/x.tar.gz"}, {"rfilename": "blob.zst"}]  # fmt: skip
    found = lookup.hf_dataset_info("a/c4", client=_hub(record, names, asked), **_PUBLIC)
    assert found["formats"] == ["json (gzip)", "tar (gzip)", "zstd"] and found["files"] == 4
    assert len(asked) == 2 and "siblings" in asked[1]


def test_a_file_list_too_long_to_read_is_said_never_a_failure(monkeypatch):
    from vesper.capabilities.tools import lookup

    monkeypatch.setattr(lookup, "HF_FILE_LIST_BYTES", 200)
    record = {"id": "a/huge", "tags": ["license:odc-by"], "cardData": {"license": "odc-by"}}
    names = [{"rfilename": f"part-{n:05d}.json.gz"} for n in range(50)]
    found = lookup.hf_dataset_info("a/huge", client=_hub(record, names, []), **_PUBLIC)
    assert found["formats"] == [] and "files" not in found
    assert "Files: not listed (more files than vesper reads the names of)" in found["said"]


def test_a_models_licence_and_formats_said():
    from vesper.capabilities.tools import lookup

    body = json.loads(Path("tests/fixtures/lookup/hf_model.json").read_text(encoding="utf-8"))
    found = lookup.hf_model_info("example-org/embed-small", client=_recorded(body),
                                 resolve=lambda host, port: ["93.184.216.34"])  # fmt: skip
    assert found["licence_class"] == "permissive"
    assert "Weights as safetensors: loadable without running code" in found["said"]
