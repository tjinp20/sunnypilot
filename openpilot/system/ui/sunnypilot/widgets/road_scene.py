"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

An empty road running to the horizon, at any time of day. The comma four's loading screen, home screen, screensaver
and end of drive screen are all this one place.

The loading screen runs before anything has been compiled, so this can only import what the stock spinner imports.
Everything that does not move is worked out once. The scene is drawn straight to the screen every frame: on this
renderer that is several times faster than drawing it once and showing the picture.
"""
import itertools
import math
import random
from dataclasses import dataclass, fields
from typing import Any

import raylib_nb as rl

RGB = tuple[float, float, float]

WHITE = (255, 255, 255)
ORANGE = (255, 122, 46)
GOLD = (255, 200, 110)
NIGHT_GROUND = (4, 3, 9)  # what the ground fades to at the bottom of the screen
MOONLIGHT = (150, 160, 220)
MOON = (232, 234, 246)

HORIZON = 0.60  # share of the screen height
SUN_RADIUS = 46
ROAD_HALF_WIDTH = 0.40  # at the bottom edge, share of the screen width
ROAD_EDGE = 0.93  # where the lines along the sides are, share of the road's half width
# the two rows of hills: (height, large waves, small waves, where the waves start, how far from the sun they are fully up)
HILLS = ((0.105, 0.040, 0.018, 0.6, 0.42), (0.060, 0.026, 0.014, 2.4, 0.34))
HILL_STEPS = 64
DASHES = 9

SHOOTING_STAR_SECONDS = 0.8

Star = tuple[rl.Vector2, float, float]  # position, radius, phase of the twinkle


def clamp01(value: float) -> float:
  return max(0.0, min(1.0, value))


def mix(a: RGB, b: RGB, t: float) -> RGB:
  t = clamp01(t)
  return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t


def color(rgb: RGB, alpha: float = 1.0) -> rl.Color:
  return rl.Color(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(255 * clamp01(alpha)))


def smooth(t: float) -> float:
  t = clamp01(t)
  return t * t * (3 - 2 * t)


def fill(points: list[rl.Vector2], tint: rl.Color) -> None:
  """A filled shape. raylib skips shapes whose points run clockwise, so they are turned around when needed."""
  area = sum(a.x * b.y - b.x * a.y for a, b in zip(points, points[1:] + points[:1], strict=True))
  rl.draw_triangle_fan(points if area < 0 else points[::-1], len(points), tint)


def ellipse(x: float, y: float, rx: float, ry: float, tint: rl.Color, turn: float = 0.0, steps: int = 20) -> None:
  c, s = math.cos(turn), math.sin(turn)
  points = []
  for i in range(steps):
    a = -2 * math.pi * i / steps  # this way round is the one raylib fills
    px, py = rx * math.cos(a), ry * math.sin(a)
    points.append(rl.Vector2(x + px * c - py * s, y + px * s + py * c))
  rl.draw_triangle_fan(points, len(points), tint)


def disc(x: float, y: float, radius: float, tint: rl.Color) -> None:
  """A circle with only as many corners as its size needs. raylib gives even the smallest one 36."""
  rl.draw_ring(rl.Vector2(x, y), 0, radius, 0, 360, max(6, min(20, int(5 + radius * 0.7))), tint)


def star_field(w: float, h: float, count: int) -> list[Star]:
  rng = random.Random(4)
  return [(rl.Vector2(rng.random() * w, rng.random() * 0.5 * h), 0.8 + rng.random() * 0.8, rng.random() * 6.28) for _ in range(count)]


def star_strength(star: Star, t: float, strength: float) -> float:
  """How bright it is right now, 0 when it does not show."""
  alpha = strength * (0.55 + 0.45 * math.sin(t * 2.2 + star[2]))
  return clamp01(alpha) if alpha > 0.02 else 0.0


def draw_stars(stars: list[Star], t: float, strength: float, steady: float | None = None) -> None:
  """With steady they do not twinkle, and all have that strength."""
  for star in stars:
    alpha = star_strength(star, t, strength) if steady is None else steady
    if alpha > 0:
      rl.draw_circle_v(star[0], star[1], color(WHITE, alpha))


def hill_strips(w: float, h: float, cx: float) -> list[list[rl.Vector2]]:
  """The far row, then the near row."""
  horizon = h * HORIZON
  rows = []
  for base, big, small, turn, opening in HILLS:
    strip = []
    for i in range(HILL_STEPS + 1):
      x = i * w / HILL_STEPS
      height = base + big * math.sin(i * 0.13 + turn) + small * math.sin(i * 0.31 + turn * 2)
      height *= smooth(abs(x - cx) / (w * opening))  # flat near the road, so the sun stays in view
      strip += [rl.Vector2(x, horizon - height * h * 1.45), rl.Vector2(x, horizon + 1)]
    rows.append(strip)
  return rows


def draw_dashes(cx: float, horizon: float, depth: float, tint: RGB, travel: float) -> None:
  """The dashes of the center line. travel is how many of them you have driven past."""
  phase = travel % 1.0
  for i in range(DASHES):
    near, far = max(0.55, i + 1 - phase), i + 1.45 - phase
    if far <= near:
      continue
    y1, y2 = horizon + depth * 0.62 / near, horizon + depth * 0.62 / far
    w1, w2 = 5.2 / near, 5.2 / far
    fill([rl.Vector2(cx - w1, y1), rl.Vector2(cx + w1, y1), rl.Vector2(cx + w2, y2), rl.Vector2(cx - w2, y2)], color(tint, 1.7 / near))


@dataclass(frozen=True)
class Look:
  """The colors of one moment of the day."""
  top: RGB       # sky, from the top
  low: RGB       # sky, at the horizon
  far: RGB       # the two rows of hills
  near: RGB
  ground: RGB
  road: RGB
  edge: RGB      # the lines along the road
  dash: RGB
  sun: RGB
  glow: RGB
  height: float  # of the sun: 0 is just below the horizon, 1 fully up
  shine: float   # strength of the glow around it
  stars: float


NIGHT = Look((5, 6, 18), (22, 14, 48), (15, 12, 34), (9, 8, 22), (8, 7, 18),
             (13, 12, 22), (70, 70, 92), (190, 190, 210), ORANGE, ORANGE, -0.5, 0.0, 1.0)
DAWN = Look((50, 22, 90), ORANGE, (104, 38, 74), (48, 18, 52), (40, 15, 40),
            (24, 14, 26), GOLD, (255, 232, 190), (255, 226, 160), ORANGE, 0.75, 0.6, 0.0)
DAY = Look((34, 96, 178), (168, 208, 236), (104, 142, 172), (62, 98, 104), (56, 84, 70),
           (58, 62, 72), (226, 230, 236), WHITE, (255, 250, 226), (255, 244, 200), 3.2, 0.55, 0.0)
SUNSET = Look((58, 26, 96), (255, 92, 58), (112, 36, 70), (52, 16, 48), (42, 13, 36),
              (25, 13, 24), (255, 168, 96), (255, 222, 184), (255, 186, 104), (255, 90, 50), 0.62, 0.6, 0.0)
DUSK = Look((16, 14, 46), (120, 48, 92), (44, 22, 58), (22, 13, 36), (18, 10, 28),
            (17, 13, 24), (130, 104, 130), (214, 204, 216), (255, 120, 70), (220, 70, 80), 0.0, 0.25, 0.45)

# a day in the scene's own hours, with the sun up from about 6 to 19. The home screen's sky_look() turns the real time into these
SUNRISE_HOUR, SUNSET_HOUR, NIGHT_HOUR = 6.6, 18.4, 20.8
DAY_PLAN = ((0.0, NIGHT), (5.0, NIGHT), (SUNRISE_HOUR, DAWN), (9.0, DAY), (16.0, DAY), (SUNSET_HOUR, SUNSET), (19.5, DUSK), (NIGHT_HOUR, NIGHT), (24.0, NIGHT))


def blend(a: Look, b: Look, t: float) -> Look:
  t = clamp01(t)
  values: dict[str, Any] = {}
  for field in fields(Look):
    x, y = getattr(a, field.name), getattr(b, field.name)
    values[field.name] = mix(x, y, t) if isinstance(x, tuple) else x + (y - x) * t
  return Look(**values)


def look_at(hour: float) -> Look:
  hour %= 24
  for (start, a), (end, b) in itertools.pairwise(DAY_PLAN):
    if start <= hour <= end:
      return blend(a, b, smooth((hour - start) / (end - start)))
  return NIGHT


class RoadScene:
  STARS = 44

  def __init__(self, w: float, h: float, center: float = 0.5, half_width: float = ROAD_HALF_WIDTH):
    """center is where the road meets the horizon, half_width how wide it is at the bottom, both as a share of the width."""
    self.w, self.h = w, h
    self.cx, self.half = w * center, w * half_width
    self.stars = star_field(w, h, self.STARS)
    self._hills = hill_strips(w, h, self.cx)
    self._moon = self._crescent(w * 0.905, h * 0.19, radius=17, lean=-0.45)
    self._real_moon: tuple[float, list[rl.Vector2]] | None = None  # the phase, and the lit part of the moon at it

  @staticmethod
  def _crescent(x: float, y: float, radius: float, lean: float) -> list[rl.Vector2]:
    points = []
    for i in range(25):
      a = math.pi * (i / 24 - 0.5)
      for bulge in (0.45, 1.0):  # the edge of the shadow, then the bright edge
        px, py = -radius * bulge * math.cos(a), radius * math.sin(a)
        points.append(rl.Vector2(x + px * math.cos(lean) - py * math.sin(lean), y + px * math.sin(lean) + py * math.cos(lean)))
    return points

  @staticmethod
  def lit_part(x: float, y: float, radius: float, phase: float) -> list[rl.Vector2]:
    """The part of the moon the sun shines on, as seen from the northern half of the world."""
    strip = []
    for i in range(31):
      a = math.pi * (i / 30 - 0.5)
      rim = radius * math.cos(a)
      shadow = rim * math.cos(2 * math.pi * phase)
      right, left = (rim, shadow) if phase < 0.5 else (-shadow, -rim)
      strip += [rl.Vector2(x + right, y + radius * math.sin(a)), rl.Vector2(x + left, y + radius * math.sin(a))]
    return strip

  def draw(self, look: Look, t: float, travel: float, moon: bool = False, phase: float | None = None, steady: float | None = None) -> None:
    """t runs the twinkling. travel is how far down the road you are: hold it still and the road stands still.
    phase is the one of tonight's moon, 0 to 1 from new to new. Without it the moon is always the same crescent.
    steady is for a picture of the scene: all stars have that strength."""
    self._draw_sky(look, t, moon, phase, steady)
    self._draw_road(look, travel)

  def star_strengths(self, look: Look, t: float) -> list[float]:
    """How bright each star is right now."""
    return [star_strength(star, t, look.stars) if look.stars > 0.02 else 0.0 for star in self.stars]

  def _draw_moon(self, strength: float, phase: float | None) -> None:
    center = rl.Vector2(self.w * 0.905, self.h * 0.19)
    if phase is None:
      rl.draw_circle_gradient(center, 70, color(MOONLIGHT, 0.22 * strength), color(MOONLIGHT, 0))
      rl.draw_triangle_strip(self._moon, len(self._moon), color(MOON, strength))
      return
    if self._real_moon is None or abs(self._real_moon[0] - phase) > 0.002:
      self._real_moon = phase, self.lit_part(center.x, center.y, 17, phase)
    lit = 0.5 - 0.5 * math.cos(2 * math.pi * phase)
    rl.draw_circle_gradient(center, 70, color(MOONLIGHT, (0.08 + 0.20 * lit) * strength), color(MOONLIGHT, 0))
    rl.draw_circle_v(center, 17, color((26, 28, 50), strength))
    if lit > 0.004:
      rl.draw_triangle_strip(self._real_moon[1], len(self._real_moon[1]), color(MOON, strength))

  def _draw_sky(self, look: Look, t: float, moon: bool, phase: float | None, steady: float | None = None) -> None:
    w, horizon = self.w, self.h * HORIZON
    middle, split = mix(look.top, look.low, 0.42), int(horizon * 0.6)
    rl.draw_rectangle_gradient_v(0, 0, int(w), split, color(look.top), color(middle))
    rl.draw_rectangle_gradient_v(0, split, int(w), int(horizon) - split + 1, color(middle), color(look.low))
    if look.stars > 0.02:
      draw_stars(self.stars, t, look.stars, steady)
      moonlight = smooth((look.stars - 0.5) / 0.4) if moon else 0.0  # out once it is properly dark
      if moonlight > 0:
        self._draw_moon(moonlight, phase)

    if look.height > -0.45:
      sun = rl.Vector2(self.cx, horizon + SUN_RADIUS * (0.9 - look.height * 1.75))
      rl.draw_circle_gradient(sun, SUN_RADIUS * 4.2, color(look.glow, look.shine), color(look.glow, 0))
      rl.draw_circle_gradient(sun, SUN_RADIUS * 1.9, color(mix(look.glow, look.sun, 0.6), look.shine), color(look.glow, 0))
      rl.draw_circle_v(sun, SUN_RADIUS, color(look.sun))
    for strip, tint in zip(self._hills, (look.far, look.near), strict=True):
      rl.draw_triangle_strip(strip, len(strip), color(tint))

  def _draw_road(self, look: Look, travel: float) -> None:
    w, h, cx, horizon = self.w, self.h, self.cx, self.h * HORIZON
    depth, vanishing = h - horizon, rl.Vector2(cx, horizon)
    rl.draw_rectangle_gradient_v(0, int(horizon), int(w), int(depth) + 1, color(look.ground), color(mix(look.ground, NIGHT_GROUND, 0.75)))
    fill([vanishing, rl.Vector2(cx - self.half, h), rl.Vector2(cx + self.half, h)], color(look.road))
    if look.shine > 0.02:
      for spread in (0.62, 0.46, 0.30, 0.16):  # sunlight on the road
        fill([vanishing, rl.Vector2(cx - self.half * spread, h), rl.Vector2(cx + self.half * spread, h)], color(look.glow, 0.075 * look.shine))
    for side in (-1, 1):
      edge = cx + side * self.half * ROAD_EDGE
      fill([vanishing, rl.Vector2(edge - 3, h), rl.Vector2(edge + 3, h)], color(look.edge, 0.8))
    draw_dashes(cx, horizon, depth, look.dash, travel)

  def draw_shooting_star(self, since: float, shift: float = 0.0) -> None:
    """since is how long ago it started. shift moves it to the right, as a share of the width."""
    if not 0 <= since < SHOOTING_STAR_SECONDS:
      return
    go = since / SHOOTING_STAR_SECONDS
    fade = math.sin(math.pi * go)
    x, y = self.w * (0.24 + shift + 0.26 * go), self.h * (0.08 + 0.20 * go)
    for i in range(12):
      a = rl.Vector2(x - i * 5.0, y - i * 1.75)
      rl.draw_line_ex(a, rl.Vector2(a.x - 5.0, a.y - 1.75), 2.0 - i * 0.12, color(WHITE, fade * (1 - i / 12)))


class Snow:
  """Snow falling over the whole screen."""
  FLAKES = 90

  def __init__(self, w: float, h: float):
    self.w, self.h = w, h
    rng = random.Random(7)
    self._flakes = [(rng.random(), rng.random(), 0.5 + rng.random(), rng.random() * 6.28) for _ in range(self.FLAKES)]

  def draw(self, t: float) -> None:
    for x, y, size, phase in self._flakes:
      fall = (y + t * (0.10 + 0.11 * size)) % 1.08 - 0.04
      across = (x + 0.022 * math.sin(t * 0.9 + phase) + t * 0.012 * size) % 1.0
      rl.draw_circle_v(rl.Vector2(across * self.w, fall * self.h), 0.8 + size * 1.25, color(WHITE, 0.30 + 0.42 * size))
