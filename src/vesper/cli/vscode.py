"""``vesper vscode`` — vesper in VS Code (2026-11-27, documents/github-expert.md section 5).

    vesper vscode setup     make the extension (a .vsix in vesper's own data folder) that starts
                            this vesper, and print the one command that installs it
    vesper vscode serve     the extension's channel (it starts this itself; not for typing)

Installing is the owner's: `code --install-extension <the .vsix>`, as setup prints it. vesper
never installs it, never edits VS Code's settings and never starts VS Code.
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

PUBLISHER = "eswaroy"
NAME = "vesper"
FILES = ("package.json", "extension.js", "README.md")


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "vscode", help="vesper in VS Code: make the extension, or serve it",
        description="Make the VS Code extension that talks to this vesper (setup), or serve it "
        "(serve, which the extension starts itself).",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="vscode_command", metavar="<action>")
    setup = sub.add_parser("setup", help="make the extension and print how to install it")
    setup.set_defaults(handler=_setup)
    serve = sub.add_parser("serve", help="the extension's channel (started by the extension)")
    serve.set_defaults(handler=_serve)
    parser.set_defaults(handler=_setup)


def extension_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "api" / "vscode_extension"


def version() -> str:
    found = json.loads((extension_dir() / "package.json").read_text(encoding="utf-8"))
    return str(found["version"])


def _manifest(ver: str, description: str) -> str:
    from xml.sax.saxutils import escape

    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{NAME}" Version="{ver}" Publisher="{PUBLISHER}" />
    <DisplayName>{NAME}</DisplayName>
    <Description xml:space="preserve">{escape(description)}</Description>
    <Tags>git,github</Tags>
    <Categories>SCM Providers,Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.80.0" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
"""  # noqa: E501 - the manifest's own XML, as VS Code's packager writes it


_CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
</Types>
"""


def build(destination: Path, *, python: Path, home: Path) -> Path:
    """The .vsix: the extension's files, and ``launcher.json`` naming this vesper's Python and
    folder (on this machine only: the .vsix lives in vesper's data folder, never in git)."""
    source = extension_dir()
    package = json.loads((source / "package.json").read_text(encoding="utf-8"))
    ver = str(package["version"])
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f"{NAME}-{ver}.vsix"
    launcher = {"python": str(python), "cwd": str(home)}
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("extension.vsixmanifest", _manifest(ver, str(package["description"])))
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        for name in FILES:
            archive.write(source / name, f"extension/{name}")
        archive.writestr("extension/launcher.json", json.dumps(launcher, indent=2) + "\n")
    return target


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.paths import data_dir

    home = Path(__file__).resolve().parents[3]
    made = build(data_dir() / "vscode", python=Path(sys.executable), home=home)
    print(f"Made the VS Code extension: {made}")
    print("Install it (once, and again after each `vesper vscode setup`):")
    print(f'  code --install-extension "{made}"')
    print("Then, in VS Code: Ctrl+Alt+V asks vesper in your own words; the Source Control bar has")
    print("vesper's Commit and Ship; the status bar shows your branch. Every change asks first,")
    print("and what cannot be taken back (a push, a merge, a comment) needs a typed yes.")
    print("Changes on GitHub need the write token: `vesper github setup`.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from vesper.api.vscodeserve import main

    return main()
