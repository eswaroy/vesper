"""W03 persisted copies are registered for transitive forgetting."""

from vesper.core.paths import data_dir
from vesper.jobs.queue import JobStore
from vesper.safety.derived import remove_all, stores


def test_forget_reaches_a_job_row_and_its_task_checkpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    trace_id = "a" * 32
    jobs = JobStore()
    job = jobs.submit(
        capability="demo.long",
        version="1.0.0",
        params={"value": "ordinary"},
        record={"id": trace_id, "entry_point": "cli"},
    )
    task = data_dir() / "tasks" / trace_id
    task.mkdir(parents=True)
    (task / "checkpoint.json").write_text("ordinary", encoding="utf-8")
    binned = []

    removed = remove_all(stores(), [], None, binned.append, ids=[trace_id])

    assert jobs.get(job.id) is None
    assert str(task) in binned
    assert removed["queued work"] == 1
    assert removed["task checkpoints and artifacts"] == 1
