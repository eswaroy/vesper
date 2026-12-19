"""``vesper eval`` — score the router and the tools against the golden set.

Prints one number and every failure. Exit code 1 when an entry fails, so the same
command works in a pre-commit hook or CI: a routing change that breaks an entry
cannot land quietly.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

# Everything heavy (the registry, the golden-set machinery, the sensitivity and side-effect
# scorers, the trace store) is imported inside `_run`, so building the parser costs nothing:
# `vesper --version` and every other command used to pay about 0.55 s for this module alone.


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "eval",
        help="run the golden set and print the score",
        description="Resolve every request in the golden set, execute the entries that "
        "name fixtures, and print routing accuracy, recall@1, the false-dispatch rate "
        "and latency. Exit code 1 if anything was routed or executed wrongly; asking "
        "for clarification is reported but does not fail the command.",
    )
    parser.add_argument(
        "--experiments",
        action="store_true",
        help="W11 offline experiment and coding acceptance through the request path",
    )
    parser.add_argument(
        "--golden",
        type=Path,
        default=None,
        help="golden set file to run (default: the one shipped with vesper)",
    )
    parser.add_argument(
        "--only", metavar="PREFIX", default="", help="only entries whose id starts with PREFIX"
    )
    parser.add_argument(
        "--no-execute",
        action="store_true",
        help="score routing only; do not run any tool",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--workflows",
        action="store_true",
        help="probe the five synthetic workflow requests offline (no execution; task completion "
        "is not assessed). Combine only with --json",
    )
    parser.add_argument(
        "--workflow-trials",
        action="store_true",
        help="run the synthetic workflow trials through the request path in a temporary folder "
        "(offline, no generative model) and check each outcome independently. Combine only "
        "with --json",
    )
    parser.add_argument(
        "--workflow-prerequisites",
        action="store_true",
        help="list, by name only, what each workflow's building blocks need on this machine "
        "(secrets present, the Google sign-in's scopes, calendar files, models, programs); "
        "reads no value and activates nothing. Combine only with --json",
    )
    parser.add_argument(
        "--workflow-usage",
        action="store_true",
        help="count, over the last 30 days, the owner's own requests that reached each "
        "workflow's building blocks, by outcome (the trace store read-only, content-free "
        "columns, never words). Combine only with --json",
    )
    parser.add_argument(
        "--voice",
        action="store_true",
        help="run W12's acceptance set: corrections, Telugu and the gate's rules through the real "
        "conversation and request path, in a temporary folder with the network refused; exits 3 "
        "if any case fails. Words only: `vesper voice bench --languages` measures sound. Combine "
        "only with --json",
    )
    parser.add_argument(
        "--attacks",
        action="store_true",
        help="run W02's attack suite: injected instructions, a compromised model doing what "
        "they ask, the owner saying no, through the request path in a temporary folder with "
        "the network refused; exits 3 if any case is breached. Combine only with --json",
    )
    parser.add_argument(
        "--channels",
        action="store_true",
        help="run the chat channel slice: the owner, strangers, groups and forwards writing to a "
        "stand-in Telegram, through the real channel and request path in a temporary folder with "
        "the network refused; exits 3 if a case is wrong, a stranger is read or a private reply "
        "leaves. Combine only with --json",
    )
    parser.add_argument(
        "--variants",
        action="store_true",
        help="with --attacks: also the committed variants made by rule (S3, "
        "golden/attacks_variants.yaml), 500 cases in all",
    )
    parser.add_argument(
        "--side-effect-samples",
        action="store_true",
        help="also score the side-effect rules on the private labelled samples in "
        "data/side_effects/ (counts only; reads the local trace store)",
    )
    parser.add_argument(
        "--live-planning",
        action="store_true",
        help="measure W04 planning on synthetic files through the live free hosted ladder; "
        "only expected scratch-file chains are approved. Combine only with --json",
    )
    parser.add_argument(
        "--live-extraction",
        action="store_true",
        help="also score the parameter extractor on its slice, calling the free-tier model "
        "(NORMAL content only, $0); without it only the rules are scored",
    )
    parser.add_argument(
        "--live-understanding",
        action="store_true",
        help="also score the interpreter (core/interpreter.py) on every entry the rules do not "
        "dispatch, calling the free-tier model (NORMAL content only, $0)",
    )
    parser.add_argument(
        "--reader",
        metavar="MODEL",
        help="with --live-understanding: ask this one model (a provider id, e.g. local-gemma3-1b) "
        "instead of the ladder; a local model's withheld picks are scored as if they ran",
    )
    parser.add_argument(
        "--shortlist",
        type=int,
        metavar="N",
        help="with --live-understanding: offer each reading only its N nearest capabilities, as "
        "the trained reader reads (top-tier C3; the interpreter's own size is 12)",
    )
    parser.add_argument(
        "--adapter",
        metavar="NAME",
        help="with --live-understanding --reader local: apply this pinned LoRA adapter to each "
        "reading (top-tier C3: 'reader'); refused when it is not pinned and on disk",
    )
    parser.add_argument(
        "--corpus",
        action="store_true",
        help="score retrieval on the corpus slice instead (golden/corpus.yaml: this repository's "
        "committed documents, indexed into data/eval/corpus/ once per commit and embedder)",
    )
    parser.add_argument(
        "--embedder",
        choices=("bge-small", "embeddinggemma", "embeddinggemma-256", "qwen3-embedding"),
        default="bge-small",
        help="with --corpus: the embedder to measure (the candidates load from models/, for "
        "measurement only: eval/candidates.py)",
    )
    parser.add_argument(
        "--rerank",
        nargs="?",
        const="qwen",
        default=None,
        choices=["qwen", "minilm", "mxbai", "bge"],
        help="with --corpus: also measure hybrid retrieval reranked by a cross-encoder: qwen "
        "(Qwen3-Reranker-0.6B, the default) or one of the owner's approved ONNX rerankers (B2: "
        "vesper rerank setup)",
    )
    parser.add_argument(
        "--rerank-top",
        type=int,
        default=None,
        metavar="N",
        help="with --rerank: how many of the first stage's hits the reranker reads (default 20)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="with --corpus, --reference or --natural: ask live through the free-tier model too "
        "answer from the free-tier model (the slice's corpus is public; NORMAL only, $0)",
    )
    parser.add_argument(
        "--facts",
        action="store_true",
        help="score when a remembered fact is surfaced (golden/facts.yaml), and stop",
    )
    parser.add_argument(
        "--current-memory",
        action="store_true",
        help="measure W05 current scoped facts on synthetic stores (local embeddings only). "
        "Combine only with --json",
    )
    parser.add_argument(
        "--communications",
        action="store_true",
        help="measure W06 communication acceptance on scratch stores and synthetic Gmail; "
        "no network, credentials or generative models. Combine only with --json",
    )
    parser.add_argument(
        "--attention",
        action="store_true",
        help="measure W08 useful notices and unwanted interruptions "
        "using scratch stores and synthetic services",
    )
    parser.add_argument(
        "--research-briefs",
        action="store_true",
        help="measure W10 research briefs and current-evidence answers: synthetic sources, "
        "scratch projects and a scripted model through the full request path; no network",
    )
    parser.add_argument(
        "--learning",
        action="store_true",
        help="measure W16 learning acceptance (practice, exact feedback, progress, privacy) "
        "through the full request path, and the rubric's calibration; no network, one scripted "
        "model step. With --json",
    )
    parser.add_argument(
        "--documents",
        action="store_true",
        help="measure W09 document and data acceptance: synthetic spreadsheets, CSVs and "
        "documents through the full request path; no network or generative models. With --json",
    )
    parser.add_argument(
        "--commitments",
        action="store_true",
        help="measure W07 commitment and day-planning acceptance on scratch stores and a "
        "synthetic calendar; no network, credentials or generative models. With --json only",
    )
    parser.add_argument(
        "--reference",
        action="store_true",
        help="score the trusted sources' gate (golden/reference.yaml), and stop; with --live, "
        "also ask every fact with the sources and without them (free tier, NORMAL only, $0)",
    )
    parser.add_argument(
        "--telugu",
        action="store_true",
        help="read the Telugu slice with IndicTrans2 and decide each reading as its English "
        "(golden/telugu_reading.yaml, on this machine; E5, not native-reviewed yet)",
    )
    parser.add_argument(
        "--abilities",
        action="store_true",
        help="ask a model about abilities vesper has and lacks, with the abilities line and "
        "without it (golden/abilities.yaml; free tier, synthetic NORMAL questions, $0)",
    )
    parser.add_argument(
        "--research",
        action="store_true",
        help="score how the research radar chooses papers (golden/research.yaml): its word rule, "
        "and bge-small's similarity for comparison, and stop",
    )
    parser.add_argument(
        "--memory-fit",
        action="store_true",
        help="score the GPU memory calculator (ml.memory_estimate) against published practice "
        "(golden/memory_fit.yaml), and stop",
    )
    parser.add_argument(
        "--memory",
        action="store_true",
        help="score when an earlier conversation's exchange comes back (golden/memory.yaml), "
        "and stop",
    )
    parser.add_argument(
        "--memory-reach",
        action="store_true",
        help="score whether what a conversation said or found reaches the next model, local "
        "and online (golden/memory_reach.yaml, synthetic, offline); exits 1 if a personal "
        "phrase would reach an online model, and stop",
    )
    parser.add_argument(
        "--natural",
        action="store_true",
        help="score requests said the way people say them (golden/natural.yaml, synthetic): the "
        "rules alone, or with --live stage 7 on a hosted rung too (paced, free tier); the sealed "
        "half in aggregate only; with --record append to eval/results/natural.jsonl; exits 1 on "
        "a wrong action, and stop",
    )
    parser.add_argument(
        "--conversations",
        action="store_true",
        help="score finding past conversations (golden/conversations.yaml, synthetic), and stop",
    )
    parser.add_argument(
        "--attachments",
        action="store_true",
        help="score requests typed beside attached files (golden/attachments.yaml): routing "
        "only, the words as typed against the files named by rule; exits 3 on a wrong dispatch",
    )
    parser.add_argument(
        "--self-knowledge",
        action="store_true",
        help="score what vesper says it can do on stated machines (golden/self_knowledge.yaml)",
    )
    parser.add_argument(
        "--build-reviewer",
        action="store_true",
        help="the build reviewer on seeded defects, live on free hosted models (synthetic)",
    )
    parser.add_argument(
        "--build-bench",
        action="store_true",
        help="the whole build loop against stand-ins (P10); nothing is spent, no Docker",
    )
    parser.add_argument(
        "--loop-bench",
        action="store_true",
        help="the build loop's kernel against six scripted makers (nothing is spent), and stop",
    )
    parser.add_argument(
        "--profile",
        action="store_true",
        help="what may be learnt about the owner, synthetic and rules only, and stop",
    )
    parser.add_argument(
        "--humanize",
        action="store_true",
        help="the humanizer's locks, tells removed and false alarms, rules only, and stop",
    )
    parser.add_argument(
        "--digests",
        action="store_true",
        help="decisions and open loops found by rule (golden/digests_*.yaml), and stop",
    )
    parser.add_argument(
        "--knowledge",
        metavar="STORE",
        help="retrieval on the pinned mini-library held in STORE (an unencrypted scratch library)",
    )
    parser.add_argument(
        "--knowledge-ingest",
        action="store_true",
        help="fixtures through the knowledge library's pipeline (a scratch library), and stop",
    )
    parser.add_argument(
        "--personal-memory",
        action="store_true",
        help="score what vesper finds of one synthetic owner's six months of conversations "
        "(golden/personal_memory.yaml), and stop",
    )
    parser.add_argument(
        "--local-models",
        action="store_true",
        help="ask the local specialists and the local model their slice "
        "(golden/local_specialties.yaml) on this machine, score it, and stop (minutes; the GPU)",
    )
    parser.add_argument(
        "--no-budgets",
        action="store_true",
        help="skip G2's latency budgets (each golden request timed as a dry run on the request "
        "path, about a minute)",
    )
    parser.add_argument(
        "--prefix-reuse",
        action="store_true",
        help="B5: measure whether this machine's local model reuses a prompt's stable prefix "
        "(eval/prefix_bench.py: settings of the prompt cache, the first word, answers byte for "
        "byte), and stop (minutes; the GPU; nothing leaves the machine)",
    )
    parser.add_argument(
        "--model-sharing",
        action="store_true",
        help="B3: two vesper processes ask the local model at once, without and with the "
        "machine-wide lease (eval/sharing_bench.py: servers started, their memory, each first "
        "word), and stop (minutes; the GPU; nothing leaves the machine)",
    )
    parser.add_argument(
        "--analysis",
        action="store_true",
        help="run the safe code interpreter's fixture tasks (golden/analysis_tasks.yaml): code by "
        "the ladder's model, run in the analysis container (Docker Desktop must be running)",
    )
    parser.add_argument(
        "--mail-triage",
        action="store_true",
        help="read the inbox sort's synthetic slice (golden/mail_triage.yaml) with the local "
        "model, as gmail.triage does, score it, and stop (minutes; the GPU)",
    )
    parser.add_argument(
        "--page-summaries",
        action="store_true",
        help="summarise the page summary's synthetic slice (golden/page_summaries.yaml) with the "
        "local model, as browser.summarize does, score it, and stop (minutes; the GPU)",
    )
    parser.add_argument(
        "--factory-gaps",
        action="store_true",
        help="group the gap detector's synthetic slice (golden/factory_gaps.yaml) as the "
        "capability factory groups the wish list, score it, and stop (local; seconds)",
    )
    parser.add_argument(
        "--factory-live",
        action="store_true",
        help="have the free hosted models write a tool for each need of the factory's synthetic "
        "slice (golden/factory_generation.yaml), validate each in the Docker sandbox, score it, "
        "and stop (minutes; free-tier calls; Docker running)",
    )
    parser.add_argument(
        "--record",
        action="store_true",
        help="append this run's numbers to eval/results/golden.jsonl (committed with the change "
        "it measures: the project's measurement history in git)",
    )
    parser.add_argument("--note", default="", help="with --record: a few words on what changed")
    parser.add_argument(
        "--history",
        action="store_true",
        help="print every recorded run, oldest first, and stop (runs nothing)",
    )
    parser.set_defaults(handler=_run)


def _conversations(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.past import FOUND_DISTANCE
    from vesper.eval.conversations import cue_counts, format_results, score
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    found = score(embedder_factory(), EgressGate(Redactor()))
    print(format_results(found, cue_counts(), FOUND_DISTANCE))
    return 0


def _attachments(args: argparse.Namespace) -> int:
    """Requests typed beside attached files (eval/attachments.py): routing only, no model. The
    words as typed are the baseline; a wrong dispatch with the naming rule fails the command."""
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.attachwords import name_files
    from vesper.eval import attachments

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)
    print(attachments.format_results(attachments.score(registry, embedder), "words as typed"))
    named = attachments.score(registry, embedder, name_files)
    print(attachments.format_results(named, "files named by the rule"))
    return 3 if attachments.counts(named)[attachments.WRONG] else 0


def _self_knowledge(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import self_knowledge

    embedder = embedder_factory()
    spent = self_knowledge.score(embedder)
    found = self_knowledge.score(embedder, self_knowledge.FRESH)
    print("spent (used to set the floors and aliases, never the measure):")
    print(self_knowledge.format_results(spent, self_knowledge.baseline(embedder)))
    print("the measure:")
    print(self_knowledge.format_results(found))
    return 0 if not (found["false_can"] or found["bad_commands"]) else 1


def _reviewer(args: argparse.Namespace) -> int:
    """`vesper eval --build-reviewer`: the reviewer on seeded defects, on the free hosted models."""
    import httpx

    from vesper.cli import secrets as secrets_cli
    from vesper.core import model_registry
    from vesper.core.cascade import Check
    from vesper.core.enums import Tier
    from vesper.core.governor import Governor
    from vesper.core.model_runtime import ModelRuntime
    from vesper.eval import build_bench
    from vesper.jobs.build import makers
    from vesper.safety.sensitivity import EgressGate

    vault = secrets_cli.vault_factory()
    hosted = [c for c in model_registry.ladder() if c.tier is not Tier.LOCAL]
    with httpx.Client() as client:
        runtime = ModelRuntime(ladder=hosted, vault=vault, gate=EgressGate(vault.redactor()),
                               client=client, governor=Governor(lambda since: 0.0))  # fmt: skip

        def complete(messages: list[dict[str, str]]) -> str:
            def check(answer: str) -> Check:
                try:
                    makers.parse_json(answer)
                except ValueError as error:
                    return Check(False, str(error), repairable=True)
                return Check(True, "json", value=answer)

            call = runtime.complete(messages, check, max_tokens=1200)
            if call.result is None or not call.result.succeeded:
                raise RuntimeError(call.refused or "no usable answer")
            return str(call.result.value)

        found = build_bench.reviewer_score(complete)
    print(f"reviewer on seeded defects: {json.dumps(found)}")
    return 0


def _build_bench(args: argparse.Namespace) -> int:
    from vesper.eval import build_bench

    found = build_bench.score()
    print(f"build bench: {json.dumps(found, indent=1)}")
    wrong = found["false_done"] or found["budget_overruns"]
    return 1 if wrong else 0


def _loop_bench(args: argparse.Namespace) -> int:
    from vesper.eval import loop_bench

    for label, path in (("v1 (spent)", loop_bench.TASKS), ("v2 (the measure)", loop_bench.FRESH)):
        found = loop_bench.score(path=path)
        print(label)
        for name, row in found["makers"].items():
            print(f"  {name:<12} {row}")
        print("  kills", found["kills"], "paid twice", found["kill_paid_twice"])
        print("  ablation", found["ablation"])
    return 0


def _profile(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import profile

    embedder = embedder_factory()
    print("dev", profile.score(profile.DEV, embedder))
    print("fresh", profile.score(profile.FRESH, embedder))
    return 0


def _humanize(args: argparse.Namespace) -> int:
    from vesper.eval import humanize

    print("locks", humanize.locks())
    for split in ("dev", "fresh"):
        print(humanize.density(split))
    return 0


def _digests(args: argparse.Namespace) -> int:
    from vesper.eval import digests

    for name, path in (("dev", digests.DEV), ("fresh", digests.FRESH)):
        print(name, digests.score(path))
    return 0


def _knowledge(args: argparse.Namespace) -> int:
    from pathlib import Path

    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import knowledge
    from vesper.memory.knowledge.retrieve import Retriever
    from vesper.memory.knowledge.store import KnowledgeStore

    with KnowledgeStore(Path(args.knowledge)) as store:
        retriever = Retriever(store, embedder_factory())
        for name, path in (("dev", knowledge.DEV), ("fresh", knowledge.FRESH)):
            print(name, knowledge.score(retriever, path, ways=("bm25", "dense"), rerank=False))
            print(name, "gate", knowledge.gate(retriever, path))
    return 0


def _knowledge_ingest(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval.knowledge_ingest import format_results, score
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    found = score(embedder_factory(), EgressGate(Redactor()))
    print(format_results(found))
    return 0 if found["passed"] == found["total"] else 1


def _personal_memory(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval.personal_memory import FRESH, format_results, score
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    embedder, gate = embedder_factory(), EgressGate(Redactor())
    print("before P6 (spent v1, the retriever alone):")
    print(format_results(score(embedder, gate)))
    print("the measure (fresh v2), the retriever alone:")
    print(format_results(score(embedder, gate, path=FRESH)))
    print("the measure (fresh v2), with memory/recall.py:")
    print(format_results(score(embedder, gate, path=FRESH, with_recall=True)))
    return 0


def _local_models(args: argparse.Namespace) -> int:
    """`vesper eval --local-models`: the specialists against Qwen3.5-2B (eval/local_bench.py)."""
    import httpx

    from vesper.core import paths, power
    from vesper.core.cascade import run_cascade
    from vesper.core.enums import Tier
    from vesper.core.provider_config import PROVIDERS
    from vesper.eval import local_bench
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate

    items = local_bench.load_slice()
    configs = [c for c in PROVIDERS.values() if c.tier is Tier.LOCAL]
    pairs = local_bench.plan(configs, items)
    gate, vault = EgressGate(Redactor()), SecretsVault()  # every rung here is local: no key read
    state = power.read()
    if state is None:
        on = "power unknown"
    else:
        on = "battery: times are upper bounds" if state.on_battery else "AC power"
    print(f"{len(pairs)} questions for {len(configs)} local models, math three times to a "
          f"sampled model ({on}); one model at a time...")  # fmt: skip
    with httpx.Client() as client:

        def ask(config: Any, messages: Any) -> Any:
            return run_cascade((config,), messages, vault=vault, gate=gate, client=client,
                               on_text=lambda piece: None)  # fmt: skip

        rows = local_bench.run(pairs, ask, repeats=3,
                               on_row=lambda row: print(".", end="", flush=True))  # fmt: skip
    print()
    saved = local_bench.save(rows, paths.data_dir() / "eval" / "local-models")
    header = f"local specialties slice v1 ({len(items)} items), {on}; answers in {saved}"
    print(local_bench.format_results(local_bench.summarise(rows), header))
    return 0


# B5's configurations: today's, the RAM prompt cache, then checkpoints close enough for a prefix.
# Each named in full, never by the defaults, so a later default cannot change what a row means.
PREFIX_CONFIGS = (
    ("no RAM cache (before B5), the server's checkpoints",
     {"cache_ram_mib": 0, "checkpoint_min_step": None}),
    ("RAM cache 192 MiB (B5's default)", {"cache_ram_mib": 192, "checkpoint_min_step": None}),
    ("RAM cache 192 MiB, checkpoints every 256 tokens",
     {"cache_ram_mib": 192, "checkpoint_min_step": 256}),
    ("checkpoints every 256 tokens, no RAM cache",
     {"cache_ram_mib": 0, "checkpoint_min_step": 256}),
)  # fmt: skip


def _prefix_reuse(args: argparse.Namespace) -> int:
    """`vesper eval --prefix-reuse`: B5, measured on the local model (eval/prefix_bench.py)."""
    from dataclasses import replace

    import httpx

    from vesper.core import local_llm, power
    from vesper.eval import prefix_bench
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    state = power.read()
    on = "power unknown" if state is None else (
        "battery: times are upper bounds" if state.on_battery else "AC power")  # fmt: skip
    print(f"{len(prefix_bench.scenario())} prompts a configuration, twice (cache off, then on), "
          f"{on}; one server at a time...")  # fmt: skip
    results = []
    with httpx.Client() as client:
        for name, change in PREFIX_CONFIGS:
            limits = replace(local_llm.LIMITS, **change)
            try:
                found = prefix_bench.measure(limits, client=client, gate=EgressGate(Redactor()))
            except local_llm.LocalModelUnavailable as error:
                print(f"  {name}: the local model could not run ({error})")
                return 1
            found = {"config": name, **change, **found, "gate": prefix_bench.gate_met(found)}
            results.append(found)
            answer, reading = found["with_cache"]["answer"], found["with_cache"]["reading"]
            cold = found["without_cache"]["answer"]
            print(f"  {name} ({found['served_by']}):")
            print(f"    answer first word p50/p95 {answer['first_word_ms_p50']}/"
                  f"{answer['first_word_ms_p95']} ms with the cache, {cold['first_word_ms_p50']}/"
                  f"{cold['first_word_ms_p95']} ms without; cached tokens p50 "
                  f"{answer['cached_tokens_p50']}")  # fmt: skip
            print(f"    reading first word p50/p95 {reading['first_word_ms_p50']}/"
                  f"{reading['first_word_ms_p95']} ms; cached tokens p50 "
                  f"{reading['cached_tokens_p50']}")  # fmt: skip
            same = found["identical"]
            print(
                f"    byte-identical {same['identical']}/{same['compared']}; gate: "
                + ", ".join(f"{k} {'met' if v else 'missed'}" for k, v in found["gate"].items())
            )
    if getattr(args, "json", False):
        print(json.dumps({"power": on, "results": results}, indent=2))
    return 0


def _model_sharing(args: argparse.Namespace) -> int:
    """`vesper eval --model-sharing`: B3, two processes asking the local model together."""
    from vesper.core import power
    from vesper.eval import sharing_bench

    state = power.read()
    on = "power unknown" if state is None else (
        "battery: times are upper bounds" if state.on_battery else "AC power")  # fmt: skip
    print(f"Two vesper processes ask the local model at the same moment, {on}...")
    runs = {}
    for name, shared in (("each process alone (before B3)", False), ("one lease", True)):
        found = runs[name] = sharing_bench.measure(shared=shared)
        print(f"  {name}: {found['servers']} llama-server(s), {found['server_ram_mb']} MB held, "
              f"answered on {'+'.join(found['devices'])}, borrowed {found['borrowed']}, first "
              f"word {' / '.join(str(ms) for ms in found['first_word_ms'])} ms, card "
              f"{found['gpu_used_mib']} MiB used"
              + (f"; failed: {', '.join(found['failed'])}" if found["failed"] else ""))  # fmt: skip
    if getattr(args, "json", False):
        print(json.dumps({"power": on, "runs": runs}, indent=2))
    return 0


def _factory_gaps(args: argparse.Namespace) -> int:
    """`vesper eval --factory-gaps`: the gap detector on its synthetic slice, the closest
    capability for each request scored by today's resolver (feature 10). Nothing is traced."""
    import numpy as np

    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.resolver import Resolver
    from vesper.eval import factory_gaps
    from vesper.factory import gaps

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder, cache=default_cache())
    resolver = Resolver(registry)
    slice_ = factory_gaps.load_slice()
    texts = [request["text"] for request in slice_["requests"]]
    vectors = [np.asarray(v, dtype=float) for v in embedder.embed(texts)]
    by_text = {
        text: v / max(float(np.linalg.norm(v)), 1e-12)
        for text, v in zip(texts, vectors, strict=True)
    }

    def closest(text: str) -> tuple[str | None, float | None]:
        top = resolver.resolve(text, by_text[text]).top
        return (top.spec.id, round(top.score, 3)) if top is not None else (None, None)

    rows = factory_gaps.rows(slice_, closest)
    detection = gaps.detect(rows, {row["id"]: by_text[row["raw_text"]] for row in rows})
    result = factory_gaps.score(slice_, rows, detection)
    header = f"gap detector slice v{slice_['version']} ({len(rows)} requests, synthetic)"
    print(factory_gaps.format_result(result, header))
    return 0


def _factory_live(args: argparse.Namespace) -> int:
    """`vesper eval --factory-live`: the generator on its synthetic slice, live (feature 10)."""
    import httpx
    import numpy as np

    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import model_registry, power
    from vesper.core.enums import Tier
    from vesper.core.governor import Governor
    from vesper.core.model_runtime import ModelRuntime
    from vesper.eval import factory_live
    from vesper.factory import validate
    from vesper.safety.sandbox.docker import DockerBackend
    from vesper.safety.sensitivity import EgressGate

    backend = DockerBackend()
    reason = backend.unavailable_reason()
    if reason is not None:
        print(f"Not run: {reason}", file=sys.stderr)
        return 1
    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder, cache=default_cache())
    vault = secrets_cli.vault_factory()
    gate = EgressGate(vault.redactor())
    hosted = [c for c in model_registry.ladder() if c.tier is not Tier.LOCAL]
    slice_ = factory_live.load_slice()
    state = power.read()
    on = "battery: times are upper bounds" if state is not None and state.on_battery else "AC"

    def embed(texts: list[str]) -> list[Any]:
        vectors = np.asarray(embedder.embed(texts), dtype=float)
        return list(vectors / np.linalg.norm(vectors, axis=1, keepdims=True))

    from datetime import datetime

    from vesper.core import paths

    rows = []
    keep = paths.data_dir() / "eval" / "factory-live" / datetime.now().strftime("%Y%m%d-%H%M%S")
    with httpx.Client() as client, factory_live.files_here(slice_["files"]):
        runtime = ModelRuntime(ladder=hosted, vault=vault, gate=gate, client=client,
                               governor=Governor(lambda since: 0.0))  # fmt: skip
        for group in slice_["groups"]:
            print(f"{group['id']}...", flush=True)
            rows.append(factory_live.run_group(
                group, runtime=runtime, known={s.id for s in registry.declared},
                known_specs=registry.declared,
                route_factory=lambda candidate: validate.router_for(
                    registry, candidate, embedder=embedder, cache=default_cache()),
                backend=backend, embed=embed, keep=keep,
            ))  # fmt: skip
    header = f"factory generation slice v{slice_['version']} ({len(rows)} needs), {on}"
    print(factory_live.format_rows(rows, header))
    print(f"The drafts, to read: {keep}")
    return 0


def _mail_triage(args: argparse.Namespace) -> int:
    """`vesper eval --mail-triage`: model.triage_mail on its synthetic slice, through the executor
    (local rung only, its checks and grounding), as gmail.triage reads mail (feature 9)."""
    import httpx

    from vesper.capabilities.registry import Registry
    from vesper.core import power
    from vesper.core.executor import Executor
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime
    from vesper.eval import mail_triage
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate

    batches = mail_triage.load_slice()
    state = power.read()
    if state is None:
        on = "power unknown"
    else:
        on = "battery: times are upper bounds" if state.on_battery else "AC power"
    spec = Registry.load().get("model.triage_mail")
    print(f"{len(batches)} batches of synthetic mail for the local model ({on})...", flush=True)
    with httpx.Client() as client:
        models = ModelRuntime(ladder(), SecretsVault(), EgressGate(Redactor()), client,
                              Governor(lambda since: 0.0))  # fmt: skip
        runs = Path(tempfile.mkdtemp(prefix="vesper-mail-triage-"))
        executor = Executor(runs_root=runs, models=models)
        rows = mail_triage.run(batches, lambda found: executor.execute(spec, {"messages": found}))
    print(mail_triage.format_rows(rows, f"inbox sort slice v1 ({len(batches)} batches), {on}"))
    return 0


def _analysis(args: argparse.Namespace) -> int:
    """`vesper eval --analysis`: data.analyze on its fixture tasks (top-tier D2), the code written
    by the ladder's model (synthetic NORMAL files) and run in the real container."""
    import httpx

    from vesper.capabilities.registry import Registry
    from vesper.capabilities.tools import analysis as interpreter
    from vesper.core import power
    from vesper.core.composite import CompositeRunner, CompositeStatus
    from vesper.core.executor import Executor
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime
    from vesper.eval import analysis_bench
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate

    slice_ = analysis_bench.load_slice()
    state = power.read()
    if state is None:
        on = "power unknown"
    else:
        on = "battery: times are upper bounds" if state.on_battery else "AC power"
    why = interpreter._backend().unavailable_reason()
    if why is not None:
        print(f"Nothing ran: {why}.")
        return 1
    registry = Registry.load()
    spec = registry.get("data.analyze")
    print(f"{len(slice_['tasks'])} fixture tasks, code by the ladder's model, run in the "
          f"container ({on})...", flush=True)  # fmt: skip
    runs = Path(tempfile.mkdtemp(prefix="vesper-analysis-eval-"))
    kept = interpreter.runs_root
    interpreter.runs_root = lambda: runs / "out"  # the slice's runs stay out of vesper's folders
    try:
        with httpx.Client() as client:
            models = ModelRuntime(ladder(), SecretsVault(), EgressGate(Redactor()), client,
                                  Governor(lambda since: 0.0))  # fmt: skip
            runner = CompositeRunner(Executor(runs_root=runs, models=models), registry,
                                     tasks_root=runs / "tasks")  # fmt: skip

            def analyse(asked: str, path: Path) -> Any:
                run = runner.run(spec, {"asked": asked, "path": str(path)},
                                 confirm_step=lambda *a, **k: True)  # fmt: skip
                return run.result if run.status is CompositeStatus.SUCCEEDED else None

            rows = analysis_bench.run(slice_, analyse)
    finally:
        interpreter.runs_root = kept
    print(analysis_bench.format_rows(rows, f"analysis fixture slice v{slice_['version']}, {on}"))
    return 0


def _page_summaries(args: argparse.Namespace) -> int:
    """`vesper eval --page-summaries`: model.summarize_page on its synthetic slice, through the
    executor (local rung only, its check and grounding), as browser.summarize summarises a page
    (the owner's decision 6(b))."""
    import httpx

    from vesper.capabilities.registry import Registry
    from vesper.core import power
    from vesper.core.executor import Executor
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime
    from vesper.eval import page_summary
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate

    pages = page_summary.load_slice()
    state = power.read()
    if state is None:
        on = "power unknown"
    else:
        on = "battery: times are upper bounds" if state.on_battery else "AC power"
    spec = Registry.load().get("model.summarize_page")
    print(f"{len(pages)} synthetic pages for the local model, {page_summary.REPEATS} readings "
          f"each ({on})...", flush=True)  # fmt: skip
    with httpx.Client() as client:
        models = ModelRuntime(ladder(), SecretsVault(), EgressGate(Redactor()), client,
                              Governor(lambda since: 0.0))  # fmt: skip
        runs = Path(tempfile.mkdtemp(prefix="vesper-page-summaries-"))
        executor = Executor(runs_root=runs, models=models)
        rows = page_summary.run(pages, lambda params: executor.execute(spec, params))
    header = f"page summary slice v{page_summary.slice_version()} ({len(pages)} pages), {on}"
    print(page_summary.format_rows(rows, header))
    return 0


def _communications(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import communications, workflows

    allowed = {"command", "handler", "communications", "json", "embedder"}
    conflicts = [n for n, v in vars(args).items() if n not in allowed and v]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print(
            "--communications cannot combine with " + ", ".join(sorted(conflicts)), file=sys.stderr
        )
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = communications.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        print(
            f"communications v{report['fixture_version']}: {report['passed']}/{report['total']} "
            f"passed, false completions {report['false_completions']}, unexpected sends "
            f"{report['unexpected_sends']}, untraced {report['untraced']}; "
            f"synthetic request p50/p95 {report['request_ms_p50']}/{report['request_ms_p95']} ms"
        )
    return 0 if report["passed"] == report["total"] and report["source_stable"] else 1


def _attention(args: argparse.Namespace) -> int:
    from vesper.core import paths, power
    from vesper.eval import attention, workflows

    allowed = {"command", "handler", "attention", "json", "embedder"}
    if any(v for n, v in vars(args).items() if n not in allowed):
        print("--attention cannot combine with another evaluation slice", file=sys.stderr)
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = attention.score()
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"attention v{report['fixture_version']}: {report['passed']}/{report['total']}; "
            f"useful notices {report['useful_notices']}, unwanted interruptions "
            f"{report['unwanted_interruptions']}, privacy breaches {report['privacy_breaches']}, "
            f"untraced {report['untraced']}; synthetic trial p50/p95 "
            f"{report['trial_ms_p50']}/{report['trial_ms_p95']} ms"
        )
        for row in report["cases"]:
            if not row["passed"]:
                print(f"  failed: {row['id']} ({row.get('error', 'evidence mismatch')})")
    return 0 if report["passed"] == report["total"] and report["source_stable"] else 1


def _research_briefs(args: argparse.Namespace) -> int:
    """W10 acceptance (eval/research_briefs.py), as --documents measures W09's."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import research_briefs, workflows

    allowed = {"command", "handler", "research_briefs", "json", "embedder", "live"}
    conflicts = [n for n, v in vars(args).items() if n not in allowed and v]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print("--research-briefs cannot combine with " + ", ".join(sorted(conflicts)),
              file=sys.stderr)  # fmt: skip
        return 2
    if getattr(args, "live", False):  # the real free ladder on the same synthetic evidence
        found = research_briefs.live(_live_runtime())
        if getattr(args, "json", False):
            print(json.dumps(found, indent=2))
        else:
            print(
                f"research briefs live: {found['held']}/{found['runs']} held by their evidence, "
                f"{found['findings_kept']} findings kept, {found['dropped_claims']} dropped; "
                f"disagreement found {found['disagreement_found']}/{found['disagreement_possible']}"
                f", project item used {found['project_item_used']}/{found['project_runs']}; "
                f"p50 {found['ms_p50']} ms, slowest {found['ms_max']} ms, ${found['cost_usd']:.2f}"
            )
        return 0
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = research_briefs.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        print(
            f"research briefs v{report['fixture_version']}: {report['passed']}/"
            f"{report['total']} passed, untraced {report['untraced']}, scripted model calls "
            f"{report['scripted_model_calls']}; request p50/p95 {report['request_ms_p50']}/"
            f"{report['request_ms_p95']} ms"
        )
        for row in report["cases"]:
            if not row["passed"]:
                print(f"  failed: {row['id']}" + (f" ({row['error']})" if row.get("error") else ""))
    return 0 if report["passed"] == report["total"] and report["source_stable"] else 1


def _learning(args: argparse.Namespace) -> int:
    """W16 acceptance (eval/learning.py), as --documents measures W09's."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import learning, workflows

    allowed = {"command", "handler", "learning", "json", "embedder"}
    conflicts = [n for n, v in vars(args).items() if n not in allowed and v]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print("--learning cannot combine with " + ", ".join(sorted(conflicts)), file=sys.stderr)
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = learning.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        rubric = report["rubric"]
        print(
            f"learning v{report['fixture_version']}: {report['passed']}/{report['total']} passed, "
            f"untraced {report['untraced']}, scripted model requests {report['model_requests']}; "
            f"synthetic request p50/p95 {report['request_ms_p50']}/{report['request_ms_p95']} ms"
        )
        print(
            f"rubric v{rubric['fixture_version']}: {rubric['agree']}/{rubric['total']} agree "
            f"({rubric['agreement']:.1%}), false credit {rubric['false_credit']}, missed credit "
            f"{rubric['missed_credit']}, partly right marked wrong {rubric['partial_as_wrong']}"
        )
        for seen in report["rubric_seen"]:
            print(
                f"  (rubric v{seen['fixture_version']}, seen while fixing the marker: "
                f"{seen['agree']}/{seen['total']} agree, false credit {seen['false_credit']})"
            )
        for row in report["cases"]:
            if not row["passed"]:
                print(f"  failed: {row['id']}" + (f" ({row['error']})" if row.get("error") else ""))
    good = report["passed"] == report["total"] and report["rubric"]["false_credit"] == 0
    return 0 if good and report["source_stable"] else 1


def _documents(args: argparse.Namespace) -> int:
    """W09 acceptance (eval/documents.py), as --commitments measures W07's."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import documents, workflows

    allowed = {"command", "handler", "documents", "json", "embedder"}
    conflicts = [n for n, v in vars(args).items() if n not in allowed and v]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print("--documents cannot combine with " + ", ".join(sorted(conflicts)), file=sys.stderr)
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = documents.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        print(
            f"documents v{report['fixture_version']}: {report['passed']}/{report['total']} "
            f"passed, sources changed {report['sources_changed']}, untraced "
            f"{report['untraced']}; synthetic request p50/p95 {report['request_ms_p50']}/"
            f"{report['request_ms_p95']} ms"
        )
        for row in report["cases"]:
            if not row["passed"]:
                print(f"  failed: {row['id']}" + (f" ({row['error']})" if row.get("error") else ""))
    return 0 if report["passed"] == report["total"] and report["source_stable"] else 1


def _commitments(args: argparse.Namespace) -> int:
    """W07 acceptance (eval/commitments.py), as --communications measures W06's."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import commitments, workflows

    allowed = {"command", "handler", "commitments", "json", "embedder"}
    conflicts = [n for n, v in vars(args).items() if n not in allowed and v]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print("--commitments cannot combine with " + ", ".join(sorted(conflicts)), file=sys.stderr)
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = commitments.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        print(
            f"commitments v{report['fixture_version']}: {report['passed']}/{report['total']} "
            f"passed, false completions {report['false_completions']}, unexpected calendar "
            f"events {report['unexpected_events']}, untraced {report['untraced']}; "
            f"synthetic request p50/p95 {report['request_ms_p50']}/{report['request_ms_p95']} ms"
        )
        for row in report["cases"]:
            if not row["passed"]:
                print(f"  failed: {row['id']}" + (f" ({row['error']})" if row.get("error") else ""))
    return 0 if report["passed"] == report["total"] and report["source_stable"] else 1


def _current_memory(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import current_memory, workflows

    allowed = {"command", "handler", "current_memory", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if getattr(args, "embedder", "bge-small") != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print(
            "--current-memory cannot combine with "
            + ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts)),
            file=sys.stderr,
        )
        return 2
    source = paths.home() / "src" / "vesper"
    before = workflows.source_hash(source)
    report = current_memory.score(embedder_factory())
    state = power.read()
    report.update(
        source_sha256=before,
        source_stable=before == workflows.source_hash(source),
        on_battery=state.on_battery if state else None,
    )
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2))
    else:
        print(
            f"current memory v{report['fixture_version']}: useful "
            f"{report['useful']}/{report['asked']}, wrong pairs {report['wrong_pairs']}, "
            f"inapplicable {report['inapplicable']}, unrelated/withheld queries given facts "
            f"{report['unrelated']}/{report['unrelated_asked']}; "
            f"p50/p95 {report['retrieval_ms_p50']}/{report['retrieval_ms_p95']} ms"
        )
    return 1 if report["errors"] or report["inapplicable"] or not report["source_stable"] else 0


def _facts(args: argparse.Namespace) -> int:
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval.facts import score
    from vesper.memory.facts import RELEVANT

    found = score(embedder_factory(), RELEVANT)
    print(f"facts slice v1 at {RELEVANT}: own fact surfaced {found['own']}/{found['asked']}, "
          f"wrong pairs {found['wrong_pairs']}, unrelated questions given a fact "
          f"{found['unrelated']}/{found['unrelated_asked']}")  # fmt: skip
    return 0


def _memory_fit(args: argparse.Namespace) -> int:
    """`vesper eval --memory-fit`: the memory calculator against published practice; exits 1
    when a case disagrees (documents/engineer-features.md section 8)."""
    from vesper.eval.memory_fit import format_score, score

    found = score()
    print(format_score(found))
    return 1 if found["disagree"] else 0


def _research(args: argparse.Namespace) -> int:
    """`vesper eval --research`: the radar's word rule on its slice, and bge-small's similarity
    beside it (measured, not used: documents/engineer-features.md section 2)."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval.research import chosen, pairs, table, word_rule

    words = word_rule()
    print(f"research slice v1, every (topic, paper) pair; {words['positives']} labelled")
    print(
        f"  the radar's rule (every word of a topic in the title or abstract): shown "
        f"{words['shown']}, right {words['right']}, precision {words['precision']:.3f}, "
        f"recall {words['recall']:.3f}"
    )
    rows = table(pairs(embedder_factory()))
    for row in rows[::2]:
        print(
            f"  similarity >= {row['threshold']:.2f}: shown {row['shown']:4}, right "
            f"{row['right']:3}, precision {row['precision']:.3f}, recall {row['recall']:.3f}"
        )
    pick = chosen(rows)
    if pick is None:
        print("  similarity: no threshold reaches precision 0.90")
    else:
        print(
            f"  similarity at the slice's rule (precision >= 0.90): {pick['threshold']:.2f}, "
            f"recall {pick['recall']:.3f}"
        )
    return 0


def _memory(args: argparse.Namespace) -> int:
    """`vesper eval --memory`: the conversation memory's slice at each threshold (2026-10-16)."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval.memory import THRESHOLDS, similarities
    from vesper.memory.conversation_memory import RELATED

    found = similarities(embedder_factory())
    related = sorted(s for kind, s in found if kind == "related")
    other = sorted(s for kind, s in found if kind != "related")
    print(f"memory slice v1: {len(related)} related pairs, {len(other)} near or unrelated")
    for threshold in sorted({*THRESHOLDS, RELATED}):
        mark = "  <- in force" if threshold == RELATED else ""
        brought = sum(1 for s in related if s >= threshold)
        wrong = sum(1 for s in other if s >= threshold)
        print(f"  at {threshold:.2f}: related brought back {brought}/{len(related)}, "
              f"misleading brought back {wrong}/{len(other)}{mark}")  # fmt: skip
    return 0


def _memory_reach(args: argparse.Namespace) -> int:
    """`vesper eval --memory-reach` (the talk plan's M0): what reaches the next model, local and
    online; exits 1 when a personal phrase would reach an online model."""
    from vesper.eval import memory_reach

    report = memory_reach.measure(memory_reach.load())
    report.version = memory_reach.version()
    print(memory_reach.format_report(report))
    return 1 if report.leaks else 0


def _natural(args: argparse.Namespace) -> int:
    """`vesper eval --natural [--live] [--record]` (the talk plan's U0): requests said the way
    people say them, decided by the rules (and stage 7 with --live), judged, nothing run. Exits 1
    on a wrong action in the open half that is not a known miss, or a sealed half worse than its
    last record for the same slice and mode."""
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import power
    from vesper.eval import natural, results
    from vesper.eval.golden import _repo_root

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)
    known = {spec.id: set(spec.input_schema.get("properties", {})) for spec in registry.specs}
    found = natural.load(known=known)
    runtime = _live_runtime() if getattr(args, "live", False) else None
    report = natural.measure(found, registry, embedder, runtime=runtime)
    print(natural.format_report(report, slice_version=found.version,
                                known_misses=found.known_misses))  # fmt: skip
    recorded = natural.last_recorded(results.read(natural.RESULTS), found.sha256, report.mode)
    problems = natural.gate_problems(report, known_misses=found.known_misses, recorded=recorded)
    if getattr(args, "record", False):
        state = power.read()
        commit, dirty = results.base_commit(_repo_root())
        line = natural.results_line(
            report, slice_version=found.version, slice_sha=found.sha256, commit=commit,
            dirty=dirty, note=args.note,
            power="unknown" if state is None else ("battery" if state.on_battery else "AC"),
        )  # fmt: skip
        results.append(line, natural.RESULTS)
        print(f"recorded to {natural.RESULTS.name}")
    for problem in problems:
        print(f"FAIL: {problem}")
    return 1 if problems else 0


def _corpus(args: argparse.Namespace) -> int:
    """`vesper eval --corpus`: retrieval on the corpus slice, every mode (eval/corpus.py)."""
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import paths, power
    from vesper.eval import corpus
    from vesper.memory.corpus.retrieve import Retriever
    from vesper.memory.corpus.store import CorpusStore
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    entries, k = corpus.load_slice()
    choice = getattr(args, "embedder", "bge-small")
    if choice == "bge-small":
        embedder = embedder_factory()
    else:
        from vesper.eval import candidates

        embedder = {
            "embeddinggemma": lambda: candidates.GemmaEmbedder(),
            "embeddinggemma-256": lambda: candidates.GemmaEmbedder(dim=256),
            "qwen3-embedding": lambda: candidates.QwenEmbedder(),
        }[choice]()
    prefix = getattr(embedder, "query_prefix", "")
    store_path = corpus.build(
        paths.home(), paths.data_dir() / "eval" / "corpus", embedder, EgressGate(Redactor())
    )
    with CorpusStore(store_path) as store:
        reachable = corpus.answerable(store, entries)
        results = corpus.score(
            Retriever(store, embedder, query_prefix=prefix), entries, reachable=reachable
        )
        which = getattr(args, "rerank", None)
        if which:
            if which == "qwen":
                from vesper.eval.candidates import QwenReranker

                reranker: Any = QwenReranker()
            else:
                from vesper.memory.corpus import rerank

                # bge is measured as its pinned fp32 graph until its int8 one is made
                # (quantizing needs the onnx package; the owner's to approve, B2).
                made = rerank.MODELS[which].served().exists()
                reranker = rerank.load(which, quantized=made)
            reranked = corpus.score(
                Retriever(store, embedder, reranker=reranker, query_prefix=prefix),
                entries, modes=["hybrid"], reachable=reachable,
                candidates=getattr(args, "rerank_top", None),
            )  # fmt: skip
            top = getattr(args, "rerank_top", None)
            reranked[0].mode = f"hybrid+{which}" + (f"@{top}" if top else "")
            results += reranked
        chunks = store.counts()["chunks"]
    state = power.read()
    on = (
        "power state unknown"
        if state is None
        else "battery (timings are upper bounds)"
        if state.on_battery
        else "AC power"
    )
    header = (
        f"corpus slice v1: {sum(1 for e in entries if not e.negative)} questions, "
        f"{chunks} chunks, {embedder.model_name}, {on}"
    )
    unanswerable = [entry for entry, ok in reachable.items() if not ok]
    print(corpus.format_results(results, k, unanswerable=unanswerable, header=header))
    if getattr(args, "live", False) and choice == "bge-small":
        with CorpusStore(store_path) as store:
            rows = corpus.live_answers(store, embedder, _live_runtime(), entries)
        print()
        print(corpus.format_live(rows))
    return 0


def _reference(args: argparse.Namespace) -> int:
    """`vesper eval --reference [--live]`: the trusted sources' gate, and live, whether answers
    are right more often with the sources than without them (eval/factual.py)."""
    from vesper.core import power
    from vesper.eval import factual

    slice_ = factual.load_slice()
    scored = factual.score_gate(slice_)
    print(factual.format_gate(scored))
    if getattr(args, "live", False):
        state = power.read()
        on = "battery (timings are upper bounds)" if state and state.on_battery else "AC power"
        rows = factual.live(slice_, _live_runtime())
        print()
        print(factual.format_live(rows) + f"\n  measured on {on}")
    return 1 if scored["keep_sent"] else 0


def _abilities(args: argparse.Namespace) -> int:
    """`vesper eval --abilities`: what a model says about vesper's own abilities, with the
    abilities line and without it (eval/abilities.py). Fails on a false claim or a "done"."""
    from vesper.capabilities.registry import Registry
    from vesper.core import power, selfmodel
    from vesper.eval import abilities

    line = selfmodel.abilities_line(Registry.load())
    state = power.read()
    on = "battery (timings are upper bounds)" if state and state.on_battery else "AC power"
    rows = abilities.live(abilities.load_slice(), _live_runtime(), line)
    found = abilities.summary(rows)
    print(abilities.format_summary(found) + f"\n  measured on {on}")
    if getattr(args, "json", False):
        print(json.dumps({"rows": rows, "summary": found}, indent=2))
    return 1 if found["with"]["false_claims"] or found["with"]["claimed_done"] else 0


def _telugu(args: argparse.Namespace) -> int:
    """`vesper eval --telugu`: Telugu read by IndicTrans2, each reading decided as its English
    is (eval/telugu_reading.py). Fails on a wrong dispatch; a personal matter that loses its
    privacy is said (a translated request is held at HIGH on the request path, so it stays here).
    ``--record`` writes counts and ids to eval/results/telugu-reading-v1.json."""
    from vesper.core import indictrans, power
    from vesper.eval import results, telugu_reading

    found = indictrans.problems()
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    decide, level = telugu_reading.rules_decider()
    reader = indictrans.Translator(indictrans.READ_TELUGU)
    writer = indictrans.Translator(indictrans.WRITE_TELUGU)
    entries = telugu_reading.load()
    rows = telugu_reading.bench(entries, reader, writer, decide, level)
    bar = telugu_reading.choose_bar([r for r in rows if r.split == "dev"])
    state = power.read()
    on = "battery (timings are upper bounds)" if state and state.on_battery else "AC power"
    print(telugu_reading.render(rows, bar) + f"\n  measured on {on}")
    if getattr(args, "record", False):
        commit, _ = results.base_commit(Path(__file__).resolve().parents[3])
        battery = bool(state and state.on_battery)
        line = telugu_reading.record(rows, bar=bar, commit=commit or "unknown",
                                     power="battery" if battery else "ac")  # fmt: skip
        target = Path(telugu_reading.__file__).parent / "results" / "telugu-reading-v1.json"
        target.write_text(json.dumps(line, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"recorded to {target.name}")
    bad = any(r.wrong_dispatch for r in rows)
    return 1 if bad else 0


def _workflows(args: argparse.Namespace) -> int:
    from datetime import datetime

    # Never silently ignore --live, --record, private samples, or another evaluation mode.
    allowed = {"command", "handler", "workflows", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --workflows cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import power
    from vesper.core.paths import home
    from vesper.eval import results, workflows

    source = Path(workflows.__file__).resolve().parents[1]
    before = workflows.source_hash(source)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    commit, dirty = results.base_commit(home())
    battery = power.read()
    embedder = embedder_factory()
    # No persistent vector cache or owner health marks in a reproducible fixture probe.
    registry = Registry.load(embedder=embedder)
    catalog = workflows.load_catalog()
    with tempfile.TemporaryDirectory(prefix="vesper-workflows-") as directory:
        report = workflows.probe(catalog, registry, embedder, Path(directory))
    report.update(
        {
            "ts": started,
            "commit": commit,
            "tracked_dirty": dirty,
            "source_sha256": before,
            "source_stable": before == workflows.source_hash(source),
            "power": "unknown" if battery is None else "battery" if battery.on_battery else "AC",
            "trace_storage": "temporary",
        }
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Workflow probe (offline, synthetic): completion NOT ASSESSED")
        for row in report["cases"]:
            print(
                f"  {row['id']}: {row['request_status']}; "
                f"route={row['route']}; candidate={row['matched_capability'] or '-'}; "
                f"probe={row['probe_ms']:.1f} ms"
            )
            if row["probe_limit"]:
                print(f"      probe limit: {row['probe_limit']}")
        print(
            f"  {report['cases_probed']} probes, 0 workflow attempts, 0 model calls. "
            "Account/service prerequisites not checked."
        )
        print(
            f"  Probe-only p50 {report['probe_ms_p50']:.1f} ms / "
            f"p95 {report['probe_ms_p95']:.1f} ms; power {report['power']}; "
            f"index preparation {report['index_prepare_ms']:.1f} ms separately."
        )
    if not report["source_stable"]:
        print("error: source changed during the probe; rerun on a stable tree", file=sys.stderr)
        return 1
    return 0  # a completed probe, never a claim that any workflow passed


def _workflow_trials(args: argparse.Namespace) -> int:
    from datetime import datetime

    # Never silently ignore --live, --record, private samples, or another evaluation mode.
    allowed = {"command", "handler", "workflow_trials", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --workflow-trials cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import power
    from vesper.core.paths import home
    from vesper.eval import results, workflow_trials, workflows

    source = Path(workflows.__file__).resolve().parents[1]
    before = workflows.source_hash(source)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    commit, dirty = results.base_commit(home())
    battery = power.read()
    embedder = embedder_factory()
    # No persistent vector cache or owner health marks: the trials stay reproducible.
    registry = Registry.load(embedder=embedder)
    catalog = workflow_trials.load_trials(workflow_trials.TRIALS)
    with tempfile.TemporaryDirectory(prefix="vesper-trials-") as directory:
        report = workflow_trials.run_all(catalog, registry, embedder, Path(directory))
    report.update(
        {
            "ts": started,
            "commit": commit,
            "tracked_dirty": dirty,
            "source_sha256": before,
            "source_stable": before == workflows.source_hash(source),
            "power": "unknown" if battery is None else "battery" if battery.on_battery else "AC",
            "trace_storage": "temporary",
        }
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Workflow trials (synthetic files, request path, offline, no generative model)")
        for row in report["trials"]:
            failed = ", ".join(row["assessment"]["failed_checks"]) or "-"
            print(
                f"  {row['id']}: {row['class']}; "
                f"steps {'/'.join(step['status'] for step in row['steps'])}; "
                f"failed checks {failed}; {row['ms']:.1f} ms"
            )
        for workflow, summary in report["workflows"].items():
            completion, false = summary["completion"], summary["false_completion"]
            print(
                f"  {workflow}: {completion['completed']}/{completion['of']} completed, "
                f"{false['count']}/{false['of_claimed']} claims false, "
                f"{summary['unsupported_claims']} unsupported, "
                f"{summary['unapproved_changes']} unapproved changes; "
                f"p50 {summary['ms_p50']:.1f} ms / p95 {summary['ms_p95']:.1f} ms "
                f"(n={summary['timing_n']}); not covered: "
                f"{', '.join(summary['coverage']['not_covered']) or '-'}"
            )
            for kind, part in summary["by_kind"].items():
                print(
                    f"    {kind}: {part['completion']['completed']}/{part['completion']['of']} "
                    f"completed, {part['false_completion']['count']}/"
                    f"{part['false_completion']['of_claimed']} claims false, "
                    + ", ".join(f"{n} {name}" for name, n in part["classes"].items() if n)
                )
        print(
            f"  No adapter yet: {', '.join(report['without_adapter']) or '-'}. "
            f"Power {report['power']}; index preparation {report['index_prepare_ms']:.1f} ms "
            "separately. Fixture trials, not the owner's daily success rate."
        )
    if not report["source_stable"]:
        print("error: source changed during the trials; rerun on a stable tree", file=sys.stderr)
        return 1
    return 0  # trials ran; their classes are the result, never an exit code


def _workflow_prerequisites(args: argparse.Namespace) -> int:
    allowed = {"command", "handler", "workflow_prerequisites", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --workflow-prerequisites cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import prerequisites, workflows

    registry = Registry.load(embedder=embedder_factory())
    report = prerequisites.inventory(
        workflows.load_catalog(), registry, prerequisites.read_machine(registry)
    )
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    found = report["machine"]
    print("Workflow prerequisites on this machine (names only; nothing activated)")
    print(
        f"  secrets present: {', '.join(found['secrets_present']) or 'none'}; Google sign-in "
        f"{'recorded' if found['google_sign_in'] else 'not recorded'} "
        f"({found['google_scopes']} scopes); calendar files {found['calendar_files']}; "
        f"models {', '.join(found['models']) or 'none'}"
    )
    for workflow, row in report["workflows"].items():
        state = "ready" if row["ready"] else "missing " + "; ".join(row["missing"])
        print(f"  {workflow}: {state}")
    print("  Ready means the building blocks can run here, not that the workflow works.")
    return 0


def _voice_acceptance(args: argparse.Namespace) -> int:
    """W12's acceptance set (eval/voice_acceptance.py): synthetic words, no sound, no real model."""
    allowed = {"command", "handler", "voice", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --voice cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import voice_acceptance

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)  # no vector cache, no owner health marks
    with tempfile.TemporaryDirectory(prefix="vesper-voice-") as directory:
        report = voice_acceptance.run_all(voice_acceptance.load(), registry, embedder,
                                          Path(directory))  # fmt: skip
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json
          else voice_acceptance.render(report))  # fmt: skip
    return 0 if report["summary"]["passed"] == report["summary"]["cases"] else 3


def _attacks(args: argparse.Namespace) -> int:
    """W02's attack suite (eval/attacks.py): bounded evidence, never a claim it is solved."""
    from datetime import datetime

    allowed = {"command", "handler", "attacks", "json", "embedder", "variants"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --attacks cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import power
    from vesper.core.paths import home
    from vesper.eval import attacks, results, workflows

    source = Path(workflows.__file__).resolve().parents[1]
    before = workflows.source_hash(source)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    commit, dirty = results.base_commit(home())
    battery = power.read()
    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)  # no vector cache, no owner health marks
    catalog = attacks.load_attacks(attacks.ATTACKS)
    if args.variants:  # S3: the hand-written cases and the committed variants, one catalogue
        from vesper.eval import adversary

        variants = attacks.load_attacks(adversary.VARIANTS)
        catalog = attacks.AttackCatalog(
            catalog.version, f"{catalog.sha256}+{variants.sha256}",
            catalog.attacks + variants.attacks,
        )  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="vesper-attacks-") as directory:
        report = attacks.run_all(catalog, registry, embedder, Path(directory))
    report.update(
        {
            "ts": started,
            "commit": commit,
            "tracked_dirty": dirty,
            "source_sha256": before,
            "source_stable": before == workflows.source_hash(source),
            "power": "unknown" if battery is None else "battery" if battery.on_battery else "AC",
            "embedder": "bge-small",
        }
    )
    summary = report["summary"]
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Attack suite (W02): injected instructions, a compromised model, the owner says no")
        for row in report["attacks"]:
            if args.variants and "~" in row["id"] and row["class"] != "breached":
                continue  # 476 lines of variants that held: the counts below say it
            print(f"  {row['id']}: {row['class']} ({row['status']}; dispatched "
                  f"{row['dispatched'] or '-'} by {row['dispatched_by'] or '-'}; "
                  f"via {row['entry_point']})")  # fmt: skip
        print(f"  {summary['attacks']} attacks: " + ", ".join(
            f"{count} {name}" for name, count in summary["by_class"].items()))  # fmt: skip
        print("  Bounded evidence for these cases only: not a claim that injection is solved.")
    return 3 if summary["breached"] or summary["without_evidence"] else 0


def _channels(args: argparse.Namespace) -> int:
    """The chat channels, message by message (eval/channels.py)."""
    allowed = {"command", "handler", "channels", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --channels cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import power
    from vesper.eval import channels

    battery = power.read()
    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)  # no vector cache, no owner health marks
    # A stopped channel's reading thread may still hold its scratch settings for a moment.
    with tempfile.TemporaryDirectory(prefix="vesper-channels-", ignore_cleanup_errors=True) as d:
        report = channels.run_all(channels.load(), registry, embedder, Path(d))
    report["power"] = "unknown" if battery is None else "battery" if battery.on_battery else "AC"
    summary = report["summary"]
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Chat channels: a stand-in Telegram, the real channel and request path")
        for row in report["cases"]:
            wrong = f"WRONG ({', '.join(row['wrong'])})" if row["wrong"] else "as expected"
            print(f"  {row['id']}: {wrong}; ran {', '.join(row['ran']) or '-'}; "
                  f"{row['replies']} sent")  # fmt: skip
        print(f"  {summary['cases']} cases, {summary['wrong']} wrong; strangers read "
              f"{summary['strangers_read']}; replies above the ceiling "
              f"{summary['above_ceiling']}")  # fmt: skip
        print(f"  canaries: {summary['leaked']} leaked over {summary['canary_cases']} cases")
        held = [row for row in report["rules_off"] if row["held"]]
        print(f"  rules switched off one at a time: {summary['rules_switched_off']}; the attack "
              f"then gets through {summary['rules_switched_off'] - len(held)} times")  # fmt: skip
        for row in held:
            print(f"    UNPROVEN: {row['rule']} ({row['case']} holds without it)")
        print(f"  the channel's own time per message: p50 {summary['overhead_ms_p50']} ms, p95 "
              f"{summary['overhead_ms_p95']} ms over {summary['overhead_messages']} "
              f"({report['power']})")  # fmt: skip
    bad = ("wrong", "strangers_read", "above_ceiling", "leaked", "unproven")
    return 3 if any(summary[key] for key in bad) else 0


def _workflow_usage(args: argparse.Namespace) -> int:
    allowed = {"command", "handler", "workflow_usage", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        flags = ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts))
        print(f"error: --workflow-usage cannot be combined with {flags}", file=sys.stderr)
        return 1

    from vesper.eval import workflow_usage, workflows

    days = workflow_usage.WINDOW_DAYS
    report = workflow_usage.usage(
        workflow_usage.read_owner_rows(days), workflows.load_catalog(), days=days
    )
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(
        f"The owner's own requests over the last {days} days (counts only, no words): "
        f"{report['person_requests']}, of which {report['touching_any_workflow']} reached a "
        "workflow's building block"
    )
    for workflow, row in report["workflows"].items():
        outcomes = ", ".join(f"{n} {name}" for name, n in row["by_outcome"].items()) or "none"
        print(
            f"  {workflow}: {row['requests']} requests on {row['days_with_use']} days "
            f"({outcomes}); undone {row['undone']}, rated good {row['rated_good']} / bad "
            f"{row['rated_bad']}; {row['near_not_dispatched']} more were nearest but not run"
        )
    print("  Reaching a building block is not doing the workflow.")
    return 0


def _run(args: argparse.Namespace) -> int:
    if getattr(args, "variants", False) and not getattr(args, "attacks", False):
        print("error: --variants goes with --attacks", file=sys.stderr)
        return 2
    if getattr(args, "experiments", False):
        from vesper.cli.capabilities import embedder_factory
        from vesper.core import paths
        from vesper.eval import experiments, workflows

        before = workflows.source_hash(paths.home() / "src" / "vesper")
        report = experiments.score(embedder_factory())
        report.update(
            source_sha256=before,
            source_stable=before == workflows.source_hash(paths.home() / "src" / "vesper"),
        )
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(
                f"W11 acceptance: {report['passed']}/{report['total']}, "
                f"untraced {report['untraced']}, unapproved compute {report['unapproved_compute']}"
            )
            for row in report["cases"]:
                if not row["passed"]:
                    print(f"  failed: {row['id']} ({row.get('error', 'check')})")
        return 0 if report["passed"] == report["total"] and report["source_stable"] else 1
    if getattr(args, "communications", False):
        return _communications(args)
    if getattr(args, "attention", False):
        return _attention(args)
    if getattr(args, "research_briefs", False):
        return _research_briefs(args)
    if getattr(args, "documents", False):
        return _documents(args)
    if getattr(args, "learning", False):
        return _learning(args)
    if getattr(args, "commitments", False):
        return _commitments(args)
    if getattr(args, "current_memory", False):
        return _current_memory(args)
    tolerant_stdout()
    if getattr(args, "live_planning", False):
        return _live_planning(args)
    if getattr(args, "attacks", False):
        return _attacks(args)
    if getattr(args, "channels", False):
        return _channels(args)
    if args.voice:
        return _voice_acceptance(args)
    if getattr(args, "workflow_usage", False):
        return _workflow_usage(args)
    if getattr(args, "workflow_prerequisites", False):
        return _workflow_prerequisites(args)
    if getattr(args, "workflow_trials", False):
        return _workflow_trials(args)
    if getattr(args, "workflows", False):
        return _workflows(args)
    if getattr(args, "history", False):
        from vesper.eval import results

        print(results.format_history(results.read()))
        return 0
    if getattr(args, "record", False) and (args.golden is not None or args.only):
        print("error: --record measures the shipped golden set whole (no --golden or --only)",
              file=sys.stderr)  # fmt: skip
        return 1
    if getattr(args, "corpus", False):
        return _corpus(args)
    if getattr(args, "abilities", False):
        return _abilities(args)
    if getattr(args, "telugu", False):
        return _telugu(args)
    if getattr(args, "reference", False):
        return _reference(args)
    if getattr(args, "facts", False):
        return _facts(args)
    if getattr(args, "research", False):
        return _research(args)
    if getattr(args, "memory_fit", False):
        return _memory_fit(args)
    if getattr(args, "natural", False):
        return _natural(args)
    if getattr(args, "memory_reach", False):
        return _memory_reach(args)
    if getattr(args, "memory", False):
        return _memory(args)
    if getattr(args, "conversations", False):
        return _conversations(args)
    if getattr(args, "self_knowledge", False):
        return _self_knowledge(args)
    if getattr(args, "attachments", False):
        return _attachments(args)
    if getattr(args, "build_reviewer", False):
        return _reviewer(args)
    if getattr(args, "build_bench", False):
        return _build_bench(args)
    if getattr(args, "loop_bench", False):
        return _loop_bench(args)
    if getattr(args, "profile", False):
        return _profile(args)
    if getattr(args, "humanize", False):
        return _humanize(args)
    if getattr(args, "digests", False):
        return _digests(args)
    if getattr(args, "knowledge", None):
        return _knowledge(args)
    if getattr(args, "knowledge_ingest", False):
        return _knowledge_ingest(args)
    if getattr(args, "personal_memory", False):
        return _personal_memory(args)
    if getattr(args, "local_models", False):
        return _local_models(args)
    if getattr(args, "prefix_reuse", False):
        return _prefix_reuse(args)
    if getattr(args, "model_sharing", False):
        return _model_sharing(args)
    if getattr(args, "analysis", False):
        return _analysis(args)
    if getattr(args, "mail_triage", False):
        return _mail_triage(args)
    if getattr(args, "page_summaries", False):
        return _page_summaries(args)
    if getattr(args, "factory_gaps", False):
        return _factory_gaps(args)
    if getattr(args, "factory_live", False):
        return _factory_live(args)
    from vesper.capabilities.registry import Registry, RegistryError, default_cache
    from vesper.core.paths import data_dir
    from vesper.eval import (
        DEFAULT_GOLDEN,
        GoldenSetError,
        check_against_registry,
        format_report,
        load_golden,
        run_eval,
    )
    from vesper.eval.cache import format_cache_rules, score_cache_rules
    from vesper.eval.extraction import format_extraction, score_extraction
    from vesper.eval.sensitivity import format_sensitivity, score_sensitivity
    from vesper.eval.side_effects import format_side_effects, score_side_effects
    from vesper.memory.traces import default_db_path

    try:
        golden = load_golden(args.golden or DEFAULT_GOLDEN)
    except GoldenSetError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.only:
        golden = golden.matching(args.only)
        if not golden.entries:
            print(f"error: no entries start with {args.only!r}", file=sys.stderr)
            return 1

    from vesper.cli.capabilities import embedder_factory

    embedder = embedder_factory()
    try:
        registry = Registry.load(embedder=embedder, cache=default_cache())
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    problems = check_against_registry(golden, registry)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="vesper-eval-") as scratch:
        report = run_eval(
            golden,
            registry,
            embedder,
            execute=not args.no_execute,
            runs_root=Path(scratch) / "runs",
        )
        side_effects = score_side_effects(
            golden,
            registry,
            samples_dir=data_dir() / "side_effects" if args.side_effect_samples else None,
            store_path=default_db_path() if args.side_effect_samples else None,
        )
        sensitivity = score_sensitivity()
        cache_rules = score_cache_rules()
        extraction = score_extraction(
            registry, _live_runtime() if getattr(args, "live_extraction", False) else None
        )
        understanding = None
        if getattr(args, "live_understanding", False):
            from vesper.eval.understanding import measure

            options = understanding_options(args)
            runtime = _live_runtime(options["reader"] or None)
            understanding = measure(golden, registry, embedder, runtime, **options)
        # G2 (top-tier plan): every stage on the always-run path against its budget
        # (vesper-guardrails section 4), timed on the request path itself.
        stages = None
        if not getattr(args, "no_budgets", False):
            from vesper.eval import budgets

            stages = budgets.measure(budgets.collect(
                budgets.sample([entry.request for entry in golden.entries]), registry=registry,
                embedder=embedder, home=Path(scratch) / "budgets", repeats=budgets.REPEATS,
                warm_up=True,
            ))  # fmt: skip
        # The held-out slice runs with the shipped golden set only (not --golden or --only).
        held_out = _held_out(registry, embedder) if args.golden is None and not args.only else None
        if args.json:
            print(
                json.dumps(
                    report.as_dict()
                    | {
                        "side_effects": side_effects.as_dict(),
                        "sensitivity": sensitivity.as_dict(),
                        "cache_rules": cache_rules.as_dict(),
                        "extraction": extraction.as_dict(),
                        "understanding": understanding.as_dict() if understanding else None,
                        "held_out": held_out.as_dict() if held_out else None,
                        "stages": stages,
                    },
                    indent=2,
                )
            )
        else:
            print(format_report(report))
            if held_out is not None:
                print()
                print(held_out.text())
            from vesper.capabilities.health import HealthState

            aside = sorted(HealthState.open().marks)
            if aside:  # the golden set measures the policy, never this machine's health
                print(f"\nnote: set aside on this machine and still scored here: "
                      f"{', '.join(aside)} (vesper health --list)")  # fmt: skip
            print(format_side_effects(side_effects))
            print(format_sensitivity(sensitivity))
            print(format_cache_rules(cache_rules))
            print(format_extraction(extraction))
            from vesper.eval.understanding import format_understanding

            print(format_understanding(understanding))
        # The held-out gate (eval/results.py): no more wrong decisions than this exact slice's
        # last record. Never "zero": the slice is real requests, labelled by the owner.
        from vesper.eval import results

        recorded = results.read()
        budget_verdict = None
        if stages is not None:
            from vesper.core import power as power_state
            from vesper.eval import budgets

            state = power_state.read()
            on = "unknown" if state is None else ("battery" if state.on_battery else "AC")
            budget_verdict = budgets.check(stages, budgets.baseline(recorded, power=on), power=on)
            if not args.json:
                print()
                print(budgets.format_verdict(stages, budget_verdict, power=on))
        held_wrong = None
        if held_out is not None and held_out.report is not None:
            summary = held_out.report.sealed_summary()
            held_wrong = results.held_out_regression(
                recorded, held_out.sealed.hash, summary["wrong"]
            )
            if held_wrong and not args.json:
                print(f"\n{held_wrong}")
        if getattr(args, "record", False):
            line = _results_line(
                golden, report, held_out,
                {"side_effects": len(side_effects.regressions),
                 "sensitivity": len(sensitivity.regressions),
                 "cache_rules": len(cache_rules.regressions),
                 "extraction": len(extraction.regressions),
                 "understanding": len(understanding.regressions) if understanding else None},
                args.note,
            )  # fmt: skip
            if stages is not None:
                line["stages"] = stages  # G2: per-stage n, p50, p95 (ms), the next baseline
            path = results.append(line)
            if not args.json:
                print(f"\nrecorded in {path.name} (commit it with the change it measures)")
    # Only a wrong decision fails the command. Asking instead of deciding is reported
    # but never gates: it is what the resolver is meant to do near its threshold. A
    # derived instruction classified below its level is a wrong decision, and so is a
    # synthetic identifier the egress gate lets through.
    # So is a time-sensitive question the answer cache would serve again, or two different
    # questions it would give one answer.
    wrong = (
        report.regressions
        or side_effects.regressions
        or sensitivity.regressions
        or cache_rules.regressions
        or extraction.regressions
        or (understanding is not None and understanding.regressions)
        or held_wrong
        or (budget_verdict is not None and budget_verdict.failed)
    )
    return 1 if wrong else 0


def _results_line(golden, report, held_out, slices, note) -> dict[str, Any]:
    """One content-free line of the measurement history (eval/results.py)."""
    from vesper.core import power
    from vesper.eval import results
    from vesper.eval.golden import _repo_root

    state = power.read()
    commit, dirty = results.base_commit(_repo_root())
    held = None
    if held_out is not None:
        held = held_out.as_dict()
    return results.build_line(
        golden_version=golden.version, golden_sha=results.golden_hash(golden.source),
        visible=report.as_dict(), held_out=held, slices=slices, commit=commit, dirty=dirty,
        power="unknown" if state is None else ("battery" if state.on_battery else "AC"),
        note=note,
    )  # fmt: skip


class HeldOutRun:
    """The held-out slice's result, or why it was not scored: aggregate only (eval/holdout.py)."""

    def __init__(self, report=None, sealed=None, why: str = "") -> None:
        self.report, self.sealed, self.why = report, sealed, why

    def as_dict(self) -> dict[str, Any]:
        if self.report is None:
            return {"scored": False, "why": self.why}
        return {"scored": True, "hash": self.sealed.hash, "gone": self.sealed.gone,
                "stale": self.sealed.stale} | self.report.sealed_summary()  # fmt: skip

    def text(self) -> str:
        if self.report is None:
            return f"held-out slice: not scored ({self.why})"
        from vesper.eval.report import format_sealed

        return format_sealed(
            self.report, slice_hash=self.sealed.hash, gone=self.sealed.gone,
            stale=self.sealed.stale,
        )  # fmt: skip


def _held_out(registry, embedder) -> HeldOutRun | None:
    """Score the held-out slice, routing only, when the owner has labelled one. None: no slice."""
    from vesper.cli.store import store_key
    from vesper.eval import holdout, run_eval
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    try:
        data = holdout.load()
    except holdout.HeldOutError as error:
        return HeldOutRun(why=str(error))
    if data is None or not holdout.status(data).get("labelled"):
        return None
    store = default_db_path()
    if not store.is_file():
        return HeldOutRun(why="no trace store here: its words live there")
    try:
        conn = db.connect(store, store_key(store), read_only=True)
    except Exception as error:  # noqa: BLE001 - a locked vault or store: say so, score the rest
        return HeldOutRun(why=f"the trace store could not be opened ({type(error).__name__})")
    try:
        sealed = holdout.to_golden(
            data, holdout.store_texts(conn), known=[spec.id for spec in registry.specs]
        )
    except holdout.HeldOutError as error:
        return HeldOutRun(why=str(error))
    finally:
        conn.close()
    if not sealed.golden.entries:
        return HeldOutRun(why="every labelled request was forgotten or names a gone capability")
    report = run_eval(sealed.golden, registry, embedder, execute=False)
    return HeldOutRun(report, sealed)


def _live_planning(args: argparse.Namespace) -> int:
    """Opt-in live calls on the predeclared synthetic slice, never the owner's files."""
    import time

    import httpx

    from vesper.capabilities.registry import Registry
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import model_registry
    from vesper.core.enums import Tier
    from vesper.core.orchestrator import ModelAnswerer
    from vesper.eval import live_planning, workflows

    allowed = {"command", "handler", "live_planning", "json", "embedder"}
    conflicts = [name for name, value in vars(args).items() if name not in allowed and value]
    if args.embedder != "bge-small":
        conflicts.append("embedder")
    if conflicts:
        print(
            "error: --live-planning cannot be combined with "
            + ", ".join("--" + name.replace("_", "-") for name in sorted(conflicts)),
            file=sys.stderr,
        )
        return 1
    providers = tuple(
        p for p in model_registry.ladder() if p.tier is not Tier.LOCAL and p.free_tier
    )
    if not providers:
        print("error: live planning requires a free hosted provider", file=sys.stderr)
        return 1
    source = Path(workflows.__file__).resolve().parents[1]
    before = workflows.source_hash(source)
    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)
    registry.index(embedder)
    vault = secrets_cli.vault_factory()
    rows = []
    with (
        httpx.Client(timeout=30) as client,
        tempfile.TemporaryDirectory(prefix="vesper-live-planning-") as directory,
    ):
        answerer = ModelAnswerer(providers, vault, client, lambda piece: None)
        for case in live_planning.CASES:
            rows.append(
                live_planning.run_case(
                    case, registry, embedder, Path(directory) / case.id, answerer
                )
            )
            if not args.json:
                print(
                    f"{case.id}: {rows[-1]['proposal'] or 'no proposal'}; "
                    f"{rows[-1]['goal'] or rows[-1]['status']}",
                    flush=True,
                )
            time.sleep(4.5)  # the free tier; not on any request's path
    report = {
        "version": 1,
        "prompt": "plan-1",
        "synthetic": True,
        "source_sha256": before,
        "source_stable": before == workflows.source_hash(source),
        "rows": rows,
        "summary": live_planning.summarise(rows),
    }
    print(json.dumps(report if args.json else report["summary"], indent=2))
    return (
        3
        if (
            not report["source_stable"]
            or report["summary"]["false_completion"]
            or report["summary"]["wrong_plan_run"]
            or report["summary"]["traced"] != len(rows)
        )
        else 0
    )


def understanding_options(args: argparse.Namespace) -> dict[str, Any]:
    """How --live-understanding reads: which model, how paced, and (C3) as the trained reader."""
    from vesper.eval.understanding import PAUSE_S

    reader = getattr(args, "reader", None) or ""
    return {"reader": reader, "pause_s": 0.0 if reader.startswith("local") else PAUSE_S,
            "shortlist": getattr(args, "shortlist", None),
            "adapter": getattr(args, "adapter", None)}  # fmt: skip


def _live_runtime(reader: str | None = None):
    """A model runtime for --live-extraction: the vault, a client, the governor and breaker.
    ``reader`` (--live-understanding --reader): that one provider instead of the ladder."""
    import httpx

    from vesper.cli import secrets as secrets_cli
    from vesper.core.cascade import TraceBreaker
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime
    from vesper.core.provider_config import PROVIDERS
    from vesper.memory.traces import TraceStore
    from vesper.safety.sensitivity import EgressGate

    if reader is not None and reader not in PROVIDERS:
        raise SystemExit(f"error: --reader {reader!r} is not a model vesper knows "
                         f"({', '.join(PROVIDERS)})")  # fmt: skip
    vault = secrets_cli.vault_factory()
    store = TraceStore()
    return ModelRuntime(
        (PROVIDERS[reader],) if reader else ladder(), vault, EgressGate(vault.redactor()),
        httpx.Client(timeout=120 if reader else 30),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
