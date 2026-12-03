"""The analysis image: pandas, numpy and matplotlib in the Docker sandbox (top-tier D2).

Code a model writes to analyse the owner's file runs only here: the Docker backend's every limit
(no network, read-only but for one output folder, memory, CPU and process caps, no capabilities,
user nobody), in an image holding the pinned base Python and these packages.

- **Only the owner's approved files** (2026-12-03, ``documents/d2-download-batch.md``): 14 Linux
  wheels from PyPI, each pinned by size and SHA-256, fetched by ``vesper analysis setup`` through
  ``web.download`` (the egress gate on every hop) into ``tools/models/sandbox-wheels/``. A file
  that does not match is removed and nothing is built.
- **Installed with the network off**: ``docker build --network none`` and ``pip install --no-index``
  from those files alone; nothing is fetched inside Docker. The tag is the hash of the list, the
  base and the recipe, so a changed list is a new image, never taken for the old one.
"""

import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import speech
from vesper.core.speech import Pinned

FOLDER = "sandbox-wheels"
REPOSITORY = "vesper-analysis"
BUILD_FLAGS = ["--network", "none", "--pull=false", "--quiet"]
LABEL = "vesper.analysis"


class AnalysisImageError(RuntimeError):
    """The wheels are missing or not the pinned ones, or Docker could not build the image."""


@dataclass(frozen=True, slots=True)
class Wheel:
    package: str
    filename: str
    size: int
    sha256: str
    url: str


_PYPI = "https://files.pythonhosted.org/packages"
# The owner's approved list (2026-12-03): sizes, hashes and addresses from PyPI's own records.
WHEELS: tuple[Wheel, ...] = (
    Wheel("numpy", "numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
          16_717_410, "b7e18c623bb5c95acb3b3328861272816ba199fb531921c5d6d0b675f1fde9e3",
          f"{_PYPI}/65/af/aa78d1a88805456e212b65461354cd943197fb9acecc4c90fd12295123a3/"
          "numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"),
    Wheel("pandas", "pandas-3.1.2-cp312-cp312-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl",
          12_029_019, "fd9db4e343bdea7949c1daa8c532839ebf3ab00176b435b51cd8528af1e3d045",
          f"{_PYPI}/b3/23/bbcf4ce35c6d19c4b124a988bb7826ce524725468c714e2c25509809cecc/"
          "pandas-3.1.2-cp312-cp312-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl"),
    Wheel("matplotlib",
          "matplotlib-3.11.2-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
          9_860_353, "df4f7784aca81a94f254c0a2767d592ee25f407e488f5fa7203e51093fb6ca27",
          f"{_PYPI}/b8/90/2b3fd67ee273163faeda6d514be70b5596eaa0fd77b60ffc294ad0b34f5f/"
          "matplotlib-3.11.2-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"),
    Wheel("python-dateutil", "python_dateutil-2.9.0.post0-py2.py3-none-any.whl",
          229_892, "a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427",
          f"{_PYPI}/ec/57/56b9bcc3c9c6a792fcbaf139543cee77261f3651ca9da0c93f5c1221264b/"
          "python_dateutil-2.9.0.post0-py2.py3-none-any.whl"),
    Wheel("pytz", "pytz-2026.4-py2.py3-none-any.whl",
          506_747, "9d514388fbc89ca0833203464272ac485b8828568ab73532f5020f17e892a0ff",
          f"{_PYPI}/d5/11/e3df59614bebe0ca50c905442603eda64ae7ac19811d4e4f74aa2d51ca85/"
          "pytz-2026.4-py2.py3-none-any.whl"),
    Wheel("tzdata", "tzdata-2026.4-py2.py3-none-any.whl",
          347_494, "c2169a8b0a7a5e9674da5a135ccdfb2b3e671b333ed9fed17b41f73c34476e81",
          f"{_PYPI}/f9/bc/8737e8d54cf51106118039b83f485a4783112fab49ea9d044b234978a46e/"
          "tzdata-2026.4-py2.py3-none-any.whl"),
    Wheel("six", "six-1.17.0-py2.py3-none-any.whl",
          11_050, "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274",
          f"{_PYPI}/b7/ce/149a00dd41f10bc29e5921b496af8b574d8413afcd5e30dfa0ed46c2cc5e/"
          "six-1.17.0-py2.py3-none-any.whl"),
    Wheel("contourpy",
          "contourpy-1.4.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
          383_243, "875f42444c9cf48d56f724f2637e60d0f73b3b12c9041e1484580a233edf9591",
          f"{_PYPI}/78/f9/b6831508960d559581c448532ba4df312217072975486dbf2b24fcc5b76f/"
          "contourpy-1.4.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"),
    Wheel("cycler", "cycler-0.12.1-py3-none-any.whl",
          8_321, "85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30",
          f"{_PYPI}/e7/05/c19819d5e3d95294a6f5947fb9b9629efb316b96de511b418c53d245aae6/"
          "cycler-0.12.1-py3-none-any.whl"),
    Wheel("fonttools",
          "fonttools-4.66.0-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
          5_396_689, "aea0cc5609a5f2a2500f91bd6e1989fdd22da0f225be00dc1c4cec775838a7d0",
          f"{_PYPI}/6d/56/3c862bdd297a272a37e2ba1149da01446fd3f387ee80855699bb939bf5b2/"
          "fonttools-4.66.0-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"),
    Wheel("kiwisolver",
          "kiwisolver-1.5.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
          1_477_929, "34633ecf50d16187ab8e5528b7a2530f2feb4e23f300db4672538b51cfc5cd38",
          f"{_PYPI}/fc/f4/dadfec469313c7f428efa7e84b4aba9732f813c13ea7131a24b7b008ef57/"
          "kiwisolver-1.5.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"),
    Wheel("packaging", "packaging-26.3-py3-none-any.whl",
          129_956, "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c",
          f"{_PYPI}/63/34/ba1c580383c9eada3711951fef0795c80b829a078d72188184bcab9dd527/"
          "packaging-26.3-py3-none-any.whl"),
    Wheel("pillow", "pillow-12.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
          7_040_201, "b87843e225e74576437fd5b6a4c2205d422754f84a06942cfaf1dc32243e45a8",
          f"{_PYPI}/4f/87/424511bdcd02c8d7acf9f65caa09f291a519b16bd83c3fb3374b3d4ae951/"
          "pillow-12.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"),
    Wheel("pyparsing", "pyparsing-3.3.3-py3-none-any.whl",
          126_420, "ece8c00a69cf01b45d0b1dedabb469c90d8caf996d4fda40f147627a122849a4",
          f"{_PYPI}/38/bb/d215ee7c73b61497b28a5503f9f53523f294fcc936762b7caf90e0c1c2b5/"
          "pyparsing-3.3.3-py3-none-any.whl"),
)  # fmt: skip

_RECIPE = """FROM {base}
COPY wheels /tmp/wheels
RUN pip install --no-index --no-cache-dir --find-links /tmp/wheels {packages} \\
    && rm -rf /tmp/wheels \\
    && MPLCONFIGDIR=/opt/mpl python -c "import matplotlib.pyplot"
ENV MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl PYTHONDONTWRITEBYTECODE=1
LABEL {label}="1" {label}.list="{digest}"
"""


def pins() -> tuple[Pinned, ...]:
    """The wheels as vesper's checked downloads (``speech.setup_models`` fetches and checks)."""
    return tuple(Pinned(f"{FOLDER}/{w.filename}", w.size, w.sha256, w.url) for w in WHEELS)


def _digest(wheels: tuple[Wheel, ...] | list[Wheel] = WHEELS) -> str:
    from vesper.safety.sandbox.docker import BASE_IMAGE

    listed = [[w.filename, w.sha256] for w in wheels]
    raw = json.dumps([BASE_IMAGE, listed, _RECIPE]).encode()
    return hashlib.sha256(raw).hexdigest()[:12]


def image_tag(wheels: tuple[Wheel, ...] | list[Wheel] = WHEELS) -> str:
    return f"{REPOSITORY}:{_digest(wheels)}"


def dockerfile() -> str:
    from vesper.safety.sandbox.docker import BASE_IMAGE

    return _RECIPE.format(base=BASE_IMAGE, packages=" ".join(w.package for w in WHEELS),
                          label=LABEL, digest=_digest())  # fmt: skip


def problems() -> list[str]:
    """What is wrong with the wheels (empty: every one is here and is the pinned file)."""
    return speech.verify_models(pins=pins(), setup="vesper analysis setup")


def fetch(client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch the missing wheels through ``web.download`` and check them all."""
    try:
        return speech.setup_models(client, resolve, pins=pins())
    except speech.SpeechModelError as error:
        raise AnalysisImageError(str(error)) from None


def build(backend: Any) -> str:
    """Build the analysis image from the checked wheels with the network off; returns its tag.
    The pinned base must be here (``vesper factory setup`` fetches it, asking first)."""
    found = problems()
    if found:
        raise AnalysisImageError("; ".join(found))
    if not backend.has_base():
        raise AnalysisImageError("the pinned Python base image is not here: run vesper factory "
                                 "setup first")  # fmt: skip
    tag = image_tag()
    with tempfile.TemporaryDirectory(prefix="vesper-analysis-image-") as scratch:
        context = Path(scratch)
        (context / "wheels").mkdir()
        for wheel in WHEELS:
            shutil.copyfile(speech.models_dir() / FOLDER / wheel.filename,
                            context / "wheels" / wheel.filename)  # fmt: skip
        (context / "Dockerfile").write_text(dockerfile(), encoding="utf-8")
        from vesper.safety.sandbox.docker import BUILD_S

        built = backend.ask(["build", *BUILD_FLAGS, "--tag", tag, str(context)], timeout=BUILD_S)
    if built is None or built.returncode != 0:
        detail = (built.stderr or "").strip().splitlines()[-1:] if built is not None else []
        raise AnalysisImageError("docker could not build the analysis image"
                                 + (f": {detail[0]}" if detail else ""))  # fmt: skip
    return tag


def built(backend: Any) -> bool:
    found = backend.ask(["image", "inspect", "--format", "{{.Id}}", image_tag()])
    return found is not None and found.returncode == 0 and bool(found.stdout.strip())
