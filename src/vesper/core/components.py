"""Every file vesper's setup can fetch, pinned (documents/first-run-plan.md, section 3.1).

One list, read by ``vesper setup``, CI and the tests. A test holds each pin to every other place
it lives (``local_llm.VARIANTS``, ``triage/embed.py``, the CI workflow), so a pin cannot change
in one place only. Every address is HTTPS and fixed to a release or a commit, never "latest";
every file is checked by size and SHA-256 before it is used.
"""

from dataclasses import dataclass

PROFILES = ("minimal", "standard", "full")


@dataclass(frozen=True, slots=True)
class Download:
    url: str
    sha256: str
    size: int

    @property
    def filename(self) -> str:
        return self.url.rsplit("/", 1)[-1]


@dataclass(frozen=True, slots=True)
class Component:
    """One thing setup installs. ``folder`` is relative to vesper's home; ``check`` is a file
    that must exist inside it once installed. ``kind``: ``zip`` (each download unpacked into the
    folder, members under ``strip`` only, ``only`` limiting them), ``file`` (each download
    kept as it is), ``msi`` (an administrative extract into the folder), ``embedder``
    (``triage/embed.download``) or ``voice`` (``core/speech``'s pins). ``needs``: ``cuda``,
    ``no_cuda``, ``small`` or ``large`` (memory), chosen by ``installer.plan``."""

    name: str
    purpose: str
    folder: str
    downloads: tuple[Download, ...]
    check: str
    kind: str = "zip"
    strip: str = ""
    only: tuple[str, ...] | None = None
    profiles: tuple[str, ...] = PROFILES
    needs: str = ""
    licence: str = ""

    @property
    def size(self) -> int:
        return sum(d.size for d in self.downloads)


_LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b11371/"
_QWEN = ("https://huggingface.co/bartowski/Qwen_Qwen3.5-2B-GGUF/resolve/"
         "7d26695454df6de5fbcce2e58681e62dae06ce43/")  # fmt: skip  # Apache-2.0, not gated

COMPONENTS: tuple[Component, ...] = (
    Component("embedder", "reads what you ask (bge-small-en-v1.5, on the CPU)",
              "tools/models/bge-small-en-v1.5", (), "", kind="embedder", licence="MIT"),
    Component("git", "git commands and GitHub clones (MinGit 2.55.0.5)", "tools/git",
              (Download("https://github.com/git-for-windows/git/releases/download/"
                        "v2.55.0.windows.5/MinGit-2.55.0.5-64-bit.zip",
                        "56d7b226b7693196cfc71fef26568f536c4a021ab6c37ff2db4287bed908e96e",
                        38_989_688),),
              "cmd/git.exe", licence="GPL-2.0"),
    Component("ripgrep", "searching inside files (ripgrep 15.1.0)", "tools/ripgrep",
              (Download("https://github.com/BurntSushi/ripgrep/releases/download/15.1.0/"
                        "ripgrep-15.1.0-x86_64-pc-windows-msvc.zip",
                        "124510b94b6baa3380d051fdf4650eaa80a302c876d611e9dba0b2e18d87493a",
                        1_810_687),),
              "rg.exe", strip="ripgrep-15.1.0-x86_64-pc-windows-msvc/", only=("rg.exe",),
              licence="MIT or Unlicense"),
    Component("llama.cpp-cpu", "runs the local model on the processor (llama.cpp b11371)",
              "tools/llama.cpp-cpu",
              (Download(_LLAMA + "llama-b11371-bin-win-cpu-x64.zip",
                        "085d650f1b4b0725a32c2421b970da5c5d2f769202cd16f89591ac9dcce835c6",
                        19_352_488),),
              "llama-server.exe", profiles=("standard", "full"), needs="no_cuda",
              licence="MIT"),
    Component("llama.cpp-cuda", "runs the local model on the NVIDIA card (llama.cpp b11371)",
              "tools/llama.cpp",
              (Download(_LLAMA + "llama-b11371-bin-win-cuda-12.4-x64.zip",
                        "72cd63b7daea25bcf9e638e144588c1b53351127c2ad9e1810ee9188d3d82abf",
                        263_486_696),
               Download(_LLAMA + "cudart-llama-bin-win-cuda-12.4-x64.zip",
                        "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
                        391_443_627)),
              "llama-server.exe", profiles=("standard", "full"), needs="cuda", licence="MIT"),
    Component("qwen-q4", "the local model: answers with no key, and anything private",
              "models/qwen3.5-gguf-local",
              (Download(_QWEN + "Qwen_Qwen3.5-2B-Q4_K_M.gguf",
                        "57a1085840f497d764a7fc5d346922dbde961efb54cc792ea81d694fd846a1d8",
                        1_396_198_496),),
              "Qwen_Qwen3.5-2B-Q4_K_M.gguf", kind="file", profiles=("standard", "full"),
              needs="large", licence="Apache-2.0"),
    Component("qwen-iq3", "the local model, smaller: for a machine with little memory",
              "models/qwen3.5-gguf-local",
              (Download(_QWEN + "Qwen_Qwen3.5-2B-IQ3_M.gguf",
                        "17a10e2a91e5169d45b70290b3fa5008ed3e4733d8b0ddc983226d2560cf4c40",
                        1_187_859_552),),
              "Qwen_Qwen3.5-2B-IQ3_M.gguf", kind="file", profiles=("standard", "full"),
              needs="small", licence="Apache-2.0"),
    # The 26.2 branch's last release, from TDF's permanent archive ("stable/" drops a release
    # within months). SHA-256 and size as TDF publishes them (the .mirrorlist page). Unpacked by
    # an administrative extract (msiexec /a): nothing registered with Windows, as the owner's
    # copy was made (documents/week0-spike-results.md).
    Component("libreoffice", "converts and renders documents (doc.convert, decks, reports)",
              "tools/libreoffice",
              (Download("https://downloadarchive.documentfoundation.org/libreoffice/old/26.2.7.3/"
                        "win/x86_64/LibreOffice_26.2.7.3_Win_x86-64.msi",
                        "480fecf759fc6393bd614fbf43753eb95a8198fc1a065d41b727e3b664cd1e59",
                        373_121_024),),
              "program/soffice.exe", kind="msi", profiles=("full",), licence="MPL-2.0"),
    # core/speech.py's own pins (speech to text, the end of a turn): fetched by its own
    # setup_models through web.download. The wake-word models are placed by hand (decision D8).
    Component("voice", "hears you: speech to text on this machine (faster-whisper base.en)",
              "tools/models", (), "", kind="voice", profiles=("full",), licence="MIT"),
)  # fmt: skip


def by_name(name: str) -> Component:
    for component in COMPONENTS:
        if component.name == name:
            return component
    raise KeyError(name)


def size_of(component: Component) -> int:
    """The bytes a component fetches: the embedder's are ``triage/embed.FILES``'s own pins."""
    if component.kind == "embedder":
        from vesper.triage import embed

        return sum(f.size for f in embed.FILES)
    if component.kind == "voice":
        return sum(p.size for p in voice_pins())
    return component.size


def voice_pins() -> tuple:
    """The voice files setup fetches: ``core/speech``'s pins that have an address."""
    from vesper.core import speech

    return tuple(p for p in (*speech.PINNED, *speech.TURN_FILES) if p.url)
