"""``build.status``, ``.show``, ``.answer`` and ``.stop`` (P10): vesper's own record of builds."""

from typing import Any


def _store() -> Any:
    from vesper.memory import agentruns, builds

    return builds.BuildStore(key=agentruns.store_key())


def status(build: int = 0, asked: str = "") -> dict[str, Any]:
    from vesper.jobs.build import pipeline

    with _store() as store:
        if build:
            return {"said": pipeline.describe(store, int(build)), "builds": 1}
        rows = store.builds(limit=10)
        if not rows:
            return {"said": "There are no builds yet.", "builds": 0}
        return {"said": " ".join(pipeline.describe(store, int(r["id"])) for r in rows),
                "builds": len(rows)}  # fmt: skip


def show(build: int = 0, asked: str = "") -> dict[str, Any]:
    from vesper.jobs.build import pipeline

    with _store() as store:
        lines = [pipeline.describe(store, int(build))]
        for child in store.children(int(build)):
            lines.append(f"{child['goal']}: {child['stop'] or 'running'}")
            for step in store.iterations(int(child["id"])):
                failed = len(step.sensors.get("failed", {}))
                state = step.verdict or step.stage
                lines.append(f"  run {step.number} ({step.strategy}): {state}, "
                             f"${step.cost_usd:.2f}, {failed} failing")  # fmt: skip
        return {"said": "\n".join(lines), "lines": len(lines)}


def answer(build: int = 0, text: str = "", asked: str = "") -> dict[str, Any]:
    from vesper.jobs.build import pipeline

    with _store() as store:
        try:
            question = pipeline.answer_question(store, int(build), text)
        except pipeline.BuildRefused as error:
            return {"said": str(error), "answered": False}
    return {"said": f'Noted for "{question}". Say "approve build {build}" to go on.',
            "answered": True}  # fmt: skip


def stop(build: int = 0, asked: str = "") -> dict[str, Any]:
    from vesper.jobs.build import pipeline

    with _store() as store:
        row = store.build(int(build))
        if row is None or row["parent_id"]:
            return {"said": f"There is no build {build}.", "stopped": False}
        if row["stop"] or row["stage"] in ("AWAIT_APPLY", "APPLIED", "STOPPED"):
            return {"said": pipeline.describe(store, int(build)), "stopped": False}
        if row["stage"] in ("AWAIT_PLAN", "AWAIT_DESIGN", "PLAN", "DESIGN"):
            pipeline._stop(store, int(build), "owner_stopped", "stopped before any code")  # noqa: SLF001
        else:
            pipeline.stop_build(store, int(build))
    return {"said": f"Build {build} stops before its next step, and any run under way ends.",
            "stopped": True}  # fmt: skip
