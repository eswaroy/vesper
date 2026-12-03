# D2: the analysis image's download list, for the owner's approval (Q3: a list first)

*Top-tier plan item D2, "the safe code interpreter" (master plan B2), prepared 2026-12-03. Nothing
below downloads until the owner approves this list. Anything not on it needs a new list.*

## Why

"Analyse sales.csv and plot monthly totals" runs code a model wrote, so it runs only in the Docker
sandbox:

- no network;
- the file read-only;
- one output folder;
- time and memory caps.

The sandbox image today holds Python and pytest only, copied from vesper's own `.venv`. Those copies
are Windows builds, which cannot run in the Linux container, so analysis needs the Linux builds of
pandas, numpy and matplotlib.

## How they would be fetched and used

1. **Fetched on this machine** through `web.download`, every hop through the egress gate. Each file
   is checked against PyPI's own SHA-256 below; a file that does not match is removed.
2. **Installed into the image with the network off** (`docker build --network none`, `pip install
   --no-index` from those files only). Nothing is fetched inside Docker.
3. **Built once, then always offline.** The tag is the hash of the list, so a changed list is a new
   image.

## The files

Linux x86_64, CPython 3.12; sizes in bytes; SHA-256 from PyPI.

| Package | Version | Licence | Wheel | Size | SHA-256 |
|---|---|---|---|---|---|
| numpy | 2.5.3 | BSD-3-Clause (and bundled permissive) | `numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` | 16,717,410 | `b7e18c623bb5c95acb3b3328861272816ba199fb531921c5d6d0b675f1fde9e3` |
| pandas | 3.1.2 | BSD-3-Clause | `pandas-3.1.2-cp312-cp312-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl` | 12,029,019 | `fd9db4e343bdea7949c1daa8c532839ebf3ab00176b435b51cd8528af1e3d045` |
| matplotlib | 3.11.2 | matplotlib (PSF-based, permissive) | `matplotlib-3.11.2-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` | 9,860,353 | `df4f7784aca81a94f254c0a2767d592ee25f407e488f5fa7203e51093fb6ca27` |
| python-dateutil | 2.9.0.post0 | BSD-3-Clause | `python_dateutil-2.9.0.post0-py2.py3-none-any.whl` | 229,892 | `a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427` |
| pytz | 2026.4 | MIT | `pytz-2026.4-py2.py3-none-any.whl` | 506,747 | `9d514388fbc89ca0833203464272ac485b8828568ab73532f5020f17e892a0ff` |
| tzdata | 2026.4 | Apache-2.0 | `tzdata-2026.4-py2.py3-none-any.whl` | 347,494 | `c2169a8b0a7a5e9674da5a135ccdfb2b3e671b333ed9fed17b41f73c34476e81` |
| six | 1.17.0 | MIT | `six-1.17.0-py2.py3-none-any.whl` | 11,050 | `4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274` |
| contourpy | 1.4.0 | BSD-3-Clause | `contourpy-1.4.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` | 383,243 | `875f42444c9cf48d56f724f2637e60d0f73b3b12c9041e1484580a233edf9591` |
| cycler | 0.12.1 | BSD-3-Clause | `cycler-0.12.1-py3-none-any.whl` | 8,321 | `85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30` |
| fonttools | 4.66.0 | MIT | `fonttools-4.66.0-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` | 5,396,689 | `aea0cc5609a5f2a2500f91bd6e1989fdd22da0f225be00dc1c4cec775838a7d0` |
| kiwisolver | 1.5.1 | BSD-3-Clause | `kiwisolver-1.5.1-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` | 1,477,929 | `34633ecf50d16187ab8e5528b7a2530f2feb4e23f300db4672538b51cfc5cd38` |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause | `packaging-26.3-py3-none-any.whl` | 129,956 | `d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c` |
| pillow | 12.0.0 | MIT-CMU | `pillow-12.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` | 7,040,201 | `b87843e225e74576437fd5b6a4c2205d422754f84a06942cfaf1dc32243e45a8` |
| pyparsing | 3.3.3 | MIT | `pyparsing-3.3.3-py3-none-any.whl` | 126,420 | `ece8c00a69cf01b45d0b1dedabb469c90d8caf996d4fda40f147627a122849a4` |

**Total:** 14 files, 54,264,724 bytes (about 54 MB).

The numpy, python-dateutil, pytz, tzdata, six, fonttools, packaging and pillow versions are the same
as in vesper's own `.venv`; the others are the newest releases.

## What the owner approves

1. These 14 files, fetched as above.
2. Building the analysis image from them (Docker Desktop running; about one minute, offline).
