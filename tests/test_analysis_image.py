"""The analysis image (top-tier D2): pandas, numpy and matplotlib in the Docker sandbox.

The wheels are exactly the owner's approved list (documents/d2-download-batch.md, 2026-12-03),
fetched through vesper's pinned path and installed with the network off. No Docker is run here.
"""

import pytest

from vesper.safety.sandbox import analysis

APPROVED = {  # package: (version, size, sha256) from the approved list
    "numpy": ("2.5.3", 16_717_410,
              "b7e18c623bb5c95acb3b3328861272816ba199fb531921c5d6d0b675f1fde9e3"),
    "pandas": ("3.1.2", 12_029_019,
               "fd9db4e343bdea7949c1daa8c532839ebf3ab00176b435b51cd8528af1e3d045"),
    "matplotlib": ("3.11.2", 9_860_353,
                   "df4f7784aca81a94f254c0a2767d592ee25f407e488f5fa7203e51093fb6ca27"),
    "python-dateutil": ("2.9.0.post0", 229_892,
                        "a8b2bc7bffae282281c8140a97d3aa9c14da0b136dfe83f850eea9a5f7470427"),
    "pytz": ("2026.4", 506_747, "9d514388fbc89ca0833203464272ac485b8828568ab73532f5020f17e892a0ff"),
    "tzdata": ("2026.4", 347_494,
               "c2169a8b0a7a5e9674da5a135ccdfb2b3e671b333ed9fed17b41f73c34476e81"),
    "six": ("1.17.0", 11_050, "4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274"),
    "contourpy": ("1.4.0", 383_243,
                  "875f42444c9cf48d56f724f2637e60d0f73b3b12c9041e1484580a233edf9591"),
    "cycler": ("0.12.1", 8_321, "85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30"),
    "fonttools": ("4.66.0", 5_396_689,
                  "aea0cc5609a5f2a2500f91bd6e1989fdd22da0f225be00dc1c4cec775838a7d0"),
    "kiwisolver": ("1.5.1", 1_477_929,
                   "34633ecf50d16187ab8e5528b7a2530f2feb4e23f300db4672538b51cfc5cd38"),
    "packaging": ("26.3", 129_956,
                  "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c"),
    "pillow": ("12.0.0", 7_040_201,
               "b87843e225e74576437fd5b6a4c2205d422754f84a06942cfaf1dc32243e45a8"),
    "pyparsing": ("3.3.3", 126_420,
                  "ece8c00a69cf01b45d0b1dedabb469c90d8caf996d4fda40f147627a122849a4"),
}  # fmt: skip


def test_the_wheels_are_exactly_the_approved_list():
    by_name = {wheel.package: wheel for wheel in analysis.WHEELS}
    assert set(by_name) == set(APPROVED)
    for name, (version, size, digest) in APPROVED.items():
        wheel = by_name[name]
        assert f"-{version}-" in wheel.filename and wheel.filename.endswith(".whl")
        assert (wheel.size, wheel.sha256) == (size, digest)
        assert wheel.url.startswith("https://files.pythonhosted.org/packages/")
        assert wheel.url.endswith("/" + wheel.filename)
        assert "manylinux" in wheel.filename or "-none-any" in wheel.filename
    assert sum(w.size for w in analysis.WHEELS) == 54_264_724


def test_the_pins_go_through_vespers_own_checked_path():
    pins = analysis.pins()
    assert len(pins) == len(APPROVED)
    assert all(p.relative.startswith("sandbox-wheels/") and not p.git_blob for p in pins)
    assert {p.digest for p in pins} == {d for _, _, d in APPROVED.values()}


def test_the_image_installs_only_from_those_files_with_no_network():
    recipe = analysis.dockerfile()
    assert "pip install --no-index" in recipe and "--find-links" in recipe
    assert "MPLBACKEND=Agg" in recipe
    assert "http" not in recipe.lower()  # nothing fetched inside Docker
    assert analysis.BUILD_FLAGS[:2] == ["--network", "none"]


def test_the_tag_follows_the_list():
    tag = analysis.image_tag()
    assert tag.startswith("vesper-analysis:") and len(tag.split(":")[1]) == 12
    assert analysis.image_tag(analysis.WHEELS[:-1]) != tag


def test_a_missing_wheel_is_said_with_the_command_that_fetches_it(monkeypatch, tmp_path):
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    found = analysis.problems()
    assert found and all("vesper analysis setup" in line for line in found)


def test_without_the_wheels_nothing_is_built(monkeypatch, tmp_path):
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    with pytest.raises(analysis.AnalysisImageError, match="vesper analysis setup"):
        analysis.build(backend=object())
