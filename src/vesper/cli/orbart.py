"""The orb in the corner, drawn with numpy and Pillow (2026-10-19, decision 15 of
documents/ui-frontend-decision.md; the owner's pick, version 1: the galaxy glass with the four
dots). The same picture as the page's ``static/orb.js`` at the corner's size: a glass sphere
with a violet galaxy turning in a window at its heart, a tilted ring of light in front of its
lower half, and the four dots in the window saying what vesper is doing. At this size the
constellations, seams and dials are too small to see and are left out, as on the page.

What never changes is drawn once (``OrbArt``): the glow's shape, the glass for each state, the
ring's bands, the dots' shadow and the galaxy at ``TURNS`` angles of one turn. A frame then only
picks the galaxy's angle, places the ring's particles, the dots and any sweep or pulse, and adds
them up, in planar arrays (colour planes and an alpha plane, each contiguous), so the corner stays
within decision 15's budget (about 0.2% of a core idle, at most 2% while it moves). A still state
is drawn once and kept. Pure: no window and no Tk (``cli/indicator.OrbWindow`` shows it).
"""

import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

TAU = math.tau
COSI = 0.28  # the ring is seen nearly edge on, as in the picture
ROLL = -0.3  # and its right side is raised
TURNS = 64  # the galaxy is drawn at this many angles of one turn
SCALE = 1.45  # the picture is this much wider than the sphere: the ring reaches out
# Each state's look, as static/orb.js's ORB_LOOK: the glow's colour and strength, how much of the
# galaxy shows and how fast it turns, the ring's brightness and speed, the dots.
LOOK: dict[str, dict[str, Any]] = {
    "ready": {"glow": (143, 134, 255), "glowA": 0.1, "galaxyA": 0.7, "spin": 0.0, "ringA": 0.55,
              "ringSpeed": 0.0, "dotsA": 0.6, "still": True},
    "standby": {"glow": (169, 139, 255), "glowA": 0.14, "galaxyA": 0.8, "spin": 0.06,
                "ringA": 0.7, "ringSpeed": 0.22, "breathe": True, "dotsA": 0.72},
    "loading": {"glow": (95, 240, 230), "glowA": 0.2, "galaxyA": 0.8, "spin": 0.1, "ringA": 0.75,
                "ringSpeed": 0.4, "sweep": True, "dotsA": 0.85},
    "listening": {"glow": (95, 240, 230), "glowA": 0.2, "galaxyA": 0.9, "spin": 0.12,
                  "ringA": 0.85, "ringSpeed": 0.5, "level": "in", "dotsA": 0.96},
    "working": {"glow": (143, 184, 255), "glowA": 0.24, "galaxyA": 1.0, "spin": 1.1, "ringA": 0.9,
                "ringSpeed": 1.9, "wave": True, "dotsA": 0.96},
    "speaking": {"glow": (255, 194, 122), "glowA": 0.2, "galaxyA": 0.95, "spin": 0.2,
                 "ringA": 0.9, "ringSpeed": 0.8, "level": "out", "dotsA": 0.96},
    "question": {"glow": (255, 122, 122), "glowA": 0.3, "galaxyA": 0.7, "spin": 0.06,
                 "ringA": 0.65, "ringSpeed": 0.2, "pulse": True, "rim": (255, 128, 128),
                 "ringTint": (255, 190, 190), "dotColor": (255, 226, 226), "dotsA": 0.96},
    "failed": {"glow": (255, 178, 122), "glowA": 0.2, "galaxyA": 0.42, "spin": 0.0, "ringA": 0.4,
               "ringSpeed": 0.0, "rim": (255, 178, 122), "ringTint": (255, 214, 180),
               "still": True, "dim": True, "dotColor": (255, 230, 204), "dotsA": 0.82},
}  # fmt: skip
STATES = tuple(LOOK)
WEIGHTS = {"in": (0.55, 1.0, 0.8, 0.62), "out": (0.78, 1.0, 1.0, 0.78)}


def still(state: str) -> bool:
    """Nothing moves in this state: one frame is drawn and kept."""
    return bool(LOOK[state].get("still"))


class _Rng:
    """The page's own generator (Park-Miller), so the corner's galaxy is the page's galaxy."""

    def __init__(self, seed: int) -> None:
        self.s = seed % 2147483647 or 2147483646

    def __call__(self) -> float:
        self.s = (self.s * 16807) % 2147483647
        return (self.s - 1) / 2147483646


def _rgb(colour: tuple[int, int, int]) -> np.ndarray:
    """A colour as three planes' worth of numbers: shape (3, 1, 1), to broadcast over a picture."""
    return (np.array(colour, dtype=np.float32) / 255).reshape(3, 1, 1)


def _ramp(t: np.ndarray, stops: tuple[tuple[float, tuple[float, ...]], ...]) -> np.ndarray:
    """A gradient's straight RGBA (0-1) at positions ``t``: shape (4, *t.shape)."""
    at = [s for s, _ in stops]
    planes = [np.interp(t, at, [c[k] for _, c in stops]) for k in range(4)]
    return np.stack(planes).astype(np.float32)


class _Picture:
    """Premultiplied colour planes (3, n, n) and an alpha plane (n, n), contiguous."""

    def __init__(self, n: int) -> None:
        self.rgb = np.zeros((3, n, n), np.float32)
        self.a = np.zeros((n, n), np.float32)

    def over(self, rgb: np.ndarray, a: np.ndarray, at: tuple[slice, slice] | None = None) -> None:
        """Premultiplied ``rgb``/``a`` over this picture (in ``at``, when given)."""
        target_rgb = self.rgb if at is None else self.rgb[:, at[0], at[1]]
        target_a = self.a if at is None else self.a[at]
        keep = 1 - a
        target_rgb *= keep
        target_rgb += rgb
        target_a *= keep
        target_a += a

    def straight_over(self, rgba: np.ndarray, clip: np.ndarray | None = None) -> None:
        """A straight-alpha layer (4, n, n) over this picture; ``clip`` (0-1) masks it."""
        a = rgba[3] if clip is None else rgba[3] * clip
        self.over(rgba[:3] * a, a)


class OrbArt:
    """The orb, ``size`` device pixels across its sphere. ``frame(state, t, dt, level)`` gives the
    picture as premultiplied BGRA bytes, ``side`` pixels square, top row first."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.R = R = size / 2
        self.side = n = int(math.ceil(size * SCALE))
        self.c = c = n / 2
        self.lens = (c + R * 0.04, c - R * 0.04)
        ys, xs = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
        self.xs, self.ys = xs, ys
        self.d = np.hypot(xs - c, ys - c)
        self.angle = np.arctan2(ys - c, xs - c)  # y down, as the canvas measures its arcs
        self.inside = np.clip(R - self.d + 0.5, 0, 1).astype(np.float32)
        # The glow: the canvas's gradient from 0.8 R (full) to 1.6 R (none), filled to 1.6 R.
        self.glow = np.where(self.d <= R * 1.6, 1 - np.clip((self.d - R * 0.8) / (R * 0.8), 0, 1),
                             0).astype(np.float32)  # fmt: skip
        self._galaxy = self._galaxies()
        self._parts = self._ring_parts()
        self._bands: dict[tuple[str, bool], tuple[np.ndarray, np.ndarray]] = {}
        self._glass: dict[str, tuple[_Picture, _Picture]] = {}
        self._folded: dict[str, dict[str, np.ndarray]] = {}
        self._still: dict[tuple[str, float, float, float], tuple[np.ndarray, np.ndarray]] = {}
        self._shadow = self._dot_shadow()
        self._kept: dict[str, bytes] = {}
        # What moves is drawn again on each frame, the rest kept: the galaxy's window (the
        # galaxy and the dots, however tall a voice makes them), and the pixels by distance
        # from the middle, for a sweep or a pulse.
        d = max(2.4, R * 0.2)
        total = 4 * d + 3 * d * 0.62
        size = round(R * 1.1)
        gx, gy = round(self.lens[0] - size / 2), round(self.lens[1] - size / 2)
        top = min(gy, int(self.lens[1] - d * 1.65 - d * 1.2 - d))
        bottom = max(gy + size, int(self.lens[1] + d * 1.65 + d) + 2)
        left = min(gx, int(self.lens[0] - total / 2 - 1))
        right = max(gx + size, int(self.lens[0] + total / 2) + 2)
        self._box = (slice(max(0, top), min(n, bottom)), slice(max(0, left), min(n, right)))
        self._window: tuple[Any, Any] = (None, None)  # the galaxy's window as last drawn
        self._d_flat = self.d.ravel()
        self._d_order = np.argsort(self._d_flat)
        self._d_sorted = self._d_flat[self._d_order]
        self._angle_flat = self.angle.ravel()
        self._cos, self._sin = math.cos(ROLL), math.sin(ROLL)
        self.spin = 0.0
        self.phase = 0.0
        self.lv = 0.0
        self.lvs = [0.0, 0.0, 0.0, 0.0]

    # ------------------------------------------------------------ drawn once
    def _galaxies(self) -> list[np.ndarray]:
        """The galaxy (a two-armed spiral of points round a bright core) at every angle of one
        turn, as light: planes (3, s, s). Drawn at 3x, turned and scaled down."""
        rnd = _Rng(1234567)
        px = max(24, round(self.R * 1.1 * 3))
        R = px / 2
        ys, xs = np.mgrid[0:px, 0:px].astype(np.float32) + 0.5
        t = np.clip(np.hypot(xs - R, ys - R) / R, 0, 1)
        core = _ramp(t, ((0, (1, 248 / 255, 1, 1)), (0.07, (246 / 255, 200 / 255, 1, 0.95)),
                         (0.22, (186 / 255, 120 / 255, 1, 0.55)),
                         (0.5, (110 / 255, 90 / 255, 240 / 255, 0.2)),
                         (1, (70 / 255, 70 / 255, 210 / 255, 0))))  # fmt: skip
        art = np.ascontiguousarray((core[:3] * core[3]).transpose(1, 2, 0))
        count = min(6000, round(px * px / 30))
        dot = max(1.0, px / 220)
        palette = np.array(((186, 128, 255), (120, 160, 255), (255, 156, 232), (255, 255, 255)),
                           np.float32) / 255  # fmt: skip
        for i in range(count):
            u = rnd() ** 0.7
            r = R * (0.04 + 0.94 * u)
            th = math.log(r / (0.04 * R)) / 0.36 + (i % 2) * math.pi + (rnd() - 0.5) * 0.55
            off = (rnd() - 0.5) * R * (0.03 + 0.16 * u)
            x = math.cos(th) * r - math.sin(th) * off + R
            y = math.sin(th) * r + math.cos(th) * off + R
            p = rnd()
            colour = palette[0 if p < 0.45 else 1 if p < 0.78 else 2 if p < 0.92 else 3]
            a = (0.25 + rnd() * 0.65) * (1 - u * 0.5)
            s = dot * 2.2 if rnd() < 0.05 else dot
            x0, y0 = int(x - s / 2), int(y - s / 2)
            x1, y1 = max(x0 + 1, int(x + s / 2)), max(y0 + 1, int(y + s / 2))
            if 0 <= x0 < px and 0 <= y0 < px:
                art[y0:y1, x0:x1] += colour * a  # light adds up ("lighter")
        image = Image.fromarray((np.clip(art, 0, 1) * 255).astype(np.uint8), "RGB")
        out = round(self.R * 1.1)
        frames = []
        for k in range(TURNS):
            turned = image.rotate(-math.degrees(k * TAU / TURNS), resample=Image.BICUBIC)
            small = np.asarray(turned.resize((out, out), Image.LANCZOS), np.float32) / 255
            frames.append(np.ascontiguousarray(small.transpose(2, 0, 1)))
        return frames

    def _ring_parts(self) -> dict[str, np.ndarray]:
        """The ring's 70 particles in two lanes, as the page's ring at this size."""
        rnd = _Rng(97531 + round(self.R * 10))
        R = self.R
        inner, outer = 1.1 * R, 1.34 * R
        rows = []
        for _ in range(70):
            lane = rnd()
            u = 0.1 + 0.28 * rnd() if lane < 0.42 else 0.5 + 0.32 * rnd() if lane < 0.84 else rnd()
            r = inner + (outer - inner) * u
            pick = rnd()
            colour = ((255, 246, 240) if pick < 0.5 else (214, 198, 255) if pick < 0.74
                      else (255, 212, 160) if pick < 0.9 else (150, 238, 235))  # fmt: skip
            rows.append((r, rnd() * TAU, 0.85 / (r / R) ** 1.5, *colour, 0.3 + rnd() * 0.65))
            rnd()  # the page's particle size: one device pixel here
        table = np.array(rows, dtype=np.float32)
        self._lanes = (inner, outer)
        return {"r": table[:, 0], "phi": table[:, 1], "speed": table[:, 2],
                "colour": table[:, 3:6] / 255, "a": table[:, 6]}  # fmt: skip

    def _ring_bands(self, state: str, front: bool) -> tuple[np.ndarray, np.ndarray]:
        """The ring's two bands and its faint sheet as light (3, n, n) and its alpha (n, n)."""
        key = (state, front)
        if key in self._bands:
            return self._bands[key]
        look = LOOK[state]
        n, c = self.side, self.c
        light = np.zeros((n * 2, n * 2, 3), np.float32)  # drawn at 2x, then halved
        cos_r, sin_r = math.cos(ROLL), math.sin(ROLL)
        a0, a1 = (0.0, math.pi) if front else (math.pi, TAU)

        def stroke(r: float, width: float, colour: tuple[int, int, int], alpha: float) -> None:
            points = []
            for k in range(49):
                a = a0 + (a1 - a0) * k / 48
                x, y = math.cos(a) * r, math.sin(a) * r * COSI
                points.append(((c + x * cos_r - y * sin_r) * 2, (c + x * sin_r + y * cos_r) * 2))
            layer = Image.new("RGB", (n * 2, n * 2))
            ImageDraw.Draw(layer).line(points, fill=tuple(round(v * min(1, alpha)) for v in colour),
                                       width=max(1, round(width * 2)), joint="curve")  # fmt: skip
            light[...] += np.asarray(layer, np.float32) / 255  # light adds up

        inner, outer = self._lanes
        tint = look.get("ringTint")
        stroke((inner + outer) / 2, (outer - inner) * 0.95, tint or (200, 190, 255), 0.07)
        for k, u in enumerate((0.25, 0.7)):
            r = inner + (outer - inner) * u
            width = max(0.6, self.R * 0.03 * (1.8 if k == 1 else 1))
            colour = tint or ((255, 236, 240), (214, 198, 255))[k]
            stroke(r, width * 4, colour, (0.22 + 0.1 * k) * 0.3)
            stroke(r, width, colour, (0.22 + 0.1 * k) * 1.5)
        small = light.reshape(n, 2, n, 2, 3).mean(axis=(1, 3))
        rgb = np.ascontiguousarray(np.clip(small, 0, 1).transpose(2, 0, 1))
        bands = (rgb, rgb.max(axis=0))
        self._bands[key] = bands
        return bands

    def _glass_layers(self, state: str) -> tuple[_Picture, _Picture]:
        """(under, over): the glass beneath the galaxy and its light above it, premultiplied, for
        this state's rim and dimness."""
        if state in self._glass:
            return self._glass[state]
        look = LOOK[state]
        n, c, R = self.side, self.c, self.R
        xs, ys, inside = self.xs, self.ys, self.inside
        under = _Picture(n)
        t = np.clip((np.hypot(xs - (c - R * 0.3), ys - (c - R * 0.35)) - R * 0.05) / R, 0, 1)
        under.straight_over(_ramp(t, ((0, (0x3B / 255, 0x2C / 255, 0x92 / 255, 1)),
                                      (0.45, (0x1E / 255, 0x1F / 255, 0x66 / 255, 1)),
                                      (0.8, (0x10 / 255, 0x13 / 255, 0x44 / 255, 1)),
                                      (1, (8 / 255, 10 / 255, 36 / 255, 1)))), inside)  # fmt: skip
        dim = 0.55 if look.get("dim") else 1.0
        clouds = ((-0.35, 0.25, 0.75, (130, 95, 255), 0.42),
                  (0.3, -0.25, 0.7, (70, 115, 255), 0.44),
                  (-0.1, -0.5, 0.5, (60, 210, 235), 0.24),
                  (0.45, 0.45, 0.55, (215, 110, 255), 0.3),
                  (-0.62, -0.1, 0.45, (90, 175, 255), 0.26),
                  (0.1, 0.2, 0.35, (255, 140, 220), 0.12))  # fmt: skip
        for x, y, r, colour, a in clouds:
            near = np.hypot(xs - (c + x * R), ys - (c + y * R)) / (r * R)
            fade = (1 - np.clip(near, 0, 1)) * a * dim
            under.over(_rgb(colour) * (fade * inside), fade * inside)
        rnd = _Rng(424242)
        star = _rgb((225, 238, 255))[:, 0, 0]
        for _ in range(30):  # pin-point stars
            r = R * 0.96 * math.sqrt(rnd())
            a = rnd() * TAU
            alpha = (0.25 + rnd() * 0.65) * dim
            rnd()
            x, y = int(c + math.cos(a) * r), int(c + math.sin(a) * r)
            if 0 <= x < n and 0 <= y < n and inside[y, x] > 0.5:
                under.rgb[:, y, x] = np.minimum(1, under.rgb[:, y, x] + star * alpha)
        over = _Picture(n)

        def shade(colour: tuple[int, int, int], alpha: np.ndarray) -> None:
            over.over(_rgb(colour) * (alpha * inside), alpha * inside)

        from_middle = np.hypot(xs - (c - R * 0.12), ys - (c - R * 0.12))
        shade((3, 5, 18), 0.55 * np.clip((from_middle - R * 0.5) / (R * 0.5), 0, 1))  # vignette
        hx, hy = xs - (c - R * 0.38), ys - (c - R * 0.46)
        u = hx * math.cos(0.6) - hy * math.sin(0.6)
        v = (hx * math.sin(0.6) + hy * math.cos(0.6)) / 0.5
        shade((255, 255, 255), 0.45 * (1 - np.clip(np.hypot(u, v) / (R * 0.55), 0, 1)))  # highlight
        shade((120, 235, 255), 0.14 * (1 - np.clip(np.hypot(xs - (c + R * 0.4), ys - (c + R * 0.55))
                                                    / (R * 0.75), 0, 1)))  # fmt: skip
        shade((150, 225, 255), 0.3 * np.clip((self.d - R * 0.78) / (R * 0.22), 0, 1))  # the edge
        image = Image.new("RGBA", (n * 2, n * 2), (0, 0, 0, 0))  # the crescent and the rim, at 2x
        draw = ImageDraw.Draw(image, "RGBA")

        def box(r: float) -> list[float]:
            return [(c - r) * 2, (c - r) * 2, (c + r) * 2, (c + r) * 2]

        for k in range(3):
            draw.arc(box(R * (0.9 - k * 0.012)), 180 * 1.08, 180 * 1.52,
                     fill=(235, 250, 255, round(255 * (0.32 - k * 0.09))),
                     width=max(1, round(R * (0.025 + k * 0.03) * 2)))  # fmt: skip
        width = max(1.0, R * 0.055)
        rim = look.get("rim")
        if rim:
            draw.ellipse(box(R - width / 2), outline=(*rim, round(255 * 0.9)),
                         width=max(1, round(width * 2)))  # fmt: skip
        else:  # iridescent: teal, violet, pink and gold round the edge
            stops = ((0, (130, 240, 255, 0.9)), (0.3, (196, 150, 255, 0.6)),
                     (0.55, (255, 170, 225, 0.45)), (0.8, (255, 226, 180, 0.55)),
                     (1, (130, 240, 255, 0.9)))  # fmt: skip
            for k in range(72):
                f = k / 72
                index = next(i for i in range(4) if stops[i + 1][0] >= f)
                (f0, c0), (f1, c1) = stops[index], stops[index + 1]
                m = (f - f0) / (f1 - f0)
                colour = tuple(round(c0[i] + (c1[i] - c0[i]) * m) for i in range(3))
                start = math.degrees(-0.9 + f * TAU)
                draw.arc(box(R - width / 2), start, start + 5.8,
                         fill=(*colour, round(255 * (c0[3] + (c1[3] - c0[3]) * m))),
                         width=max(1, round(width * 2)))  # fmt: skip
        lines = np.asarray(image.resize((n, n), Image.BOX), np.float32) / 255
        over.straight_over(np.ascontiguousarray(lines.transpose(2, 0, 1)))
        self._glass[state] = (under, over)
        return under, over

    def _dot_shadow(self) -> tuple[np.ndarray, np.ndarray]:
        """The soft dark behind the four dots (static: the dots sit in the galaxy's window)."""
        d = max(2.4, self.R * 0.2)
        total = 4 * d + 3 * d * 0.62
        x0, y0 = self.lens
        a = 0.5 * (1 - np.clip(np.hypot(self.xs - x0, self.ys - y0) / (total * 0.8), 0, 1))
        return _rgb((6, 6, 24)) * a, a.astype(np.float32)

    # ------------------------------------------------------------ one frame
    def frame(self, state: str, t: float, dt: float, level: float | None = None) -> bytes:
        """The picture now. ``level`` (0-1) is the voice it moves with, when one is heard; none
        while speaking means a voice vesper cannot measure: it pulses steadily."""
        look = LOOK[state]
        if look.get("still"):
            kept = self._kept.get(state)
            if kept is None:
                self.lv, self.lvs = 0.0, [0.0] * 4
                kept = self._kept[state] = self._draw(state, look, 0.0, 0.0)
            return kept
        if look.get("level"):
            target = level if level is not None else 0.0
            if look["level"] == "out" and level is None:
                target = 0.45 + 0.3 * math.sin(t * 5.2)
            self.lv += (target - self.lv) * 0.45
            for i, weight in enumerate(WEIGHTS[look["level"]]):
                jitter = 1.0 if look["level"] == "out" else 0.65 + 0.7 * (
                    (math.sin((int(t * 12) + i * 7.1) * 12.9898) * 43758.5453) % 1)  # fmt: skip
                self.lvs[i] += (min(1.0, self.lv * weight * jitter) - self.lvs[i]) * 0.55
        else:
            self.lv, self.lvs = 0.0, [0.0] * 4
        self.spin += dt * look["spin"] * (1 + self.lv if look.get("level") == "out" else 1)
        self.phase += dt * look["ringSpeed"] * (1 + (1.4 * self.lv if look.get("level") else 0))
        return self._draw(state, look, t, self.lv)

    def _layers(self, state: str) -> dict[str, np.ndarray]:
        """What a frame of this state adds up, folded once, as planes (4, n, n): the glow and the
        ring's far side as they show round the glass (``glow``, ``back``), the glass itself with
        the dots' shadow (``glass``), the ring's near side (``front``), and how much of the galaxy
        the glass's light lets through (``through``, n x n)."""
        if state in self._folded:
            return self._folded[state]
        under, over = self._glass_layers(state)
        shadow_rgb, shadow_a = self._shadow
        through = (1 - over.a) * (1 - shadow_a)  # what lies under the glass's light shows this much
        behind = (1 - under.a) * through  # and what lies behind the glass, this much

        def planes(rgb: np.ndarray, a: np.ndarray) -> np.ndarray:
            return np.ascontiguousarray(np.concatenate([rgb, a[None]]), dtype=np.float32)

        back_rgb, back_a = self._ring_bands(state, False)
        front_rgb, front_a = self._ring_bands(state, True)
        layers = {
            "glow": planes(_rgb(LOOK[state]["glow"]) * self.glow * behind, self.glow * behind),
            "back": planes(back_rgb * behind, back_a * behind),
            "glass": planes((under.rgb * (1 - over.a) + over.rgb) * (1 - shadow_a) + shadow_rgb,
                            (under.a * (1 - over.a) + over.a) * (1 - shadow_a) + shadow_a),
            "front": planes(front_rgb, front_a),
            "through": (through * self.inside).astype(np.float32),
        }  # fmt: skip
        self._folded[state] = layers
        return layers

    def _still_part(self, state: str, glow: float, back: float,
                    front: float) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
        """Everything of a frame that does not move, for these strengths, as float planes and
        as the finished picture (kept: a level is rounded to sixteenths and a breath to twelfths,
        so a state has at most 17 of these). The ring's near side is light, added: it can go in
        before the galaxy, whose light adds too."""
        key = (state, glow, back, front)
        kept = self._still.get(key)
        if kept is None:
            layers = self._layers(state)
            planes = layers["glow"] * glow + layers["back"] * back + layers["glass"]
            planes += layers["front"] * front
            kept = (planes, _bgra(planes))
            if len(self._still) >= 48:
                self._still.pop(next(iter(self._still)))
            self._still[key] = kept
        return kept

    def _draw(self, state: str, look: dict[str, Any], t: float, lvl: float) -> bytes:
        """A frame: the finished still picture, with only what moves drawn again on it: the
        galaxy's window (the galaxy and the dots), the ring's particles, a sweep or a pulse."""
        breath = 0.0
        if look.get("breathe"):
            breath = round((0.5 + 0.5 * math.sin(t * TAU / 3.6)) * 12) / 12
        level = round(lvl * 16) / 16 if look.get("level") else 0.0
        glow = look["glowA"] + 0.3 * level + 0.12 * breath
        bright = look["ringA"] * (1 + 0.75 * level + 0.3 * breath)
        planes, picture = self._still_part(state, glow, min(1.5, bright * 0.85),
                                           min(1.5, bright * 1.15))  # fmt: skip
        out = picture.copy()
        rows, cols = self._box
        dots = self._dot_spans(look, t)
        turn = int((self.spin % TAU) / TAU * TURNS) % TURNS
        alpha = min(1.0, look["galaxyA"] * (0.8 + 0.4 * lvl if look.get("level") == "out" else 1))
        drawn = (
            state,
            glow,
            bright,
            turn,
            round(alpha, 3),
            tuple(round(v, 2) for v in dots[0] + dots[1]),
        )
        if self._window[0] != drawn:  # the galaxy turned a step or the dots moved: draw it again
            window = planes[:, rows, cols].copy()
            origin = (rows.start, cols.start)
            self._galaxy_into(window, origin, turn, alpha, self._layers(state)["through"])
            self._dots(window, origin, look, dots)
            self._window = (drawn, _bgra(window))
        out[rows, cols] = self._window[1]
        self._particles(out, bright, look)
        if look.get("sweep"):  # the microphone starting: a light sweeps round the rim
            self._arc(out, self.R * 0.97, max(1.5, self.R * 0.07), (140, 245, 240), 0.95,
                      (t * TAU) / 1.1, 1.3)  # fmt: skip
        if look.get("pulse"):  # a question waiting: a red ring goes out from the rim
            p = (t % 1.3) / 1.3
            self._arc(out, self.R * (1.03 + 0.42 * p), max(1.5, self.R * 0.06), (255, 120, 120),
                      0.9 * (1 - p))  # fmt: skip
        return out.tobytes()

    def _galaxy_into(self, window: np.ndarray, origin: tuple[int, int], turn: int, alpha: float,
                     through: np.ndarray) -> None:  # fmt: skip
        """The galaxy's light at its angle now, in the window, as much as the glass lets through."""
        galaxy = self._galaxy[turn]
        size = galaxy.shape[1]
        x0, y0 = round(self.lens[0] - size / 2), round(self.lens[1] - size / 2)
        top, left = y0 - origin[0], x0 - origin[1]
        window[:3, top : top + size, left : left + size] += galaxy * (
            alpha * through[y0 : y0 + size, x0 : x0 + size])  # fmt: skip

    def _dot_spans(self, look: dict[str, Any], t: float) -> tuple[list[float], list[float]]:
        """Where each dot's middle line starts and ends now: still, stretched by a voice, or
        hopping while vesper works."""
        y0 = self.lens[1]
        d = max(2.4, self.R * 0.2)
        tops, bottoms = [], []
        for i in range(4):
            height, dy = d, 0.0
            if look.get("level"):
                height = d * (1 + 2.3 * self.lvs[i])
            if look.get("wave"):
                ph = (t / 1.15 - i * 0.1) % 1
                dy = -d * 1.2 * math.sin(math.pi * ph / 0.45) if ph < 0.45 else 0.0
            tops.append(y0 - height / 2 + dy + d / 2)
            bottoms.append(y0 + height / 2 + dy - d / 2)
        return tops, bottoms

    def _dots(self, window: np.ndarray, origin: tuple[int, int], look: dict[str, Any],
              spans: tuple[list[float], list[float]]) -> None:  # fmt: skip
        """The four dots in the window, in one pass over the box round them: capsules (their
        soft shadow is part of the glass's layer)."""
        x0 = self.lens[0]
        d = max(2.4, self.R * 0.2)
        gap = d * 0.62
        total = 4 * d + 3 * gap
        tops, bottoms = spans
        oy, ox = origin
        row0 = max(oy, int(min(tops) - d))
        row1 = min(oy + window.shape[1], int(max(bottoms) + d) + 2)
        col0 = max(ox, int(x0 - total / 2 - 1))
        col1 = min(ox + window.shape[2], int(x0 + total / 2) + 2)
        xs, ys = self.xs[row0:row1, col0:col1], self.ys[row0:row1, col0:col1]
        centres = (x0 - total / 2 + np.arange(4) * (d + gap) + d / 2)[:, None, None]
        nearest = np.clip(ys[None], np.array(tops)[:, None, None], np.array(bottoms)[:, None, None])
        cover = np.clip(d / 2 + 0.5 - np.hypot(xs[None] - centres, ys[None] - nearest), 0, 1)
        a = cover.max(axis=0) * look["dotsA"]  # the dots never overlap: the nearest one counts
        region = window[:, row0 - oy : row1 - oy, col0 - ox : col1 - ox]
        region *= 1 - a
        region[:3] += _rgb(look.get("dotColor", (247, 243, 255))) * a
        region[3] += a

    def _particles(self, out: np.ndarray, bright: float, look: dict[str, Any]) -> None:
        """The ring's particles where they are now, both sides in one pass: the far side only
        outside the glass, the near side over it; light, added to the picture's own pixels."""
        parts = self._parts
        phi = parts["phi"] + self.phase * parts["speed"]
        s, co = np.sin(phi), np.cos(phi)
        x, y = co * parts["r"], s * parts["r"] * COSI
        front = s >= 0
        keep = front | (x * x + y * y >= self.R * self.R)
        px = (self.c + x * self._cos - y * self._sin).astype(np.int32)
        py = (self.c + x * self._sin + y * self._cos).astype(np.int32)
        keep &= (px >= 0) & (px < self.side) & (py >= 0) & (py < self.side)
        strength = np.minimum(1.0, parts["a"] * np.where(front, bright * 1.15, bright * 0.85))[keep]
        tint = look.get("ringTint")
        colour = (np.broadcast_to(np.array(tint, np.float32)[::-1] / 255, (len(strength), 3))
                  if tint else parts["colour"][keep][:, ::-1])  # fmt: skip
        # Light adds up, saturating: colour (at most 1) times strength never passes the alpha
        # added beside it, so the pixel stays premultiplied. Two on one pixel: the last counts.
        light = np.concatenate([colour * strength[:, None], strength[:, None]], axis=1) * 255
        where = py[keep] * self.side + px[keep]
        pixels = out.reshape(-1, 4)
        pixels[where] = np.minimum(255, pixels[where] + light + 0.5).astype(np.uint8)

    def _arc(self, out: np.ndarray, r: float, width: float, colour: tuple[int, int, int],
             alpha: float, start: float = 0.0, sweep: float = TAU) -> None:  # fmt: skip
        """A ring of light over the picture, only on the pixels it covers (found by distance)."""
        lo = np.searchsorted(self._d_sorted, r - width / 2 - 1)
        hi = np.searchsorted(self._d_sorted, r + width / 2 + 1)
        where = self._d_order[lo:hi]
        a = np.clip(width / 2 + 0.5 - np.abs(self._d_flat[where] - r), 0, 1) * max(0.0, alpha)
        if sweep < TAU:
            a = a * (((self._angle_flat[where] - start) % TAU) <= sweep)
        where, a = where[a > 0], a[a > 0].astype(np.float32)[:, None]
        pixels = out.reshape(-1, 4)
        ink = np.array((*colour[::-1], 255), np.float32)  # blue, green, red, alpha: premultiplied
        pixels[where] = (pixels[where] * (1 - a) + ink * a + 0.5).astype(np.uint8)


def _bgra(planes: np.ndarray) -> np.ndarray:
    """Float planes (4, h, w), premultiplied RGBA, as a layered window takes them: (h, w, 4)
    bytes, blue, green, red, alpha, with colour never above alpha."""
    clipped = np.clip(planes, 0, 1)
    np.minimum(clipped[:3], clipped[3], out=clipped[:3])
    out = np.empty((*clipped.shape[1:], 4), np.uint8)
    for k, plane in enumerate((clipped[2], clipped[1], clipped[0], clipped[3])):
        out[..., k] = plane * 255 + 0.5
    return out
