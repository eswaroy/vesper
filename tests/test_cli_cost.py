"""`vesper cost`: month-to-date spend from the trace store, against the budget."""

import json
import time

from vesper.cli import cost as cost_cli
from vesper.cli.main import main
from vesper.core.governor import BUDGET, Budget
from vesper.memory.traces import TraceRecord, TraceWriter


def row(ts, usd, tier="hosted", executed="gemini/m", shadow=0, tokens=(10, 20)):
    return {
        "ts": ts, "tier": tier, "executed": executed, "cost_usd": usd, "is_shadow": shadow,
        "tokens_in": tokens[0], "tokens_out": tokens[1],
    }  # fmt: skip


def test_report_totals_by_tier_model_and_day():
    now = time.time()
    report = cost_cli.build(
        [row(now, 0.5), row(now, 0.25, tier="frontier", executed="paid/m", shadow=1)], now - 60,
        BUDGET,
    )  # fmt: skip
    data = report.as_dict()
    assert data["total"]["usd"] == 0.75 and data["total"]["calls"] == 2
    assert data["total"]["shadow_calls"] == 1
    assert set(data["by_tier"]) == {"hosted", "frontier"}
    assert data["by_model"]["paid/m"]["usd"] == 0.25


def test_render_warns_and_says_when_degraded():
    now = time.time()
    warned = cost_cli.render(cost_cli.build([row(now, 15.0)], now - 60, BUDGET))
    assert "WARNING: 75%" in warned
    spent = cost_cli.render(cost_cli.build([row(now, 20.0)], now - 60, Budget()))
    assert "DEGRADED" in spent


def test_an_empty_month_says_so():
    assert "No model calls this month." in cost_cli.render(cost_cli.build([], 0.0, BUDGET))


def test_command_reads_only_rows_that_carry_a_cost(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    from vesper.memory.traces import default_db_path

    now = time.time()
    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(entry_point="cli", ts=now, tier="hosted", cost_usd=0.0,
                                  executed="gemini/m", tokens_in=5, tokens_out=7))  # fmt: skip
        writer.submit(TraceRecord(entry_point="cli", ts=now, tier="tool"))  # a tool: no cost
        writer.flush()
    assert main(["cost", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["total"]["calls"] == 1 and data["total"]["tokens_out"] == 7
