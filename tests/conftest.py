import pytest

from vesper.memory.traces import TraceStore, TraceWriter


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "traces.sqlite"


@pytest.fixture
def writer(db_path):
    with TraceWriter(db_path) as trace_writer:
        yield trace_writer


@pytest.fixture
def store(db_path):
    with TraceStore(db_path) as trace_store:
        yield trace_store
