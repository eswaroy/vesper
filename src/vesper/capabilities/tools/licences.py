"""What a model's or a dataset's licence lets the owner do, in one sentence (2026-10-17, feature 8
of the engineer features; documents/engineer-features.md section 8). A rule over the licence id
Hugging Face records (SPDX-like: ``apache-2.0``, ``cc-by-nc-4.0``, ``llama3.1``); never legal
advice, and a licence it does not know is said as one to read, never as permitted.
"""

import re

PERMISSIVE = frozenset({
    "apache-2.0", "mit", "bsd", "bsd-2-clause", "bsd-3-clause", "bsd-3-clause-clear", "isc",
    "cc0-1.0", "cc-by-4.0", "cc-by-3.0", "cc-by-2.0", "unlicense", "bsl-1.0", "zlib", "afl-3.0",
    "artistic-2.0", "ecl-2.0", "postgresql", "odc-by", "pddl", "cdla-permissive-1.0",
    "cdla-permissive-2.0", "wtfpl", "ms-pl", "ncsa", "openmdw",
})  # fmt: skip
SHARE_ALIKE = frozenset({
    "cc-by-sa-4.0", "cc-by-sa-3.0", "gpl", "gpl-2.0", "gpl-3.0", "lgpl", "lgpl-2.1", "lgpl-3.0",
    "agpl-3.0", "mpl-2.0", "epl-1.0", "epl-2.0", "osl-3.0", "cdla-sharing-1.0", "odbl", "gfdl",
    "eupl-1.1", "eupl-1.2",
})  # fmt: skip
USE_RESTRICTED = re.compile(r"(?i)^(?:.*-)?(?:open|bloom-)?rail(?:-[a-z]+)?(?:\+\+)?$|openrail")
NON_COMMERCIAL = re.compile(r"(?i)(?:^cc-by-nc|noncommercial|non-commercial|research-only|"
                            r"fair-noncommercial)")  # fmt: skip
NO_DERIVATIVES = re.compile(r"(?i)^cc-by-nd")
CUSTOM = re.compile(r"(?i)^(?:llama\d(?:\.\d)?|gemma|deepseek|qwen|tongyi-qianwen|other|"
                    r"apple-[\w-]+|c-uda|intel-research|deepfloyd-if-license|h-research|"
                    r"[\w.-]+-community-license|[\w.-]+-license)$")  # fmt: skip


def classify(licence: str | None) -> tuple[str, str]:
    """(class, one sentence): permissive, share-alike, use-restricted, non-commercial,
    no-derivatives, custom, unknown or none."""
    name = (licence or "").strip().lower()
    if not name:
        return "none", ("no licence is stated: by default nobody may reuse it; ask its authors "
                        "before using it")  # fmt: skip
    if NO_DERIVATIVES.search(name):
        return "no-derivatives", f"{name}: no derivatives, so fine-tuning it is not allowed"
    if NON_COMMERCIAL.search(name):
        return "non-commercial", f"{name}: non-commercial use only"
    if name in PERMISSIVE:
        return "permissive", (f"{name}: permissive; commercial use and fine-tuning are allowed "
                              "(keep its notice)")  # fmt: skip
    if name in SHARE_ALIKE:
        return (
            "share-alike",
            f"{name}: share-alike; what you release from it carries the same licence",
        )
    if USE_RESTRICTED.search(name):
        return "use-restricted", f"{name}: open, with a list of forbidden uses to read"
    if CUSTOM.search(name):
        return "custom", f"{name}: its own licence; read it before any commercial use"
    return "unknown", f"{name}: a licence vesper does not know; read it before using it"
