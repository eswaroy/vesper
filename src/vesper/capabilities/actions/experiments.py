"""Approved reproducible Kaggle submissions, using the existing irreversible-effect ledger."""

import math
import uuid
from dataclasses import replace

from vesper.capabilities.actions import kaggle as runner
from vesper.capabilities.tools import kaggle
from vesper.core import experiments as contract
from vesper.core.experiment_runtime import render
from vesper.memory import experiments as storage
from vesper.memory.experiments import ExperimentStore


def _quota(packet, *, owner=None):
    with kaggle.session() as account:
        if owner is not None and account.username.casefold() != owner.casefold():
            raise ValueError("the selected Kaggle account changed after review")
        if packet["intended"]["hardware"] == "cpu":
            return None
        quota = kaggle.gpu_quota(account)
    left = quota.get("left_hours")
    if (
        type(left) not in {int, float}
        or not math.isfinite(left)
        or left * 3600 < packet["intended"]["budget_seconds"]
    ):
        raise ValueError("fresh GPU quota is unknown or insufficient for this compute budget")
    return quota


def _resume(store, packet):
    if not packet["resume"]:
        return
    selected = packet["resume"]
    parent = store.get(selected["parent"])
    if (
        not parent
        or parent["state"] not in {"failed", "interrupted", "timed_out"}
        or not parent["observed"]
    ):
        raise ValueError("resume needs a recorded interrupted/failed parent result")
    if packet["identity"] != parent["packet"]["identity"]:
        raise ValueError(
            "resume identity differs from its parent code/data/config/seed/environment"
        )
    if not any(
        a["role"] == "checkpoint" and a["sha256"] == selected["sha256"]
        for a in parent["observed"]["artifacts"]
    ):
        raise ValueError("selected checkpoint is not an artifact of this parent result")


def _submission_safety(plan, packet, nonce):
    contract.safe(
        {
            "code": packet["code"]["text"],
            "configuration": packet["intended"]["configuration"],
            "environment": packet["intended"]["environment"],
        },
        normal=True,
    )
    body = dict(plan.body)
    prefix = plan.owner + "/"
    if body.get("slug") != prefix + plan.slug:
        raise ValueError("submission account identity differs from the reviewed plan")
    # This exact authenticated account prefix is required by Kaggle's protocol. It is not
    # free text: the owner is bound by plan_run and rechecked through the live session at apply.
    # The actual body remains unchanged. Titles, code, configuration and every remaining
    # identifier component still pass the complete vault-aware content gate.
    body["slug"] = plan.slug
    for field in ("datasetDataSources", "kernelDataSources", "modelDataSources"):
        body[field] = [
            v[len(prefix) :] if isinstance(v, str) and v.startswith(prefix) else v
            for v in body.get(field, [])
        ]
    opaque = [
        nonce,
        packet["identity"],
        packet["code"]["sha256"],
        *(d["sha256"] for d in packet["datasets"]),
    ]
    if packet["resume"]:
        opaque.append(packet["resume"]["sha256"])
    contract.safe(body, normal=True, opaque=opaque)


class StartAction:
    def __call__(self, **params):
        return self.plan(**params)

    def plan(self, experiment_id: int):
        with ExperimentStore(key=storage.store_key()) as store:
            row = store.get(experiment_id)
            if row is None or row["state"] != "prepared":
                raise ValueError("select a prepared experiment; a previous claim is never retried")
            packet = row["packet"]
            _resume(store, packet)
        contract.check_inputs(packet)
        contract.safe(
            {
                "code": packet["code"]["text"],
                "configuration": packet["intended"]["configuration"],
                "environment": packet["intended"]["environment"],
            },
            normal=True,
        )
        quota = _quota(packet)
        plan = runner.plan_run(
            source=packet["code"]["path"], accelerator=packet["intended"]["hardware"], quota=quota
        )
        nonce = uuid.uuid4().hex
        plan.body["text"] = render(packet, nonce)
        plan.body["enableInternet"] = (
            False  # no unpinned installation/download during reproducible jobs
        )
        _submission_safety(plan, packet, nonce)
        plan.experiment = {
            "id": experiment_id,
            "nonce": nonce,
            "identity": packet["identity"],
            "body_hash": contract.digest(plan.body),
        }
        plan.changes[0] = replace(
            plan.changes[0],
            text=plan.changes[0].text + "; " + f"experiment {experiment_id}: "
            f"seed {packet['intended']['seed']}, code/data pinned, internet off, "
            f"hard worker-group deadline {packet['intended']['budget_seconds']} seconds; "
            "load only the selected compatible checkpoint; keep failures and negative results",
        )
        return plan

    def apply(self, plan, *, journal, trace_id):
        info = plan.experiment
        with ExperimentStore(key=storage.store_key()) as store:
            row = store.get(info["id"])
            if row is None:
                raise ValueError("experiment was forgotten after review")
            packet = row["packet"]
            contract.check_inputs(packet)
            _resume(store, packet)
            _quota(packet, owner=plan.owner)
            if contract.digest(plan.body) != info["body_hash"]:
                raise ValueError("reviewed submission payload changed")
            _submission_safety(plan, packet, info["nonce"])
            store.claim(
                info["id"], nonce=info["nonce"], body_hash=info["body_hash"], trace_id=trace_id
            )
        try:
            result = runner.run.apply(plan, journal=journal, trace_id=trace_id)
        except Exception:
            with ExperimentStore(key=storage.store_key()) as store:
                store.conn.execute(
                    "UPDATE experiments SET state='uncertain' WHERE id=? AND state='submitting'",
                    (info["id"],),
                )
            raise
        if not result.get("started"):
            with ExperimentStore(key=storage.store_key()) as store:
                store.conn.execute(
                    "UPDATE experiments SET state='failed' WHERE id=? AND state='submitting'",
                    (info["id"],),
                )
        return {
            **result,
            "experiment_id": info["id"],
            "_sensitivity": "HIGH",
            "experiment_sources": [row["source_trace_id"]] if row["source_trace_id"] else [],
        }


def egress(**params):
    return [
        (
            "the approved script and pinned runtime/configuration, to your private Kaggle account",
            kaggle.HOST,
        )
    ]


start = StartAction()
