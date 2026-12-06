# E4: the speech-to-text candidates (download record)

*Top-tier plan item E4, "faster, streaming speech recognition". **Approved by the owner on
2026-12-06** with the E3 batch ("everything is approved"). The files below are fetched,
hash-checked and in `tools/models/stt/`, for measurement only: no front door loads them
([speech-recognition.md](speech-recognition.md)).*

Fetched only by `vesper voice setup --stt NAME` through `web.download` (the Hugging Face CDN
allowance). Every file is checked against its pin before every load (`eval/stt_candidates.py`,
`CANDIDATES`). Weights are CTranslate2's own format or safetensors, never a pickle. No code from a
model folder is run.

## faster-whisper small.en (`whisper-small`, `whisper-small-cpu`)

| | |
|---|---|
| Repository | `Systran/faster-whisper-small.en` |
| Revision | commit `d1d751a5f8271d482d14ca55d9e2deeebbae577f` |
| Licence | MIT |
| `model.bin` | 483,545,366 bytes, SHA-256 `62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a` |
| `config.json`, `tokenizer.json`, `vocabulary.txt` | 2,657 / 2,128,466 / 422,309 bytes, pinned by git blob id |

## Moonshine streaming small (`moonshine`)

| | |
|---|---|
| Repository | `moonshine-ai/moonshine-streaming-small` |
| Revision | commit `2c036506f23a09c18df5a50057599ba6d9280999` |
| Licence | MIT |
| `model.safetensors` | 560,571,228 bytes, SHA-256 `003635df57b9a47771fd94a6290ab517d7487d0026c165ca9f2ac90411802646` |
| Six small JSON files | configs and the tokenizer (1,676,069 bytes), pinned by git blob id |

Nothing is deleted by vesper. The owner may remove `tools/models/stt/` once E4 is closed, since
neither candidate was admitted.
