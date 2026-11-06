"""``kaggle.run``: start the owner's notebook or script on Kaggle (2026-10-16, feature 1 of the
engineer features: "train finetune.ipynb on kaggle with a T4").

An ACTION in two phases, like every ACTION:

- **plan (read-only)**: read the file the person named (``.ipynb`` or ``.py``); a notebook's
  outputs are emptied and its cells joined, exactly as Kaggle's own client does before it pushes.
  When a ``kernel-metadata.json`` sits beside it (Kaggle's own format), its id, title, data
  sources and internet setting are used; otherwise the title is the file's name and the id the
  owner's username with that title as a slug. Refused before anything leaves: a notebook holding
  a key, a password or anything else the egress gate rates above NORMAL (it says which kind), a
  public notebook (vesper runs notebooks private only: publishing is the owner's own act on
  Kaggle), a file over ``MAX_BYTES``, and a GPU run when this week's GPU time is under
  ``LOW_GPU_HOURS``. The gate then shows what starts, where, and the quota left.
- **apply**: one ``SaveKernel`` call, which saves a new version of the notebook on Kaggle and
  runs it. The run is recorded in vesper's run registry (``memory/kaggleruns.py``), so
  ``kaggle.status`` can say how it is doing and the run alarm can say when it ends.

It uses quota and cannot be taken back by vesper (the run's page can stop it), so the gate says
so instead of offering undo. CONFIRM: it asks every time.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError
from vesper.safety.undo import RemoteEffectUnclear

SERVICE = "Kaggle account"
MAX_BYTES = 2 * 1_048_576
MIN_TITLE = 5  # Kaggle's own rule
ACCELERATORS = {  # what the words ask -> (enable_gpu, machine_shape)
    "cpu": (False, None),
    "gpu": (True, None),  # Kaggle's default GPU
    "t4": (True, "NvidiaTeslaT4"),
    "p100": (True, "NvidiaTeslaP100"),
}
SAID = {"cpu": "the CPU", "gpu": "a GPU", "t4": "a T4 GPU", "p100": "a P100 GPU"}


@dataclass(frozen=True, slots=True)
class RunChange:
    """What the gate shows: a change to the owner's Kaggle account."""

    operation: str
    text: str
    service: str = SERVICE
    effect: str = "it starts a private run on Kaggle that uses your weekly quota"
    undo: str = "a run cannot be taken back by vesper: stop it from its page on Kaggle"

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE}


@dataclass(slots=True)
class RunPlan:
    changes: list[RunChange] = field(default_factory=list)
    body: dict[str, Any] = field(default_factory=dict)  # exactly what SaveKernel sends
    owner: str = ""
    slug: str = ""
    title: str = ""
    source: str = ""
    accelerator: str = "gpu"
    params: dict[str, Any] = field(default_factory=dict)
    experiment: dict[str, Any] = field(default_factory=dict, repr=False)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: where it runs and how big; never the notebook's code."""
        return {"experiment": self.experiment or None,
                "kaggle": {"ref": f"{self.owner}/{self.slug}", "accelerator": self.accelerator,
                           "characters": len(self.body.get("text", "")),
                           "kernel_type": self.body.get("kernelType")}}  # fmt: skip


def slugify(title: str) -> str:
    """Kaggle's slug for a title: lower-case words joined by hyphens."""
    words = re.findall(r"[a-z0-9]+", title.lower())
    return "-".join(words)[:50].strip("-")


def notebook_text(path: Path) -> tuple[str, str, int, str]:
    """(the text Kaggle receives, the kernel type, how many cells, the code as written) for a
    notebook or a script. A notebook's outputs are emptied and each cell's lines joined, as
    Kaggle's client does; the code as written is what the egress gate reads (inside the JSON a
    quote is escaped, and a key assignment would not read as one)."""
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".py":
        return raw, "script", 0, raw
    try:
        body = json.loads(raw)
    except ValueError:
        raise PlanError(f"{path.name} is not a readable notebook (bad JSON)") from None
    cells = body.get("cells") if isinstance(body, dict) else None
    if not isinstance(cells, list):
        raise PlanError(f"{path.name} holds no notebook cells")
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        if cell.get("cell_type") == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
        if isinstance(cell.get("source"), list):
            cell["source"] = "".join(cell["source"])
    written = "\n\n".join(str(c.get("source") or "") for c in cells if isinstance(c, dict))
    return json.dumps(body), "notebook", len(cells), written


def _metadata(folder: Path) -> dict[str, Any]:
    found = folder / "kernel-metadata.json"
    if not found.is_file():
        return {}
    try:
        data = json.loads(found.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise PlanError(f"{found} is not readable JSON; fix it or move it aside") from None
    return data if isinstance(data, dict) else {}


def _check_words(text: str, name: str) -> None:
    """The notebook goes to Kaggle: nothing above NORMAL, said by kind and line, never shown."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    result = EgressGate(Redactor()).classify(text)
    if exceeds(result.level, Sensitivity.NORMAL):
        kinds = ", ".join(sorted(set(result.kinds))) or "private details"
        raise PlanError(
            f"{name} holds {kinds}, so vesper does not send it to Kaggle: move the key into "
            "Kaggle's own Secrets (Add-ons > Secrets) or remove it, then ask again"
        )


def plan_run(source: str = "", accelerator: str = "gpu", asked: str = "",
             quota: Any = None) -> RunPlan:  # fmt: skip
    from vesper.capabilities.tools import kaggle

    if not source:
        raise PlanError("say which notebook or script to run, with its full path")
    path = Path(source)
    if not path.is_absolute():
        raise PlanError(f"{source} is not a full path; vesper never guesses where a file is")
    if not path.is_file():
        raise PlanError(f"{path} does not exist")
    if path.suffix.lower() not in (".ipynb", ".py"):
        raise PlanError(f"{path.name}: Kaggle runs notebooks (.ipynb) and Python scripts (.py)")
    if path.stat().st_size > MAX_BYTES:
        raise PlanError(f"{path.name} is over {MAX_BYTES // 1_048_576} MB; Kaggle notebooks "
                        "that large are better pushed with Kaggle's own tools")  # fmt: skip
    if accelerator not in ACCELERATORS:
        raise PlanError(f"{accelerator} is not something a Kaggle run uses: cpu, gpu, t4 or p100")
    text, kernel_type, cells, written = notebook_text(path)
    _check_words(written, path.name)
    meta = _metadata(path.parent)
    if meta.get("is_private") is False:
        raise PlanError(
            "its kernel-metadata.json makes it public; vesper runs notebooks private only "
            "(make it public on Kaggle yourself if you want to)"
        )

    with kaggle.session() as account:
        username = account.username
        found_quota = quota
        if found_quota is None and ACCELERATORS[accelerator][0]:
            try:
                found_quota = kaggle.gpu_quota(account)
            except Exception:  # noqa: BLE001 - the quota is shown when it can be read
                found_quota = None
    title = str(meta.get("title") or path.stem.replace("_", " ").replace("-", " ")).strip()
    if len(title) < MIN_TITLE:
        title = f"{title} notebook".strip()
    ref = str(meta.get("id") or f"{username}/{slugify(title)}")
    owner, _, slug = ref.partition("/")
    if not owner or not slug or owner.lower() != username.lower():
        raise PlanError(f"the notebook's id {ref!r} is not under your Kaggle account "
                        f"({username}); vesper runs your own notebooks only")  # fmt: skip
    gpu, shape = ACCELERATORS[accelerator]
    left = (found_quota or {}).get("left_hours")
    if gpu and left is not None and left < kaggle.LOW_GPU_HOURS:
        refreshes = found_quota.get("refreshes") or "weekly"
        raise PlanError(
            f"only {left} GPU hours are left this week (it refreshes {refreshes}); run it on "
            "the CPU or wait"
        )
    body: dict[str, Any] = {
        "slug": ref, "newTitle": title, "text": text, "language": "python",
        "kernelType": kernel_type, "isPrivate": True, "enableGpu": gpu, "enableTpu": False,
        "enableInternet": bool(meta.get("enable_internet", True)),
        "datasetDataSources": list(meta.get("dataset_sources") or []),
        "competitionDataSources": list(meta.get("competition_sources") or []),
        "kernelDataSources": list(meta.get("kernel_sources") or []),
        "modelDataSources": list(meta.get("model_sources") or []),
        "categoryIds": list(meta.get("keywords") or []),
    }  # fmt: skip
    if shape:
        body["machineShape"] = shape
    quota_said = f"; {left} GPU hours left this week" if gpu and left is not None else ""
    what = f"{cells} cells" if kernel_type == "notebook" else "a script"
    internet = "internet on" if body["enableInternet"] else "internet off"
    plan = RunPlan(owner=owner, slug=slug, title=title, source=path.name, accelerator=accelerator,
                   body=body, params={"source": str(path), "accelerator": accelerator})  # fmt: skip
    plan.changes.append(RunChange(
        "run", f"run {path.name} ({what}) privately on Kaggle as {ref} on {SAID[accelerator]}, "
               f"{internet}{quota_said}"))  # fmt: skip
    return plan


class RunAction:
    """``kaggle.run``. Calling it plans; ``apply`` starts that plan, once."""

    def __call__(self, **params: Any) -> RunPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> RunPlan:
        return plan_run(**params)

    def apply(self, plan: RunPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """One SaveKernel call with exactly the planned body; never retried (a second call
        would start a second run). W03: the start is written down in the journal's remote
        table before the call (``service = kaggle``, never reversed by vesper) and marked done
        with Kaggle's answer, so after a stop recovery knows whether Kaggle accepted it."""
        from vesper.capabilities.tools import kaggle

        change = plan.changes[0].as_dict()
        ref = f"{plan.owner}/{plan.slug}"

        def start() -> dict[str, Any]:
            with kaggle.session() as account:
                answer = account.call("SaveKernel", plan.body)
            if answer.get("error"):
                raise Refused(str(answer["error"]).splitlines()[0][:300])
            version = answer.get("versionNumber")
            invalid = [str(item) for key in ("invalidDatasetSources", "invalidModelSources",
                                             "invalidKernelSources", "invalidCompetitionSources")
                       for item in answer.get(key) or []]  # fmt: skip
            return {"resource": ref, "owner": plan.owner, "slug": plan.slug,
                    "version": version if isinstance(version, int) else None,
                    "url": str(answer.get("url") or kaggle.page(plan.owner, plan.slug)),
                    "title": plan.title, "source": plan.source, "accelerator": plan.accelerator,
                    "invalid_sources": invalid,
                    **({"experiment": plan.experiment} if plan.experiment else {})}  # fmt: skip

        try:
            # "create": a new version of the notebook, made and run on Kaggle
            entry = journal.remote(trace_id, service="kaggle", operation="create", resource=ref,
                                   summary=f"run {plan.source} on Kaggle as {ref}",
                                   prior_state=None, call=start, reversible=False)  # fmt: skip
        except Refused as refused:
            return {"planned": 1, "started": [], "skipped": [{**change, "reason": str(refused)}]}
        except RemoteEffectUnclear:
            raise
        except Exception as error:  # noqa: BLE001 - reported as not started, with the reason
            return {"planned": 1, "started": [], "skipped": [{**change, "reason": str(error)}]}
        after = entry.after_state or {}
        run_id = record_run(after, trace_id)
        started = {**change, "run_id": run_id, "ref": ref, "url": after["url"],
                   "version": after["version"],
                   "invalid_sources": after["invalid_sources"]}  # fmt: skip
        return {"planned": 1, "started": [started], "skipped": []}


class Refused(Exception):
    """Kaggle answered and did not start the run: nothing was made."""

    remote_not_applied = True


def record_run(after: dict[str, Any], trace_id: str) -> int:
    """Vesper's own record of a run Kaggle accepted (``memory/kaggleruns.py``), once per
    request: when one is already there for ``trace_id`` it is that one's id."""
    from vesper.memory import kaggleruns

    with kaggleruns.RunStore(key=kaggleruns.store_key()) as runs:
        existing = runs.by_trace(trace_id)
        number = existing.id if existing is not None else runs.add(
                        owner=str(after["owner"]), slug=str(after["slug"]),
                        version=after.get("version"), title=str(after.get("title") or ""),
                        source=str(after.get("source") or ""),
                        accelerator=str(after.get("accelerator") or ""), url=str(after["url"]),
                        trace_id=trace_id)  # fmt: skip
    if after.get("experiment"):
        from vesper.memory.experiments import ExperimentStore, store_key

        info = after["experiment"]
        with ExperimentStore(key=store_key()) as store:
            store.submitted(
                info["id"], nonce=info["nonce"], run_id=number, version=after.get("version")
            )
    return number


def record_recovered(entry: Any, trace_id: str) -> bool:
    """W03 (``core/recovery.FINISHERS``): a start Kaggle accepted before vesper stopped,
    recorded once. True when it was added now, False when it was already there."""
    from vesper.memory import kaggleruns

    with kaggleruns.RunStore(key=kaggleruns.store_key()) as runs:
        existing = runs.by_trace(trace_id) is not None
    record_run(entry.after_state or {}, trace_id)
    return not existing


def run_egress(source: str = "", accelerator: str = "gpu", **_: object) -> list[tuple[str, str]]:
    """What ``kaggle.run`` sends, and where: the notebook's code, to the owner's own account."""
    name = Path(source).name if source else "the notebook"
    return [(f"the code of {name} (outputs emptied), to your own Kaggle account, private",
             "api.kaggle.com")]  # fmt: skip


run = RunAction()
