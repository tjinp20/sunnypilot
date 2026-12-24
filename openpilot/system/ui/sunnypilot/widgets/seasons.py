"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The comma four's road through the year: fireworks at New Year's, blossoms, fireflies, falling leaves and Halloween.
The rest of December has its own snow, see sunrise_spinner. The rest of the year the road is the plain one.

A season is the colors of the scene and what is drawn on top of it. day is how far it has come up on the loading
screen, 0 in the dark and 1 all there.

The loading screen runs before anything has been compiled, so this can only import what the stock spinner imports.
"""
import datetime
import math
import os
import random
from collections.abc import Iterator
from dataclasses import replace

import raylib_nb as rl

from openpilot.common.time_helpers import system_time_valid
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.widgets.road_scene import (DAWN, DAY, DUSK, HORIZON, NIGHT, RGB, SUN_RADIUS, SUNSET, WHITE, Look, RoadScene,
                                                               blend, clamp01, color, disc, ellipse, fill, mix, smooth)

PARAM = "SeasonScenes"

TREE_SPACING, TREE_ROWS = 1.7, 8  # in dashes of the center line
DARK = 0.16  # what is left of a color before the light comes up


def switched_on() -> bool:
  """The "seasons" switch. Params only works once everything is compiled, so this reads the file behind it."""
  path = os.path.join(os.getenv("PARAMS_ROOT", "/data/params"), os.getenv("OPENPILOT_PREFIX", "d"), PARAM)
  try:
    with open(path, "rb") as f:
      return f.read() != b"0"
  except OSError:
    return True


def _ellipse(x: float, y: float, rx: float, ry: float, tint: rl.Color, turn: float = 0.0, steps: int = 12) -> None:
  ellipse(x, y, rx, ry, tint, turn, steps)


class Season:
  look: Look = NIGHT
  at_night = False  # also right for the screensaver, which runs in a dark car

  def __init__(self, scene: RoadScene):
    self.w, self.h = scene.w, scene.h
    self.cx, self.half = scene.cx, scene.half
    self.horizon = scene.h * HORIZON

  def look_at(self, day: float) -> Look:
    return blend(NIGHT, self.look, day)

  def draw(self, t: float, travel: float, day: float = 1.0) -> None:
    """What this season adds to the road. t is in seconds, travel in dashes of the center line."""

  def roadside(self, travel: float) -> Iterator[tuple[int, int, float, float, float, float]]:
    """Spots along both sides of the road, the far ones first: which one, the side, x, y, its size next to the camera, and how far it has faded in."""
    travel /= TREE_SPACING
    for row in range(TREE_ROWS - 1, -1, -1):
      near = (row + 1 - travel % 1.0) * TREE_SPACING
      if near < 0.36:
        continue
      size = 0.62 / near
      fade = clamp01((TREE_ROWS - 0.4 - near / TREE_SPACING) / 1.5)
      for side in (-1, 1):
        x = self.cx + side * self.half * 1.32 * size
        if fade > 0.01 and -130 * size < x < self.w + 130 * size:
          yield int(travel) + row, side, x, self.horizon + (self.h - self.horizon) * size, size, fade


class Trees(Season):
  leaves: tuple[RGB, RGB, RGB] = ((0, 0, 0), (0, 0, 0), (0, 0, 0))  # shadow, middle, light
  trunk: RGB = (40, 28, 30)
  KINDS = 6

  def __init__(self, scene: RoadScene):
    super().__init__(scene)
    self._crowns = []
    for seed in range(self.KINDS):
      rng = random.Random(seed + 3)
      blobs = []
      for shade, count, spread, r in ((0, 7, 0.27, 0.19), (1, 8, 0.24, 0.15), (2, 7, 0.20, 0.10)):
        for _ in range(count):
          a, d = rng.random() * 6.28, math.sqrt(rng.random()) * spread
          blobs.append((shade, math.cos(a) * d * 1.15 - 0.03 * shade, 0.68 + math.sin(a) * d * 0.85 + 0.05 * shade, r * (0.8 + 0.4 * rng.random())))
      self._crowns.append(blobs)

  def draw(self, t, travel, day=1.0):
    level = DARK + (1 - DARK) * day
    for index, side, x, y, size, fade in self.roadside(travel):
      tall = 215 * size
      fill([rl.Vector2(x - 0.030 * tall, y), rl.Vector2(x + 0.030 * tall, y), rl.Vector2(x + 0.018 * tall, y - 0.55 * tall),
            rl.Vector2(x - 0.018 * tall, y - 0.55 * tall)], color(mix((0, 0, 0), self.trunk, level), fade))
      tints = [color(mix((0, 0, 0), tint, level), fade) for tint in self.leaves]
      for shade, dx, up, r in self._crowns[(index * 2 + (side > 0)) % self.KINDS]:
        disc(x + side * dx * tall, y - up * tall, r * tall, tints[shade])


class Falling:
  """Petals or leaves on the wind."""

  def __init__(self, count: int, tints: tuple[RGB, ...], size: tuple[float, float], fall: float, drift: float):
    rng = random.Random(11)
    self._bits = [(rng.random(), rng.random(), rng.random(), rng.random() * 6.28, rng.choice(tints)) for _ in range(count)]
    self._size, self._fall, self._drift = size, fall, drift

  def draw(self, t: float, w: float, h: float, day: float) -> None:
    level = DARK + (1 - DARK) * day
    for x, y, depth, phase, tint in self._bits:
      near = 0.55 + 0.75 * depth
      down = (y + t * self._fall * near) % 1.12 - 0.06
      across = (x + t * self._drift * near + 0.035 * math.sin(t * 1.7 + phase)) % 1.08 - 0.04
      flip = 0.25 + 0.75 * abs(math.cos(t * (1.6 + depth) + phase))
      _ellipse(across * w, down * h, self._size[0] * near, self._size[1] * near * flip, color(mix((0, 0, 0), tint, level), 0.55 + 0.45 * depth),
               turn=t * (0.8 + depth) + phase, steps=8)


class Spring(Trees):
  look = replace(blend(DAWN, DAY, 0.72), top=(84, 120, 196), low=(255, 206, 204), far=(158, 142, 184), near=(110, 142, 122), ground=(84, 124, 82), height=1.5,
                 sun=(255, 244, 214), glow=(255, 214, 190))
  leaves = ((206, 112, 152), (240, 158, 190), (255, 208, 224))
  trunk = (84, 56, 58)

  def __init__(self, scene):
    super().__init__(scene)
    self._petals = Falling(64, ((255, 190, 212), (255, 216, 228), (246, 160, 190)), (4.6, 2.8), 0.13, 0.09)

  def draw(self, t, travel, day=1.0):
    super().draw(t, travel, day)
    self._petals.draw(t, self.w, self.h, day)


class Summer(Trees):
  look = replace(blend(SUNSET, DUSK, 0.82), top=(14, 24, 58), low=(116, 74, 104), far=(28, 38, 58), near=(14, 30, 34),
                 ground=(14, 32, 26), road=(16, 18, 24), stars=0.7)
  leaves = ((8, 22, 22), (12, 32, 28), (18, 44, 36))
  trunk = (8, 14, 16)
  at_night = True
  LIGHT = (212, 255, 112)

  def __init__(self, scene):
    super().__init__(scene)
    rng = random.Random(5)
    self._flies = [(rng.random(), 0.42 + 0.56 * rng.random(), rng.random() * 6.28, 0.7 + rng.random()) for _ in range(46)]

  def draw(self, t, travel, day=1.0):
    super().draw(t, travel, day)
    for x, y, phase, pace in self._flies:
      glow = max(0.0, math.sin(t * 1.5 * pace + phase)) ** 2
      if glow < 0.02:
        continue
      at = rl.Vector2((x + 0.030 * math.sin(t * 0.8 * pace + phase)) * self.w, (y + 0.035 * math.sin(t * 1.1 * pace + 2 * phase)) * self.h)
      size = 0.6 + 0.9 * (y - 0.42) / 0.56
      rl.draw_circle_gradient(at, 15 * size, color(self.LIGHT, 0.42 * glow), color(self.LIGHT, 0))
      disc(at.x, at.y, 1.9 * size, color(mix(self.LIGHT, WHITE, 0.5), glow))


class Fall(Trees):
  look = replace(blend(DAY, SUNSET, 0.5), top=(70, 104, 160), low=(255, 196, 128), far=(158, 96, 74), near=(126, 70, 44),
                 ground=(104, 66, 38), height=1.1, sun=(255, 226, 160))
  leaves = ((170, 62, 30), (222, 104, 36), (250, 170, 62))
  trunk = (58, 36, 28)

  def __init__(self, scene):
    super().__init__(scene)
    self._leaves = Falling(54, ((226, 92, 34), (250, 162, 52), (190, 54, 30), (255, 198, 84)), (6.4, 3.6), 0.19, 0.12)

  def draw(self, t, travel, day=1.0):
    super().draw(t, travel, day)
    self._leaves.draw(t, self.w, self.h, day)


class Halloween(Season):
  """The full moon comes up where the sun does on other days."""
  look = replace(NIGHT, top=(10, 6, 24), low=(72, 28, 62), far=(24, 14, 38), near=(12, 8, 22),
                 sun=(255, 176, 84), glow=(255, 130, 40), height=1.22, shine=0.42, stars=0.7)
  at_night = True
  WOOD = (6, 5, 10)
  CRATERS = ((-14, -12, 9), (12, 4, 12), (-4, 20, 7), (22, -18, 5), (-26, 10, 5))
  PUMPKIN = ((-0.62, 0.55, (176, 74, 14)), (0.62, 0.55, (176, 74, 14)), (-0.3, 0.6, (212, 96, 20)), (0.3, 0.6, (212, 96, 20)), (0, 0.5, (236, 116, 28)))

  def __init__(self, scene):
    super().__init__(scene)
    self._trees = [self._bare_tree(random.Random(seed + 20)) for seed in range(4)]
    rng = random.Random(2)
    self._bats = [(rng.random(), rng.random(), rng.random() * 6.28, 0.6 + 0.9 * rng.random()) for _ in range(11)]

  @staticmethod
  def _bare_tree(rng: random.Random) -> list[tuple[float, float, float, float, float]]:
    lines = []

    def grow(x: float, y: float, angle: float, length: float, width: float, left: int):
      x2, y2 = x + math.sin(angle) * length, y + math.cos(angle) * length
      lines.append((x, y, x2, y2, width))
      if left:
        for turn in (-0.55, 0.45) if left < 4 else (-0.3, 0.35):
          grow(x2, y2, angle + turn + (rng.random() - 0.5) * 0.5, length * (0.62 + 0.2 * rng.random()), width * 0.62, left - 1)
    grow(0, 0, (rng.random() - 0.5) * 0.2, 0.30, 0.042, 4)
    return lines

  def draw(self, t, travel, day=1.0):
    moon_y = self.horizon + SUN_RADIUS * (0.9 - self.look_at(day).height * 1.75)
    for dx, dy, r in self.CRATERS:
      if moon_y + dy + r < self.horizon - 12:  # not in front of the hills
        rl.draw_circle_v(rl.Vector2(self.cx + dx, moon_y + dy), r, color((214, 130, 56), 0.5 * smooth(day * 2 - 1)))
    for index, side, x, y, size, fade in self.roadside(travel):
      tall = 230 * size
      for x1, y1, x2, y2, width in self._trees[(index * 2 + (side > 0)) % len(self._trees)]:
        if width * tall > 0.35:  # too thin to see
          rl.draw_line_ex(rl.Vector2(x + side * x1 * tall, y - y1 * tall), rl.Vector2(x + side * x2 * tall, y - y2 * tall),
                          max(1.0, width * tall), color(self.WOOD, fade))
      if index % 2 == 0:
        self._draw_pumpkin(x - side * 62 * size, y + 8 * size, 25 * size, t, index, fade)
    for x, y, phase, size in self._bats:
      go = (x + t * 0.10 * size) % 1.2 - 0.1
      self._draw_bat(go * self.w, (0.10 + 0.36 * y + 0.03 * math.sin(t * 2 + phase)) * self.h, 11 * size, math.sin(t * 13 + phase))

  def _draw_pumpkin(self, x: float, y: float, r: float, t: float, index: int, fade: float) -> None:
    flicker = 0.85 + 0.15 * math.sin(t * 9 + index)
    rl.draw_circle_gradient(rl.Vector2(x, y - r * 0.7), r * 3.0, color((255, 140, 30), 0.34 * flicker * fade), color((255, 140, 30), 0))
    for dx, wide, tint in self.PUMPKIN:
      _ellipse(x + dx * r, y - r * 0.75, wide * r, r * 0.78, color(tint, fade))
    rl.draw_line_ex(rl.Vector2(x, y - r * 1.45), rl.Vector2(x + r * 0.16, y - r * 1.85), max(1.0, r * 0.2), color((70, 84, 34), fade))
    lit = color((255, 226, 110), flicker * fade)
    for side in (-1, 1):
      fill([rl.Vector2(x + side * r * 0.62, y - r * 0.80), rl.Vector2(x + side * r * 0.18, y - r * 0.80), rl.Vector2(x + side * r * 0.40, y - r * 1.16)], lit)
    fill([rl.Vector2(x, y - r * 0.44), rl.Vector2(x + r * 0.62, y - r * 0.58), rl.Vector2(x + r * 0.25, y - r * 0.24),
          rl.Vector2(x - r * 0.25, y - r * 0.24), rl.Vector2(x - r * 0.62, y - r * 0.58)], lit)

  @staticmethod
  def _draw_bat(x: float, y: float, s: float, flap: float) -> None:
    tint, up = color((8, 6, 14)), s * 0.55 * flap
    for side in (-1, 1):
      root, elbow = rl.Vector2(x, y + s * 0.18), rl.Vector2(x + side * s * 0.62, y - s * 0.30 - up * 0.6)
      tip, edge = rl.Vector2(x + side * s * 1.45, y + s * 0.10 - up), rl.Vector2(x + side * s * 0.85, y + s * 0.08 - up * 0.5)
      fill([root, rl.Vector2(x, y - s * 0.16), elbow], tint)
      fill([root, elbow, edge], tint)
      fill([elbow, tip, edge], tint)
      fill([rl.Vector2(x + side * s * 0.18, y - s * 0.20), rl.Vector2(x + side * s * 0.02, y - s * 0.26), rl.Vector2(x + side * s * 0.16, y - s * 0.50)], tint)
    _ellipse(x, y, s * 0.20, s * 0.34, tint, steps=10)


class NewYear(Season):
  """Fireworks over the snow. The night stays dark, and the light of the fireworks is on the ground."""
  look = replace(NIGHT, far=(38, 42, 76), near=(54, 60, 98), ground=(58, 64, 104), top=(4, 5, 18), low=(26, 18, 58))
  at_night = True
  TINTS = ((255, 196, 92), (120, 190, 255), (255, 104, 128), (150, 255, 180), (212, 140, 255), (255, 240, 214))
  KINDS, SPARKS = 24, 64
  FIRST, EVERY = -0.4, 0.31  # seconds
  RISE, LAST = 0.55, 1.7
  WORDS, WORDS_SIZE = "Happy New Year", 50

  def __init__(self, scene):
    super().__init__(scene)
    rng = random.Random(9)
    self._bursts = []
    for i in range(self.KINDS):
      sparks = []
      for k in range(self.SPARKS):
        a, up = 2.39996 * k, 2 * rng.random() - 1
        sparks.append((math.cos(a) * math.sqrt(1 - up * up), up, 0.9 + 0.2 * rng.random()))  # evenly over a ball
      self._bursts.append(((0.10 + 0.80 * ((i * 0.38 + 0.17) % 1.0)) * self.w, (0.14 + 0.26 * rng.random()) * self.h, 50 + 28 * rng.random(),
                           self.TINTS[i % len(self.TINTS)], sparks))

  def draw(self, t, travel, day=1.0):
    flash = 0.0
    first, last = (math.floor((t - self.FIRST + shift) / self.EVERY) for shift in (-self.LAST, self.RISE))
    for number in range(max(0, first), last + 1):
      since = t - self.FIRST - number * self.EVERY
      x, y, reach, tint, sparks = self._bursts[number % self.KINDS]
      if since < 0:
        self._draw_rocket(x, y, since)
      elif since < self.LAST:
        self._draw_burst(x, y, reach, tint, sparks, since)
        flash = max(flash, 1 - since / 0.5)
    if flash > 0:
      rl.draw_rectangle_gradient_v(0, int(self.horizon), int(self.w), int(self.h - self.horizon), color((200, 200, 255), 0.13 * flash), color(WHITE, 0))

    font = gui_app.font(FontWeight.SEMI_BOLD)
    x = round((self.w - measure_text_cached(font, self.WORDS, self.WORDS_SIZE).x) / 2)
    for shift, tint in ((2, color((4, 5, 18), 0.6)), (0, color(WHITE))):
      rl.draw_text_ex(font, self.WORDS, rl.Vector2(x, 158 + shift), self.WORDS_SIZE, 0, tint)

  def _draw_rocket(self, x: float, y: float, since: float) -> None:
    top = self.horizon + (y - self.horizon) * (1 - (since / self.RISE) ** 2)
    for i in range(6):
      disc(x, top + i * 5, 1.8 - i * 0.22, color((255, 226, 170), 0.8 * (1 - i / 6)))

  def _draw_burst(self, x: float, y: float, reach: float, tint: RGB, sparks: list[tuple[float, float, float]], since: float) -> None:
    fade = 1 - smooth((since - 0.55) / (self.LAST - 0.55))
    if since < 0.35:
      rl.draw_circle_gradient(rl.Vector2(x, y), reach * 1.5, color(mix(tint, WHITE, 0.4), 0.5 * (1 - since / 0.35)), color(tint, 0))
    behind = max(0.0, since - 0.10 - 0.22 * smooth(since / 0.6))
    out, back = (reach * (1 - math.exp(-3.4 * s)) for s in (since, behind))
    drop, drop_back = 13 * since ** 2, 13 * behind ** 2
    trail, bright, head_tint = color(tint, 0.6 * fade), color(mix(tint, WHITE, 0.3), 0.85 * fade), mix(tint, WHITE, 0.6)
    for dx, dy, pace in sparks:
      head = rl.Vector2(x + dx * out * pace, y + dy * out * pace + drop)
      tail = rl.Vector2(x + dx * back * pace, y + dy * back * pace + drop_back)
      middle = rl.Vector2((tail.x + head.x) / 2, (tail.y + head.y) / 2)
      rl.draw_line_ex(tail, middle, 1.6, trail)
      rl.draw_line_ex(middle, head, 2.0, bright)
      disc(head.x, head.y, 1.7, color(head_tint, fade * (0.7 + 0.3 * math.sin(since * 40 + dx * 9))))


# the first and last day of each, by the device's own clock. It runs on UTC, a few hours ahead of the Americas
CALENDAR: tuple[tuple[tuple[int, int], tuple[int, int], type[Season]], ...] = (
  ((3, 20), (5, 31), Spring),
  ((6, 1), (9, 21), Summer),
  ((10, 25), (11, 1), Halloween),
  ((9, 22), (11, 30), Fall),
  ((12, 31), (12, 31), NewYear),
  ((1, 1), (1, 2), NewYear),
)


def season_now() -> type[Season] | None:
  """Never on a guess: the clock can still be unset this early, and then the road is the plain one."""
  return season_on(datetime.datetime.now().date()) if system_time_valid() else None


def season_on(day: datetime.date) -> type[Season] | None:
  for first, last, season in CALENDAR:
    if first <= (day.month, day.day) <= last:
      return season
  return None
