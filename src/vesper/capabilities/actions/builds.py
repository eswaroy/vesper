"""``build.start`` and ``build.approve``: the owner's two gates on the build loop (P10).

Starting writes a plan with the free hosted models and spends nothing else. Approving a plan writes
the design and the tests. **Approving a design is the yes that spends**: the gate shows the budget,
each unit and what the tests assert, always asks, and that yes is for this build alone. Everything
runs as a job, in a workspace outside vesper's folder. Nothing here changes the owner's files.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.codeagent import AgentChange
from vesper.capabilities.actions.filesystem import PlanError

SERVICE = "the build loop"
MAX_TOKENS = 4000
_NO_FILES = "nothing of yours changes: the work is in vesper's own copy until you apply it"


def _store() -> Any:
    from vesper.memory import agentruns, builds

    return builds.BuildStore(key=agentruns.store_key())


def _check_goal(goal: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    result = EgressGate(Redactor()).classify(goal)
    if exceeds(result.level, Sensitivity.NORMAL):
        kinds = ", ".join(sorted(set(result.kinds))) or "private details"
        raise PlanError(f"the goal holds {kinds}, and it goes to the free hosted models to be "
                        "planned; say it without them")  # fmt: skip


def docker_problem(backend: Any = None) -> str:
    """Why the tests could not run now; empty when they can."""
    from vesper.safety.sandbox.docker import DockerBackend

    return (backend if backend is not None else DockerBackend()).unavailable_reason() or ""


def maker_problem(maker: str) -> str:
    if maker.startswith("acp:"):
        from vesper.jobs.build import acp

        name = maker.removeprefix("acp:")
        return (
            ""
            if name in acp.agents()
            else (f"no agent called {name} is registered: vesper build agent add {name} PROGRAM")
        )
    if maker != "claude":
        return ""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        resolve_binary("claude_code")
    except BinaryUnavailableError:
        return "Claude Code is not installed where vesper looks for it"
    return ""


def live_parts(models: Any, build: Any) -> tuple[Any, list[Any]]:
    """The real parts: the request's model runtime, the sealed container, the chosen maker."""
    from vesper.core.cascade import Check
    from vesper.jobs.build import makers, pipeline
    from vesper.jobs.build.sensors import ContainerSensors
    from vesper.safety.sandbox.docker import DockerBackend

    calls: list[Any] = []

    def complete(messages: list[dict[str, str]]) -> str:
        def check(answer: str) -> Check:
            try:
                makers.parse_json(answer)
            except ValueError as error:
                return Check(False, f"not JSON: {error}", repairable=True)
            return Check(True, "json", value=answer)

        call = models.complete(messages, check, max_tokens=MAX_TOKENS)
        calls.append(call)
        result = call.result
        if result is None or result.blocked is not None:
            raise pipeline.BuildRefused(call.refused or "the egress gate kept this from the models")
        if not result.succeeded or result.value is None:
            raise pipeline.BuildRefused(result.error or "no usable answer from the models")
        if result.config is not None and result.config.tier.value == "local":
            raise pipeline.BuildRefused(
                "only the local model answered, and it does not plan builds"
            )
        return str(result.value)

    def sensors(tests: dict[str, Any]) -> Any:
        backend = DockerBackend(image=build["image"]) if build["image"] else None
        return ContainerSensors(tests["hidden"], tests["hash"], backend=backend)

    maker: Any = makers.HostedPatchMaker(complete)
    if build["maker"] == "claude":
        maker = makers.ClaudeCodeMaker()
    elif str(build["maker"]).startswith("acp:"):
        from vesper.jobs.build import acp

        agent = acp.agents()[str(build["maker"]).removeprefix("acp:")]
        maker = makers.AcpMaker(
            lambda folder: acp.StdioTransport(agent["program"], agent["args"], folder)
        )
    from vesper.jobs.build import documents, references

    parts = pipeline.Parts(planner=makers.ModelPlanner(complete), maker=maker, sensors=sensors,
                           evaluator=makers.Evaluator(complete),
                           documenter=documents.write_and_check,
                           library=references.finder())  # fmt: skip
    return parts, calls


def _result(store: Any, build_id: int, change: AgentChange, calls: list[Any]) -> dict[str, Any]:
    from vesper.core.taskloop import model_record
    from vesper.jobs.build import pipeline

    row = store.build(build_id)
    said = pipeline.describe(store, build_id)
    result: dict[str, Any] = {"planned": 1, "worked": [change.as_dict()], "skipped": [],
                              "said": said, "build_id": build_id, "stage": row["stage"],
                              "spent_usd": float(row["spent_usd"])}  # fmt: skip
    if (record := model_record(calls)) is not None:
        result["_model"] = record
    return result


@dataclass(slots=True)
class StartPlan:
    goal: str
    folder: str
    maker: str
    budget: dict[str, float]
    template: str = ""
    library: bool = False
    changes: list[AgentChange] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"build": {"maker": self.maker, "budget": self.budget, "template": self.template,
                          "existing": bool(self.folder)}}  # fmt: skip

    def as_job(self) -> dict[str, Any]:
        return {"goal": self.goal, "folder": self.folder, "maker": self.maker,
                "budget": self.budget, "template": self.template,
                "library": self.library}  # fmt: skip

    @classmethod
    def from_job(cls, data: dict[str, Any]) -> "StartPlan":
        plan = cls(data["goal"], data["folder"], data["maker"], dict(data["budget"]),
                   str(data.get("template") or ""), bool(data.get("library")))  # fmt: skip
        plan.changes = [_start_change(plan)]
        return plan


def _start_change(plan: StartPlan) -> AgentChange:
    from vesper.jobs.build.pipeline import work_root

    where = f"a copy of {plan.folder}" if plan.folder else "a new, empty project"
    who = "Claude Code" if plan.maker == "claude" else "the free hosted models"
    text = (f'write a plan for "{plan.goal}", in {where} under {work_root()}. Nothing is coded or '
            f"spent until you approve its plan and then its design. Its budget: "
            f"{plan.budget['attempts']:g} agent runs, {plan.budget['wall_s'] / 3600:g} hours, "
            f"about ${plan.budget['money_usd']:g}, written by {who}")  # fmt: skip
    return AgentChange(
        "start",
        text,
        service=SERVICE,
        effect="it sends your goal to the free hosted models",
        undo=_NO_FILES,
    )


class StartAction:
    uses_models = True
    cancellable = True

    def __call__(self, **params: Any) -> StartPlan:
        return self.plan(**params)

    def plan(self, goal: str = "", folder: str = "", maker: str = "claude", template: str = "",
             library: bool = False, asked: str = "") -> StartPlan:  # fmt: skip
        from vesper.jobs.build import pipeline

        goal = " ".join(str(goal or "").split())
        if not goal:
            raise PlanError("say what to build")
        _check_goal(goal)
        if folder:
            where = Path(folder)
            if not where.is_absolute():
                raise PlanError(f"{folder} is not a full path; vesper never guesses a folder")
            if problem := pipeline.source_problem(where):
                raise PlanError(problem)
        if problem := maker_problem(maker):
            raise PlanError(problem)
        plan = StartPlan(goal, folder, maker, pipeline.DEFAULT_BUDGET.as_dict(), template, library)
        plan.changes = [_start_change(plan)]
        return plan

    def from_job(self, data: dict[str, Any]) -> StartPlan:
        return StartPlan.from_job(data)

    def apply(self, plan: StartPlan, *, journal: Any, trace_id: str, models: Any = None,
              should_stop: Any = None) -> dict[str, Any]:  # fmt: skip
        from vesper.jobs.build import pipeline
        from vesper.jobs.build.kernel import Budget

        with _store() as store:
            for earlier in store.by_trace([trace_id]):  # a job started again after vesper stopped
                built = int(earlier["id"])
                if earlier["stage"] != pipeline.Stage.PLAN.value:
                    return _result(store, built, plan.changes[0], [])
                parts, calls = live_parts(models, earlier)
                pipeline.draft_plan(store, built, parts)
                return _result(store, built, plan.changes[0], calls)
            folder = Path(plan.folder) if plan.folder else None
            budget = Budget(**{k: plan.budget[k] for k in ("attempts", "wall_s", "money_usd",
                                                           "per_run_usd")})  # fmt: skip
            try:
                build_id = pipeline.new_build(store, plan.goal, folder=folder, maker=plan.maker,
                                              budget=budget, trace_id=trace_id,
                                              template=plan.template,
                                              library=plan.library)  # fmt: skip
            except pipeline.BuildRefused as error:
                return {
                    "planned": 1,
                    "worked": [],
                    "said": str(error),
                    "skipped": [{**plan.changes[0].as_dict(), "reason": str(error)}],
                }
            parts, calls = live_parts(models, store.build(build_id))
            pipeline.draft_plan(store, build_id, parts)
            return _result(store, build_id, plan.changes[0], calls)


@dataclass(slots=True)
class ApprovePlan:
    build: int
    stage: str
    changes: list[AgentChange] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"build": {"id": self.build, "stage": self.stage}}

    def as_job(self) -> dict[str, Any]:
        return {"build": self.build, "stage": self.stage}

    @classmethod
    def from_job(cls, data: dict[str, Any]) -> "ApprovePlan":
        plan = cls(int(data["build"]), str(data["stage"]))
        with _store() as store:
            row = store.build(plan.build)
            if row is None:
                raise PlanError(f"there is no build {plan.build}")
            plan.changes = [_approve_change(store, row)]
        return plan


def _approve_change(store: Any, row: Any) -> AgentChange:
    from vesper.jobs.build import pipeline, plans

    build_id, stage = int(row["id"]), row["stage"]
    if stage == pipeline.Stage.AWAIT_PLAN.value:
        text = (f"approve build {build_id}'s plan ({row['workspace']}), and have the free hosted "
                "models write its design and, separately, its acceptance tests. "
                "Nothing is coded or spent yet")  # fmt: skip
        return AgentChange(
            "approve plan",
            text,
            service=SERVICE,
            undo=_NO_FILES,
            effect="it sends the goal and the plan to the free hosted models",
        )
    budget = json.loads(row["budget"])
    if stage == pipeline.Stage.AWAIT_DESIGN.value:
        design, tests = json.loads(row["design"]), json.loads(row["tests"])
        units = "; ".join(f"{u['id']}: {', '.join(u['paths'])}" for u in design["units"])
        asserts = plans.what_tests_assert(tests["hidden"])
        shown = "; ".join(asserts[:8]) + (
            f"; and {len(asserts) - 8} more" if len(asserts) > 8 else ""
        )
        head = f"build {build_id} to its design: units {units}. The tests assert: {shown}. "
    else:
        head = f"go on with build {build_id}, with your answer. "
    who = "Claude Code" if row["maker"] == "claude" else "the free hosted models"
    limits = (f"up to {budget['attempts']:g} agent runs, {budget['wall_s'] / 3600:g} hours, "
              f"about ${budget['money_usd']:g}")  # fmt: skip
    spend = (f"this spends your Claude plan, {limits}; the yes is for this build alone"
             if row["maker"] == "claude" else "")  # fmt: skip
    text = (f"{head}{who} writes the code in vesper's own copy, {limits}, and every test runs "
            "in the sealed container")  # fmt: skip
    return AgentChange(
        "spend",
        text,
        service=SERVICE,
        undo=_NO_FILES,
        always_ask=spend,
        effect="it sends the task and the code it reads to the agent's provider",
    )


class ApproveAction:
    uses_models = True
    cancellable = True

    def __call__(self, **params: Any) -> ApprovePlan:
        return self.plan(**params)

    def plan(self, build: int = 0, what: str = "", asked: str = "") -> ApprovePlan:
        from vesper.jobs.build import pipeline

        with _store() as store:
            row = store.build(int(build))
            if row is None or row["parent_id"]:
                raise PlanError(f"there is no build {build}")
            stage = row["stage"]
            waiting = {pipeline.Stage.AWAIT_PLAN.value: "plan",
                       pipeline.Stage.AWAIT_DESIGN.value: "design"}  # fmt: skip
            if stage not in waiting and not pipeline.resumable(row):
                raise PlanError(pipeline.describe(store, int(build)))
            if what and waiting.get(stage) != what:
                raise PlanError(f"build {build} is waiting for its {waiting.get(stage, 'answer')}, "
                                f"not its {what}")  # fmt: skip
            if problem := docker_problem():
                raise PlanError(problem)
            if stage != pipeline.Stage.AWAIT_PLAN.value and (
                problem := maker_problem(row["maker"])
            ):
                raise PlanError(problem)
            plan = ApprovePlan(int(build), stage)
            plan.changes = [_approve_change(store, row)]
            return plan

    def from_job(self, data: dict[str, Any]) -> ApprovePlan:
        return ApprovePlan.from_job(data)

    def apply(self, plan: ApprovePlan, *, journal: Any, trace_id: str, models: Any = None,
              should_stop: Any = None) -> dict[str, Any]:  # fmt: skip
        from vesper.jobs.build import pipeline

        with _store() as store:
            row = store.build(plan.build)
            stage = pipeline.Stage(row["stage"])
            going = stage in (pipeline.Stage.DESIGN, pipeline.Stage.DEVELOP,
                              pipeline.Stage.VALIDATE, pipeline.Stage.DOCUMENT)  # fmt: skip
            if stage.value != plan.stage and not going:  # already finished by an earlier attempt
                return _result(store, plan.build, plan.changes[0], [])
            parts, calls = live_parts(models, row)
            stopper = should_stop or (lambda: False)
            try:
                if stage is pipeline.Stage.AWAIT_PLAN:
                    pipeline.approve_plan(store, plan.build, parts)
                elif stage is pipeline.Stage.DESIGN:  # a job started again while drafting it
                    pipeline.draft_design(store, plan.build, parts)
                else:
                    if stage is pipeline.Stage.AWAIT_DESIGN:
                        pipeline.approve_design(store, plan.build)
                    elif stage is pipeline.Stage.STOPPED:  # an answered question
                        pipeline.resume(store, plan.build)
                    pipeline.develop(store, plan.build, parts, should_stop=stopper)
            except pipeline.BuildRefused as error:
                return {
                    "planned": 1,
                    "worked": [],
                    "said": str(error),
                    "skipped": [{**plan.changes[0].as_dict(), "reason": str(error)}],
                }
            return _result(store, plan.build, plan.changes[0], calls)


def build_egress(**_: object) -> list[tuple[str, str]]:
    from vesper.core.model_registry import remote_hosts

    sent = [("the goal, the plan and the code being reviewed", host) for host in remote_hosts()]
    return [*sent, ("the task and the code Claude Code reads from the copy", "api.anthropic.com")]


# ------------------------------------------------------------------ applying (P11)
_LEFT_OUT = frozenset({"requirements.json", "__pycache__", ".pytest_cache"})


@dataclass(slots=True)
class ApplyBuildPlan:
    build: int
    folder: Path
    changes: list[Any] = field(default_factory=list)
    left_alone: list[dict[str, str]] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"changes": [c.as_dict() for c in self.changes], "left_alone": self.left_alone,
                "build": self.build}  # fmt: skip


def _digest(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def plan_apply_build(build: int = 0, folder: str = "", asked: str = "") -> ApplyBuildPlan:
    from vesper.capabilities.actions.codeagent import FileChange, _like_owner
    from vesper.capabilities.actions.filesystem import EXECUTABLE_SUFFIXES, _checked
    from vesper.jobs.build import pipeline, plans

    target = Path(str(folder or ""))
    if not target.is_absolute():
        raise PlanError(f"{folder or 'that'} is not a full path; vesper never guesses a folder")
    with _store() as store:
        row = store.build(int(build))
        if row is None or row["parent_id"]:
            raise PlanError(f"there is no build {build}")
        if row["stage"] != pipeline.Stage.AWAIT_APPLY.value:
            raise PlanError(pipeline.describe(store, int(build)))
        if not json.loads(row["validation"]).get("passed"):
            raise PlanError(f"build {build} has not passed validation")
    if problem := pipeline.source_problem(target):
        raise PlanError(problem)
    plant = Path(row["workspace"]) / "plant"
    approvals = json.loads(row["approvals"])
    same_place = approvals.get("source") and Path(approvals["source"]).resolve() == target.resolve()
    origin: dict[str, str] = approvals.get("files", {}) if same_place else {}
    plan = ApplyBuildPlan(int(build), target)
    resolved: dict[Path, Path] = {}
    made: set[Path] = set()
    delivered = set()
    for path in sorted(p for p in plant.rglob("*") if p.is_file()):
        relative = path.relative_to(plant)
        name = relative.as_posix()
        if _LEFT_OUT & set(relative.parts):
            continue
        content = path.read_bytes()
        if content.replace(b"\r\n", b"\n") == plans.STUB.encode():
            plan.left_alone.append({"target": name, "reason": "no unit ever wrote it"})
            continue
        destination = target / relative
        if destination.suffix.lower() in EXECUTABLE_SUFFIXES:
            plan.left_alone.append({"target": name, "reason": "a file Windows runs: yours to copy"})
            continue
        delivered.add(name)
        _checked(destination, resolved)
        owner = destination.read_bytes() if destination.is_file() else None
        if name in origin:
            if _digest(content) == origin[name]:
                continue  # the build did not change it
            if owner is None or _digest(owner) != origin[name]:
                raise PlanError(f"{name} changed in your folder since the build started: "
                                "a conflict, nothing is written")  # fmt: skip
            plan.changes.append(FileChange("edit", destination, _like_owner(content, owner),
                                           _digest(owner), f"{len(content)} bytes"))  # fmt: skip
            continue
        if destination.exists():
            raise PlanError(f"{name} already exists in {target}: a conflict, nothing is written")
        missing, parent = [], destination.parent
        while not parent.exists() and parent not in made and parent != target:
            missing.append(parent)
            parent = parent.parent
        for place in reversed(missing):
            plan.changes.append(FileChange("mkdir", place))
            made.add(place)
        plan.changes.append(
            FileChange("create", destination, content, note=f"{len(content)} bytes")
        )
    for name, digest in origin.items():
        if name not in delivered and (target / name).is_file():
            if _digest((target / name).read_bytes()) != digest:
                raise PlanError(f"{name} changed in your folder since the build started: "
                                "a conflict, nothing is written")  # fmt: skip
            plan.changes.append(FileChange("trash", target / name, before_sha256=digest))
    if not plan.changes:
        raise PlanError(f"build {build} changes nothing in {target}")
    return plan


class ApplyBuildAction:
    """``build.apply``: through the undo journal, never over a changed file. Never commits."""

    def __call__(self, **params: Any) -> ApplyBuildPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> ApplyBuildPlan:
        return plan_apply_build(**params)

    def apply(self, plan: ApplyBuildPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.capabilities.actions.codeagent import write_changes
        from vesper.jobs.build import pipeline

        applied, skipped = write_changes(plan.changes, journal, trace_id)
        if applied and not skipped:
            with _store() as store:
                store.set_build(plan.build, stage=pipeline.Stage.APPLIED.value)
        said = (f"Build {plan.build} applied to {plan.folder}: {len(applied)} changes, and "
                "vesper undo takes them back. Nothing was committed.")  # fmt: skip
        return {"said": said, "planned": len(plan.changes), "applied": applied, "skipped": skipped,
                "journal": str(journal.directory), "left_alone": plan.left_alone,
                "build_id": plan.build}  # fmt: skip


start = StartAction()
approve = ApproveAction()
apply_build = ApplyBuildAction()
