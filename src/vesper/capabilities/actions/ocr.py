"""Windows' own OCR (``Windows.Media.Ocr``), reading the lines of text in one image.

Built into Windows 10 and 11, offline, nothing downloaded. Reached through Windows PowerShell 5.1
(``KNOWN_BINARIES["powershell"]``, from ``SystemRoot``, never ``PATH``), as the toast is: a fixed
script passed encoded (``-EncodedCommand``: Windows PowerShell reads ``-Command -`` from standard
input line by line, which breaks its multi-line blocks), the image's path in an environment
variable, so nothing passed to it becomes code. **It returns the lines' text and nothing
else**: the engine knows where each word is, and the script never prints it, so no coordinate
can reach anything that acts (tier 4, the banned vision GUI agent, stays banned).

The image is written to vesper's own ``data/ocr/`` for the moment the script reads it, then
removed. Measured 2026-10-04 (AC, the CPU otherwise idle): recognition 79-98 ms an image (a
978x550 window, an A4 page at 100 dpi), **315-502 ms end to end**, most of it Windows PowerShell
starting (1.8-2.1 s while another measurement held the CPU).
"""

import base64
import os
import subprocess
import uuid

from vesper.core import paths

TIMEOUT_S = 20
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$storage = [Windows.Storage.StorageFile]::GetFileFromPathAsync($env:VESPER_OCR_IMAGE)
$file = Await $storage ([Windows.Storage.StorageFile])
$opened = $file.OpenAsync([Windows.Storage.FileAccessMode]::Read)
$stream = Await $opened ([Windows.Storage.Streams.IRandomAccessStream])
$decoding = [Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)
$decoder = Await $decoding ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
foreach ($line in $result.Lines) { $line.Text }
"""


ENCODED = base64.b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")


class OcrError(RuntimeError):
    """Windows could not read the image (no OCR language installed, a damaged image)."""


def read_lines(png: bytes) -> list[str]:
    """The lines of text Windows reads in a PNG image, top to bottom."""
    from vesper.core.binaries import resolve_binary

    folder = paths.data_dir() / "ocr"
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / f"{uuid.uuid4().hex}.png"
    image.write_bytes(png)
    try:
        done = subprocess.run(
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", ENCODED],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=TIMEOUT_S, env={**os.environ, "VESPER_OCR_IMAGE": str(image)},
        )  # fmt: skip
    finally:
        image.unlink(missing_ok=True)  # noqa: TID251 - vesper's own temporary image, not user data
    if done.returncode != 0:
        raise OcrError(f"Windows OCR failed (exit {done.returncode})")
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]
