"""The model-sharing bench's summary (top-tier B3); live: `vesper eval --model-sharing`."""

from vesper.eval import sharing_bench


def test_two_owners_are_two_servers_and_a_borrower_none():
    alone = sharing_bench.summarise(
        [
            {"server_pid": 1, "server_mb": 900, "device": "gpu", "first_word_ms": 4000},
            {"server_pid": 2, "server_mb": 2100, "device": "cpu", "first_word_ms": 9000},
        ],
        1500,
    )
    assert (alone["servers"], alone["server_ram_mb"], alone["devices"]) == (2, 3000, ["cpu", "gpu"])
    shared = sharing_bench.summarise(
        [
            {"server_pid": 1, "server_mb": 900, "device": "gpu", "first_word_ms": 4000},
            {"borrowed_from": 10, "device": "gpu", "first_word_ms": 4300},
        ],
        1500,
    )
    assert (shared["servers"], shared["server_ram_mb"], shared["borrowed"]) == (1, 900, 1)
    assert shared["first_word_ms"] == [4000, 4300] and shared["failed"] == []


def test_a_child_that_failed_is_reported_by_kind_only():
    found = sharing_bench.summarise([{"error": "LocalModelUnavailable"}, {}], None)
    assert found["failed"] == ["LocalModelUnavailable"] and found["servers"] == 0


def test_the_child_refuses_anything_but_its_own_arguments():
    assert sharing_bench.main([]) == 2
    assert sharing_bench.main(["--other", "a", "b"]) == 2


def test_a_failure_of_the_local_model_says_vesper_s_own_reason(monkeypatch):
    from vesper.core import local_llm

    class Refused:
        def __init__(self, **kw):
            pass

        def serving(self, model):
            raise local_llm.LocalModelUnavailable("the local model cannot run safely now: x")

    monkeypatch.setattr(local_llm, "LocalModel", Refused)
    found = sharing_bench._child("-", 0.0)["result"]
    assert found["error"] == ("LocalModelUnavailable: the local model cannot run safely now: x")
