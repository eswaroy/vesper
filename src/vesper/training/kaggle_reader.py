"""vesper's local reader, trained on Kaggle (top-tier C3). Written by vesper (training/reader.py)
and run privately on the owner's account through ``kaggle.run``; nothing here runs on the owner's
machine, and importing it does nothing.

What it does, in order:
1. downloads Qwen/Qwen3.5-2B at the pinned revision (the base the local GGUF was made from);
2. trains a 16-bit LoRA on the payload's train split, the loss on the reading only (prompt masked),
   with the prompt built exactly as vesper's interpreter builds it (``messages``);
3. reads the dev split greedily and scores it (right decisions, wrong picks, unusable answers);
4. converts the adapter to GGUF with the llama.cpp tag vesper's llama-server is, so it applies
   on top of the Q4_K_M base already on the owner's machine (``--lora``);
5. writes ``manifest.json``: the adapter's SHA-256 and size, the payload's hash, the versions,
   the settings and the dev scores. vesper lists that for the owner before anything downloads.

The payload holds the golden set's requests and requests written by rule, never the owner's own.
"""

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

PAYLOAD_TEXT = "__VESPER_READER_PAYLOAD__"

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp")
LORA_R = 16
LORA_ALPHA = 16
EPOCHS = 2
LEARNING_RATE = 2e-4
BATCH = 4
ACCUMULATE = 4
MAX_TOKENS = 1536  # longer examples are left out and counted
NEW_TOKENS = 160
SEED = 3407
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
END = "<|im_end|>"
DISPATCHING = ("capability", "screen")


def messages(payload: dict, row: dict) -> list[dict]:
    """The reading's prompt, exactly as ``core/interpreter.messages_for`` builds it."""
    listing = "\n".join(payload["listing"][i] for i in row["o"])
    return [
        {"role": "system", "content": payload["instructions"]},
        {"role": "user", "content": f"Capabilities:\n{listing}\n\n{payload['front']}\n\n"
                                    f"Request:\n{row['r']}"},
    ]  # fmt: skip


def target_text(row: dict) -> str:
    return json.dumps(row["t"])


def read(answer: str) -> dict | None:
    body = answer.strip()
    if body.startswith("```"):
        body = body.strip("`").removeprefix("json").strip()
    try:
        found = json.loads(body)
    except ValueError:
        return None
    return found if isinstance(found, dict) and "kind" in found else None


def decision(reading: dict | None) -> tuple[str, str]:
    """What a reading decides: run a capability (which), the screen, a model, or the wish list."""
    if reading is None:
        return ("none", "")
    kind = str(reading.get("kind"))
    if kind == "capability":
        return ("capability", str(reading.get("capability") or ""))
    if kind in ("answer", "chat"):
        return ("model", "")
    return (kind, "")


def score(rows: list[dict], readings: list[dict | None]) -> dict:
    right = wrong = unusable = 0
    for row, reading in zip(rows, readings, strict=True):
        want, got = decision(row["t"]), decision(reading)
        if got[0] == "none":
            unusable += 1
        elif got == want:
            right += 1
        elif got[0] in DISPATCHING:
            wrong += 1  # it would have run something it should not
    return {"rows": len(rows), "right": right, "wrong_picks": wrong, "unusable": unusable}


def _run(*args: str) -> None:
    sys.stdout.write("$ " + " ".join(args[:4]) + "\n")
    sys.stdout.flush()
    subprocess.run(args, check=True)  # noqa: S603 - fixed arguments, Kaggle's own machine


def _installed(name: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(name)
    except PackageNotFoundError:
        return "0"


def _major(found: str) -> int:
    head = found.split(".", 1)[0]
    return int(head) if head.isdigit() else 0


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _config(**settings: object) -> object:
    """SFTConfig with the sequence length under whichever name this TRL calls it."""
    import dataclasses

    from trl import SFTConfig

    names = {f.name for f in dataclasses.fields(SFTConfig)}
    length = "max_length" if "max_length" in names else "max_seq_length"
    return SFTConfig(**{length: MAX_TOKENS}, **settings)


def main() -> None:  # pragma: no cover - runs on Kaggle only
    started = time.time()
    payload = json.loads(PAYLOAD_TEXT)
    TMP.mkdir(parents=True, exist_ok=True)
    _run(sys.executable, "-m", "pip", "install", "-q", "-U", "unsloth", "unsloth_zoo")
    if _major(_installed("transformers")) < 5:  # Qwen3.5 needs transformers v5 (Unsloth's docs)
        _run(sys.executable, "-m", "pip", "install", "-q", "-U", "transformers>=5")

    from unsloth import FastLanguageModel  # noqa: I001 - Unsloth must load before transformers
    import torch
    from datasets import Dataset
    from huggingface_hub import snapshot_download
    from transformers import TrainerCallback
    from trl import SFTTrainer

    base = snapshot_download(payload["base"]["repo"], revision=payload["base"]["revision"],
                             local_dir=str(TMP / "base"))  # fmt: skip
    # 16-bit LoRA: Unsloth advises against 4-bit (QLoRA) on Qwen3.5 (quantization differences).
    model, loaded = FastLanguageModel.from_pretrained(
        model_name=base, max_seq_length=MAX_TOKENS, load_in_4bit=False, load_in_16bit=True,
        full_finetuning=False,
    )  # fmt: skip
    tokenizer = getattr(loaded, "tokenizer", loaded)
    templated = tokenizer if getattr(tokenizer, "chat_template", None) else loaded
    model = FastLanguageModel.get_peft_model(
        model, r=LORA_R, lora_alpha=LORA_ALPHA, lora_dropout=0, bias="none",
        target_modules=TARGETS, use_gradient_checkpointing="unsloth", random_state=SEED,
    )  # fmt: skip
    touched = [name for name, _ in model.named_modules() if "lora_A" in name]
    if any("visual" in name or "vision" in name for name in touched):
        raise SystemExit("the LoRA reached the vision encoder: text layers only")

    def prompt(row: dict) -> str:
        return templated.apply_chat_template(messages(payload, row), tokenize=False,
                                             add_generation_prompt=True,
                                             enable_thinking=False)  # fmt: skip

    class StopOnNan(TrainerCallback):
        """fp16 on a T4 can overflow: a NaN loss ends the run here, never a broken adapter."""

        def on_log(self, args, state, control, logs=None, **kwargs):  # noqa: ANN001, ANN003, ARG002
            if logs and "loss" in logs and logs["loss"] != logs["loss"]:
                raise SystemExit(f"the loss became NaN at step {state.global_step}")

    def fits(row: dict) -> bool:
        return len(tokenizer(prompt(row) + target_text(row) + END).input_ids) <= MAX_TOKENS

    train = [row for row in payload["train"] if fits(row)]
    dev = [row for row in payload["dev"] if fits(row)]
    data = Dataset.from_list([{"prompt": prompt(row), "completion": target_text(row) + END}
                              for row in train])  # fmt: skip
    bf16 = torch.cuda.is_bf16_supported()
    trainer = SFTTrainer(
        model=model, tokenizer=tokenizer, train_dataset=data,
        args=_config(per_device_train_batch_size=BATCH, gradient_accumulation_steps=ACCUMULATE,
                     num_train_epochs=EPOCHS, learning_rate=LEARNING_RATE, warmup_ratio=0.05,
                     lr_scheduler_type="cosine", logging_steps=10, save_steps=200,
                     save_total_limit=2, output_dir=str(TMP / "checkpoints"), optim="adamw_8bit",
                     seed=SEED, fp16=not bf16, bf16=bf16, report_to="none",
                     dataset_num_proc=1),
        callbacks=[StopOnNan()],
    )  # fmt: skip
    trained = trainer.train()
    losses = [round(entry["loss"], 4) for entry in trainer.state.log_history if "loss" in entry]

    FastLanguageModel.for_inference(model)
    readings: list[dict | None] = []
    took: list[float] = []
    for row in dev:
        ids = tokenizer(prompt(row), return_tensors="pt").to(model.device)
        began = time.time()
        out = model.generate(**ids, max_new_tokens=NEW_TOKENS, do_sample=False)
        took.append(time.time() - began)
        readings.append(read(tokenizer.decode(out[0][ids.input_ids.shape[1]:],
                                              skip_special_tokens=True)))  # fmt: skip
    scores = score(dev, readings)

    adapter = WORK / "adapter"
    model.save_pretrained(str(adapter))
    tag = payload["base"]["llama_cpp"]
    llama = TMP / "llama.cpp"
    _run("git", "clone", "--depth", "1", "--branch", tag,
         "https://github.com/ggml-org/llama.cpp", str(llama))  # fmt: skip
    _run(sys.executable, "-m", "pip", "install", "-q", str(llama / "gguf-py"))
    out_file = WORK / "reader-lora.gguf"
    _run(sys.executable, str(llama / "convert_lora_to_gguf.py"), str(adapter), "--base", base,
         "--outtype", "f16", "--outfile", str(out_file))  # fmt: skip

    import peft
    import transformers
    import trl
    import unsloth

    manifest = {
        "file": out_file.name, "sha256": _sha256(out_file), "bytes": out_file.stat().st_size,
        "payload_sha256": hashlib.sha256(PAYLOAD_TEXT.encode("utf-8")).hexdigest(),
        "base": payload["base"], "counts": payload["counts"],
        "kept": {"train": len(train), "dev": len(dev),
                 "too_long": len(payload["train"]) + len(payload["dev"]) - len(train) - len(dev)},
        "settings": {"lora_r": LORA_R, "lora_alpha": LORA_ALPHA, "epochs": EPOCHS,
                     "learning_rate": LEARNING_RATE, "batch": BATCH, "accumulate": ACCUMULATE,
                     "max_tokens": MAX_TOKENS, "seed": SEED, "targets": TARGETS, "bf16": bf16,
                     "four_bit_base": False},
        "dev": scores, "dev_decisions": [list(decision(r)) for r in readings],
        "dev_p50_s": sorted(took)[len(took) // 2] if took else None,
        "train_loss": losses, "train_seconds": round(trained.metrics.get("train_runtime", 0)),
        "versions": {"torch": torch.__version__, "transformers": transformers.__version__,
                     "trl": trl.__version__, "peft": peft.__version__,
                     "unsloth": getattr(unsloth, "__version__", "?")},
        "gpu": torch.cuda.get_device_name(0), "seconds": round(time.time() - started),
    }  # fmt: skip
    (WORK / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    said = {k: manifest[k] for k in ("sha256", "bytes", "dev", "seconds")}
    sys.stdout.write(json.dumps(said) + "\n")


if __name__ == "__main__":
    main()
