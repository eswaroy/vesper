"""``image.ask``: answer a question about a picture the person hands over (Phase 5, rev 5).

**Passive, and only passive.** It reads an image the person named (a screenshot, a photo of a
whiteboard) and answers in words. It never acts: nothing consumes its answer to press, type or
move anything, no composite takes it as a step, and the screen route (``core/screen.py``) never
calls it. Acting from pixels or coordinates is the banned vision GUI agent (plan section 34,
Category E), whatever this is extended to later; the prompt also tells the model never to give
coordinates or operating steps.

**What leaves the machine, and the consent for it.** The egress gate reads text, not pixels, so
an image's content cannot be classified before it is sent. It is therefore sent only after the
person says yes at the confirmation gate, which names the file and the destination
(``confirmation: CONFIRM``: asked every time); only to a model whose configuration says it
reads images (Gemini's free tier today, whose terms allow it to be used: the gate's question
says so); never to Groq or the local model, which do not. The question passes the gate as
usual; the image's path is reduced to its file name in what is sent.

PNG, JPEG and WebP, by their bytes, not their names; at most 4 MB.
"""

import base64
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

PROMPT_VERSION = "image-1"
MAX_BYTES = 4_000_000
MAX_ANSWER_CHARS = 4_000
_KINDS = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
_INSTRUCTIONS = """You answer the person's question about the image they gave you.

Rules:
- Describe only what is visible in the image; say plainly when something cannot be read or
  is not shown. Never guess names, numbers or text you cannot see.
- Answer in plain sentences. Never give screen coordinates, pixel positions, or step-by-step
  instructions for clicking or typing: you are describing a picture, not operating anything."""


# An absolute path to an image, as a person might type it (a drive or a share, either slash).
_IMAGE_PATH = re.compile(
    r"(?:[A-Za-z]:|\\\\[^\\/\s]+|//[^\\/\s]+)[\\/][^\"'\n<>|?*]*?\.(?:png|jpe?g|webp)\b",
    re.IGNORECASE,
)


def without_paths(question: str, path: str) -> str:
    """The question with every way of writing the image's path, and any other image path,
    reduced to the file's name (Phase 5 review: only the exact normalised string was replaced,
    so "c:/users/.../x.png" typed with other slashes or case left the whole path in)."""
    name = Path(path).name
    for form in {path, path.replace("\\", "/"), path.replace("/", "\\")}:
        question = re.sub(re.escape(form), lambda _: name, question, flags=re.IGNORECASE)
    return _IMAGE_PATH.sub(lambda match: Path(match.group(0).replace("\\", "/")).name, question)


def media_type(data: bytes) -> str | None:
    for magic, kind in _KINDS:
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def load(path: str) -> tuple[bytes, str]:
    """The image's bytes and type, or ValueError saying why it cannot be sent."""
    source = Path(path)
    size = source.stat().st_size
    if size > MAX_BYTES:
        raise ValueError(f"{source.name} is {size / 1e6:.1f} MB; at most 4 MB is sent")
    data = source.read_bytes()
    kind = media_type(data)
    if kind is None:
        raise ValueError(f"{source.name} is not a PNG, JPEG or WebP image")
    return data, kind


class AskImage:
    max_tokens = 800
    reads_images = True  # the executor asks only a rung that reads images

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, Any]]:
        path = str(params["image"])
        data, kind = load(path)
        question = str(params.get("question") or "What is in this image?")
        # The path never leaves: only the file's name stands in for it in the question.
        question = without_paths(question, path)
        encoded = base64.b64encode(data).decode("ascii")
        return [
            {"role": "system", "content": _INSTRUCTIONS},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:{kind};base64,{encoded}"}},
                ],
            },
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        answer = text.strip()
        if not answer:
            raise ValueError("the answer is empty")
        if len(answer) > MAX_ANSWER_CHARS:
            raise ValueError(f"the answer is over {MAX_ANSWER_CHARS} characters: be brief")
        if re.search(r"\(\s*\d{2,4}\s*,\s*\d{2,4}\s*\)", answer):
            raise ValueError("the answer gives coordinates; describe the picture in words only")
        return {"answer": answer, "image": Path(str(params["image"])).name}


ask_image = AskImage()


def egress(image: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves: the image and the question, to the rungs that read images."""
    from vesper.core.model_registry import ladder

    hosts = sorted(
        {p.base_url.split("/")[2] for p in ladder() if getattr(p, "accepts_images", False)}
    )
    name = Path(image).name if image else "the image"
    size = Path(image).stat().st_size if image and Path(image).is_file() else 0
    return [
        (f"the image {name} ({size // 1000} KB, whatever it shows) and your question",
         ", ".join(hosts) or "no model that reads images"),
    ]  # fmt: skip
