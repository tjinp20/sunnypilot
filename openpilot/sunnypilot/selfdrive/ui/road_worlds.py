"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The places the comma four's drawn road can go through: mountains, a coast, a desert, fall, a city, winter and the moon.

A world is a picture along the horizon that turns with the road, things that stand beside the road, and the colors of the light.
The pictures are painted here with numpy, once, so there are no image files. Putting them on the screen is up to drawn_road.py.
Through the day a world looks the same. While the sun is low the sky takes on the colors outside, after that all of them go dark, because
this is a screen in a car at night, and in the rain they are gray.
"""
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np

from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY, NIGHT, RGB, SUNSET, WHITE, Look, blend, mix, smooth

DEFAULT_WORLD = "mountains"
SHUFFLE = "shuffle"  # another one for every drive

ROUND, HIGH = 1072, 48  # px, how wide the picture along the horizon is until it starts over, and how far it reaches up
LIGHTS_HIGH = 44  # px, of the northern lights
CLOUDS_HIGH = 50  # px, of the clouds: all of the sky
FINE = 3  # painted that much larger and then averaged, for smooth edges
SPRITE_HEIGHTS = (20, 60, 150)  # px. Things beside the road come in three sizes, so the ones far away stay clean
MASTER = 300  # px, what those are averaged from
CIRCLE = np.linspace(0, 2 * np.pi, 21)[:-1]
IN_THE_DARK = (72, 78, 112)  # what is left of white after dark

Points = list[tuple[float, float]]


class Canvas:
  """Paints shapes on a transparent picture. x goes to the right from the left edge, y up from the bottom."""

  def __init__(self, wide: float, tall: float, scale: float, around: bool = False):
    """scale is pixels per unit. With around, what leaves on the right comes back in on the left."""
    self.scale, self.wide, self.around = scale, wide, around
    self.w, self.h = round(wide * scale), round(tall * scale)
    self._rgb = np.zeros((self.h, self.w, 3), np.float32)  # already multiplied by alpha, so edges do not turn dark
    self._alpha = np.zeros((self.h, self.w), np.float32)

  def _blend(self, area: tuple[slice, slice], mask: np.ndarray | float, tint: RGB) -> None:
    keep = 1 - np.asarray(mask, np.float32)
    self._rgb[area] = self._rgb[area] * keep[..., None] + np.array(tint, np.float32) * (1 - keep)[..., None]
    self._alpha[area] = self._alpha[area] * keep + (1 - keep)

  def shape(self, points: Points, tint: RGB, alpha: float = 1.0) -> None:
    xs, ys = np.array(points, np.float32).T
    for shift in (-self.wide, 0, self.wide) if self.around else (0,):
      if xs.max() + shift > 0 and xs.min() + shift < self.wide:
        self._fill((xs + shift) * self.scale, self.h - ys * self.scale, tint, alpha)

  def _fill(self, px: np.ndarray, py: np.ndarray, tint: RGB, alpha: float) -> None:
    left, right = max(0, int(px.min())), min(self.w, int(px.max()) + 2)
    top, bottom = max(0, int(py.min())), min(self.h, int(py.max()) + 2)
    if left >= right or top >= bottom:
      return
    cols, rows = np.arange(left, right) + 0.5, np.arange(top, bottom) + 0.5
    inside = np.zeros((len(rows), len(cols)), bool)
    for x1, y1, x2, y2 in zip(px, py, np.roll(px, -1), np.roll(py, -1), strict=True):
      if y1 != y2:
        crossed = (rows >= min(y1, y2)) & (rows < max(y1, y2))
        inside[crossed] ^= cols > (x1 + (rows[crossed] - y1) * (x2 - x1) / (y2 - y1))[:, None]
    self._blend((slice(top, bottom), slice(left, right)), inside * alpha, tint)

  def box(self, left: float, low: float, right: float, high: float, tint: RGB) -> None:
    for shift in (-self.wide, 0, self.wide) if self.around else (0,):
      x0, x1 = (round(min(max(x + shift, 0), self.wide) * self.scale) for x in (left, right))
      y0, y1 = (self.h - round(max(y, 0) * self.scale) for y in (high, low))
      if x0 < x1:
        self._rgb[max(y0, 0):y1, x0:x1], self._alpha[max(y0, 0):y1, x0:x1] = tint, 1.0

  def disc(self, x: float, y: float, radius: float, tint: RGB, alpha: float = 1.0, flat: float = 1.0) -> None:
    self.shape(list(zip(x + radius * np.cos(CIRCLE), y + flat * radius * np.sin(CIRCLE), strict=True)), tint, alpha)

  def ridge(self, height: Callable[[np.ndarray], np.ndarray], tint: RGB) -> None:
    """Hills. height gets the way around as an angle."""
    top = height((np.arange(self.w) + 0.5) / self.w * 2 * np.pi)
    up = (self.h - np.arange(self.h) - 0.5)[:, None] / self.scale
    self._blend((slice(None), slice(None)), up < top, tint)

  def haze(self, tint: RGB, tall: float, strength: float) -> None:
    """Things far away take on the color of the sky, the more the closer they are to the ground."""
    up = (self.h - np.arange(self.h) - 0.5)[:, None] / self.scale
    there = (np.clip(1 - up / tall, 0, 1) * strength).astype(np.float32)[..., None]
    self._rgb += (np.array(tint, np.float32) * self._alpha[..., None] - self._rgb) * there

  def pixels(self, smaller: int) -> np.ndarray:
    """RGBA, that many times smaller."""
    h, w = self.h // smaller, self.w // smaller
    every = np.dstack([self._rgb, self._alpha])[:h * smaller, :w * smaller].reshape(h, smaller, w, smaller, 4).mean(axis=(1, 3))
    alpha = every[..., 3:]
    return np.ascontiguousarray(np.rint(np.dstack([every[..., :3] / np.maximum(alpha, 1e-3), 255 * alpha])).clip(0, 255).astype(np.uint8))


# ---- along the horizon


def paint_mountains(c: Canvas, look: Look) -> None:
  rng = random.Random(8)
  for count, tall, line, body, shade, snow in ((9, 42, 0.62, (112, 136, 170), (88, 110, 146), (244, 248, 253)),
                                               (13, 27, 0.74, (84, 110, 138), (66, 90, 118), (226, 234, 244))):
    for i in range(count):
      x, high = (i + 0.5 * rng.random()) * ROUND / count, tall * (0.62 + 0.38 * rng.random())
      wide = high * (1.7 + 0.5 * rng.random())
      c.shape([(x - wide, 0), (x, high), (x + wide, 0)], body)
      c.shape([(x, high), (x + wide, 0), (x + 0.12 * wide, 0), (x - 0.05 * wide, high * 0.55)], shade)
      side = wide * (1 - line)  # where the snow ends
      edge = [(x - side, high * line), (x - side * 0.45, high * (line + 0.08)), (x - 0.02 * wide, high * (line - 0.05)),
              (x + side * 0.5, high * (line + 0.07)), (x + side, high * line)]
      c.shape([(x, high), *edge[::-1]], snow)
      c.shape([(x, high), edge[4], edge[3], edge[2]], mix(snow, shade, 0.35))
  c.haze(look.low, 20, 0.55)
  c.ridge(lambda a: 6 + 2.2 * np.sin(5 * a) + 1.4 * np.sin(13 * a + 1), (58, 96, 84))
  for i in range(210):
    x, high = i * ROUND / 210 + rng.random() * 4, 3.4 + 3.4 * rng.random()
    base = 1.5 + 2.0 * math.sin(5 * x / ROUND * 2 * math.pi)
    c.shape([(x - 1.9, base), (x, base + high + 1.5), (x + 1.9, base)], mix((38, 74, 64), (52, 92, 76), rng.random()))


def paint_coast(c: Canvas, look: Look) -> None:
  c.ridge(lambda a: 15 * np.sin(a + 2.6) + 4 * np.sin(4 * a) + 2 * np.sin(9 * a + 1), mix(look.far, look.low, 0.35))
  c.ridge(lambda a: 9 * np.sin(a + 2.35) + 2.6 * np.sin(6 * a + 2) + 1.2 * np.sin(15 * a), look.far)


def paint_desert(c: Canvas, look: Look) -> None:
  rng = random.Random(5)
  c.ridge(lambda a: 5 + 2 * np.sin(3 * a) + 1.5 * np.sin(8 * a + 1), mix((176, 96, 92), look.low, 0.2))
  for i in range(9):
    x, high, wide = (i + 0.6 * rng.random()) * ROUND / 9, 15 + 19 * rng.random(), 8 + 26 * rng.random()
    rock, dark = mix((196, 84, 60), (164, 66, 60), rng.random()), (120, 44, 54)
    c.shape([(x - wide - 13, 0), (x - wide - 3, high * 0.36), (x + wide + 3, high * 0.36), (x + wide + 13, 0)], mix(rock, dark, 0.2))
    c.shape([(x - wide, high * 0.3), (x - wide + 1.5, high), (x + wide - 1.5, high * 0.985), (x + wide, high * 0.3)], rock)
    for band in (0.55, 0.74, 0.88):
      c.box(x - wide + 1, high * band, x + wide - 1, high * band + 0.8, mix(rock, dark, 0.35))
    c.shape([(x + wide * 0.35, high * 0.3), (x + wide * 0.42, high), (x + wide - 1.5, high * 0.985), (x + wide, high * 0.3)], mix(rock, dark, 0.55))
  c.haze(look.low, 16, 0.45)
  c.ridge(lambda a: 2.6 + 1.2 * np.sin(4 * a + 2) + 0.7 * np.sin(11 * a), (122, 58, 54))


def paint_city(c: Canvas, look: Look) -> None:
  rng = random.Random(12)
  for layer, (count, low, high, wall) in enumerate(((74, 10, 40, (34, 32, 66)), (64, 6, 27, (22, 20, 44)))):
    for i in range(count):
      x, wide = i * ROUND / count + rng.random() * 6, 5 + 8 * rng.random()
      center = 0.5 + 0.5 * math.cos(2 * math.pi * (x / ROUND - 0.32))  # downtown is on one side
      tall = low + (high - low) * rng.random() * (0.35 + 0.65 * center)
      c.box(x, 0, x + wide, tall, mix(wall, look.low, 0.18 * (1 - layer)))
      if rng.random() < 0.3 * center:  # a mast with a red light
        c.box(x + wide / 2 - 0.4, tall, x + wide / 2 + 0.4, min(HIGH - 1, tall + 6), wall)
        c.box(x + wide / 2 - 0.7, min(HIGH - 2, tall + 5), x + wide / 2 + 0.7, min(HIGH - 1, tall + 6.4), (255, 70, 60))
      lit = rng.choice(((255, 214, 140), (255, 232, 190), (170, 214, 255), (255, 190, 110)))
      for row in np.arange(2.5, tall - 1.5, 2.4):
        for col in np.arange(x + 1.1, x + wide - 1.4, 1.9):
          if rng.random() < (0.42 if layer else 0.32):
            c.box(col, row, col + 0.95, row + 1.15, mix(wall, lit, 0.5 + 0.5 * rng.random()))


def paint_winter(c: Canvas, look: Look) -> None:
  rng = random.Random(21)
  c.ridge(lambda a: 15 + 6 * np.sin(3 * a + 1) + 3.5 * np.sin(7 * a), (58, 72, 120))
  c.ridge(lambda a: 13 + 6 * np.sin(3 * a + 1) + 3.5 * np.sin(7 * a), (126, 146, 196))
  c.ridge(lambda a: 6 + 2.4 * np.sin(4 * a + 2) + 1.2 * np.sin(11 * a), (92, 110, 160))
  for i in range(190):
    x, high = i * ROUND / 190 + rng.random() * 4, 4 + 4.5 * rng.random()
    c.shape([(x - 2.1, 0.5), (x, high + 2), (x + 2.1, 0.5)], (34, 48, 84))
    c.shape([(x - 1.0, high * 0.6), (x, high + 2), (x + 0.5, high * 0.68)], (150, 168, 208))


def paint_fall(c: Canvas, look: Look) -> None:
  rng = random.Random(31)
  c.ridge(lambda a: 17 + 5 * np.sin(2 * a + 1) + 3 * np.sin(5 * a), (150, 116, 128))
  c.haze(look.low, 24, 0.5)
  for base, tone in ((6.5, 0.32), (2.0, 0.0)):
    def ground(a, base=base):
      return base + 2.4 * np.sin(3 * a + base) + 1.2 * np.sin(8 * a)
    c.ridge(ground, mix((132, 78, 44), look.low, tone))
    for i in range(190):
      x, r = i * ROUND / 190 + rng.random() * 5, 2.0 + 2.0 * rng.random()
      leaf = rng.choice(((206, 84, 36), (232, 150, 46), (178, 52, 38), (222, 178, 70), (120, 112, 54)))
      c.disc(x, float(ground(x / ROUND * 2 * np.pi)) + r * 0.9, r, mix(leaf, look.low, tone))
  for x in (300, 830):  # a farm
    c.box(x, 3, x + 15, 11, (164, 44, 36))
    c.shape([(x - 1.5, 10.5), (x + 3, 16), (x + 12, 16), (x + 16.5, 10.5)], (92, 80, 84))
    c.box(x + 5.5, 3, x + 9.5, 8.5, (240, 232, 220))
    c.box(x + 18, 3, x + 23, 17, (206, 206, 214))
    c.shape([(x + 18, 17), (x + 19, 19.4), (x + 22, 19.4), (x + 23, 17)], (150, 152, 164))


def paint_moon(c: Canvas, look: Look) -> None:
  c.ridge(lambda a: 13 + 7 * np.sin(2 * a + 0.4) + 3 * np.sin(5 * a + 2) + 0.8 * np.sin(17 * a), (112, 112, 120))
  c.ridge(lambda a: 9 + 7 * np.sin(2 * a + 0.75) + 3 * np.sin(5 * a + 2.3) + 0.7 * np.sin(19 * a), (78, 78, 86))
  c.ridge(lambda a: 4 + 2 * np.sin(3 * a + 2) + 1.2 * np.sin(8 * a), (134, 134, 140))


def northern_lights(scale: int) -> list[np.ndarray]:
  """Two curtains of light, a green and a violet one. They drift over each other."""
  a = (np.arange(ROUND * scale) + 0.5) / (ROUND * scale) * 2 * np.pi
  up = (np.arange(LIGHTS_HIGH * scale)[::-1, None] + 0.5) / scale
  curtains = []
  for tint, tall, turn, strength in (((70, 255, 170), 30.0, 0.0, 0.72), ((150, 110, 255), 27.0, 2.0, 0.55)):
    foot = 6 + 4 * np.sin(5 * a + turn) + 2 * np.sin(13 * a + 2 * turn)
    shine = np.clip(0.55 + 0.45 * np.sin(9 * a + turn) + 0.16 * np.sin(61 * a) + 0.10 * np.sin(97 * a + turn), 0.05, 1) * strength
    along = (up - foot) / tall
    light = np.where(along < 0.16, np.clip(along / 0.16, 0, 1), np.clip((1 - along) / 0.84, 0, 1) ** 1.3) * shine
    curtains.append(np.dstack([np.broadcast_to(np.array(tint, np.uint8), (*light.shape, 3)), np.rint(255 * light).astype(np.uint8)]))
  return [np.ascontiguousarray(curtain) for curtain in curtains]


def paint_clouds(scale: int) -> list[np.ndarray]:
  """Single clouds, and the sheet that covers the whole sky when there are more. Both are white and gray, and get their light later."""
  c, rng = Canvas(ROUND, CLOUDS_HIGH, FINE * scale, around=True), random.Random(12)
  for row, (up, large, count) in enumerate(((15, 0.50, 6), (26, 0.74, 5), (38, 1.02, 4))):  # the far ones are small and close to the horizon
    for i in range(count):
      x, y, size = (i + 0.33 * row + 0.5 * rng.random()) * ROUND / count, up + 5 * (rng.random() - 0.5), large * (0.8 + 0.4 * rng.random())
      wide, foot = 42 * size, y - 1.4 * size
      lumps = []
      for at in np.linspace(-0.78, 0.78, 7):
        lumps.append((x + wide * (at + 0.12 * (rng.random() - 0.5)), (1 - at * at) * size * (5.0 + 3.5 * rng.random()), size * (4.2 + 2.2 * rng.random())))
      for rise, tint in ((-0.9, (178, 189, 208)), (0.0, (222, 229, 240)), (1.0, (252, 253, 255))):  # lit from above
        for lx, high, wide_one in lumps:
          c.shape([(px, max(py, foot + 0.5 * rise * size)) for px, py in zip(lx + 1.3 * wide_one * np.cos(CIRCLE), y + 0.55 * high + rise * size +
                   (0.55 * high + 0.6 * wide_one) * np.sin(CIRCLE), strict=True)], tint)
        c.shape([(x - wide, foot + (0.9 + 0.5 * rise) * size), (x - 0.7 * wide, y + (1.6 + rise) * size), (x + 0.7 * wide, y + (1.6 + rise) * size),
                 (x + wide, foot + (0.9 + 0.5 * rise) * size), (x + 0.72 * wide, foot + 0.5 * rise * size), (x - 0.72 * wide, foot + 0.5 * rise * size)], tint)

  a = (np.arange(ROUND * scale) + 0.5) / (ROUND * scale) * 2 * np.pi
  down = (np.arange(CLOUDS_HIGH * scale)[:, None] + 0.5) / (CLOUDS_HIGH * scale)
  away = 1 / (1.12 - down)  # the layers are closer together towards the horizon
  light = np.zeros((CLOUDS_HIGH * scale, ROUND * scale))
  for around, far, strength, turn in ((3, 2.2, 0.9, 4.9), (5, -3.1, 0.8, 1.5), (9, 4.3, 0.6, 5.1), (14, -5.5, 0.5, 3.7), (23, 7.7, 0.35, 0.6),
                                      (37, 9.1, 0.25, 2.7)):
    light += strength * np.sin(around * a + turn + far * away)
  light = (light - light.min()) / np.ptp(light)
  light = light * (0.86 + 0.14 * down) + 0.10 * down  # and it is brighter there
  tint = np.array((150.0, 158.0, 172.0)) + np.array((76.0, 72.0, 66.0)) * light[..., None]
  alpha = np.broadcast_to(np.clip((1 - down) * 5, 0, 1), light.shape)  # nothing shines through, which is quicker to draw
  return [c.pixels(FINE), np.ascontiguousarray(np.rint(np.dstack([tint, 255 * alpha])).astype(np.uint8))]


def paint_earth(scale: int) -> np.ndarray:
  size = 30 * scale * FINE  # px, all around it
  c, rng = Canvas(2, 2, size / 2), random.Random(9)
  c.box(0, 0, 2, 2, (36, 96, 200))
  for tint, count, wide in (((62, 142, 84), 9, 0.34), ((150, 134, 84), 4, 0.18), ((246, 249, 255), 16, 0.2)):
    for _ in range(count):
      c.disc(2 * rng.random(), 2 * rng.random(), 1.6 * wide * (0.5 + rng.random()), tint, 0.85, flat=0.38)
  y, x = (np.mgrid[:size, :size] + 0.5) / (size / 2) - 1
  towards_you = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
  c._rgb *= np.clip(-0.62 * x - 0.35 * y + 0.72 * towards_you + 0.05, 0.04, 1.0)[..., None]  # half of it is in the shade
  there = (np.hypot(x, y) < 1).astype(np.float32)
  c._rgb *= there[..., None]
  c._alpha *= there
  return c.pixels(FINE)


# ---- beside the road, in meters: x from the middle of the thing, y up from the ground

Shape = Callable[..., None]  # points, tint, alpha


def pine(snow: bool) -> Callable[[Shape], None]:
  def paint(shape: Shape) -> None:
    shape([(-0.2, 0), (0.2, 0), (0.16, 2), (-0.16, 2)], (74, 52, 44))
    for i, (low, wide) in enumerate(((1.0, 2.1), (2.7, 1.75), (4.3, 1.35), (5.9, 0.9))):
      high, body = low + 2.7, mix((26, 60, 50), (40, 86, 66), i / 3)
      shape([(-wide, low), (0, high), (wide, low), (0.4 * wide, low + 0.25), (0, low), (-0.4 * wide, low + 0.25)], body)
      shape([(0, high), (wide, low), (0.15 * wide, low + 0.3)], mix(body, (8, 24, 28), 0.35))
      if snow:
        shape([(-0.92 * wide, low + 0.12), (0, high), (0.35 * wide, low + 1.5), (0, low + 1.25), (-0.3 * wide, low + 0.9), (-0.55 * wide, low + 0.75)],
              (222, 232, 248))
  return paint


def palm(shape: Shape) -> None:
  rng = random.Random(4)
  bend = [(-0.5, 0.0), (-0.32, 2.0), (0.0, 4.2), (0.42, 6.3), (0.9, 8.0)]
  shape([(x - 0.17 + 0.012 * y, y) for x, y in bend] + [(x + 0.17 - 0.012 * y, y) for x, y in bend[::-1]], (58, 34, 44))
  for angle, long in ((168, 2.7), (140, 2.6), (108, 2.0), (72, 2.0), (40, 2.6), (12, 2.7), (-14, 2.3), (194, 2.3)):
    across, up = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    tip, middle = (0.9 + long * across, 8.0 + long * 0.62 * up - 0.75), (0.9 + long * 0.55 * across, 8.0 + long * 0.75 * up + 0.42)
    shape([(0.9, 8.0), (middle[0], middle[1] + 0.2), tip, (middle[0], middle[1] - 0.32)], mix((24, 44, 50), (44, 76, 62), rng.random()))


def cactus(shape: Shape) -> None:
  for x0, x1, y0, y1 in ((-0.27, 0.27, 0, 4.2), (-1.15, -0.8, 1.7, 3.1), (-1.0, -0.2, 1.55, 1.9), (0.75, 1.1, 2.2, 3.7), (0.2, 0.95, 2.05, 2.4)):
    middle = (x0 + x1) / 2
    shape([(x0, y0), (x1, y0), (x1, y1 - 0.12), (middle + 0.1, y1 + 0.1), (middle - 0.1, y1 + 0.1), (x0, y1 - 0.12)], (52, 88, 62))
    if y1 - y0 > 1:
      shape([(x0 + 0.05, y0 + 0.1), (x0 + 0.14, y0 + 0.1), (x0 + 0.14, y1 - 0.1), (x0 + 0.05, y1 - 0.1)], (84, 126, 82))


def rock(tone: RGB, shade: RGB) -> Callable[[Shape], None]:
  def paint(shape: Shape) -> None:
    shape([(-1.5, 0), (-1.2, 0.8), (-0.4, 1.3), (0.5, 1.15), (1.2, 0.6), (1.5, 0)], tone)
    shape([(0.1, 0), (0.0, 0.8), (0.5, 1.15), (1.2, 0.6), (1.5, 0)], shade)
  return paint


def lamp(side: int) -> Callable[[Shape], None]:
  def paint(shape: Shape) -> None:
    shape([(-0.10, 0), (0.10, 0), (0.07, 8.0), (-0.07, 8.0)], (74, 78, 104))
    shape([(0, 7.8), (side * 2.2, 8.35), (side * 2.2, 8.5), (0, 8.05)], (74, 78, 104))
    for grow, alpha in ((1.5, 0.10), (1.0, 0.09), (0.6, 0.12)):
      shape(list(zip(side * 1.8 + grow * np.cos(CIRCLE), 8.25 + grow * np.sin(CIRCLE), strict=True)), (255, 206, 130), alpha)
    shape([(side * 1.4, 8.18), (side * 2.3, 8.32), (side * 2.3, 8.5), (side * 1.4, 8.36)], (255, 236, 196))
  return paint


def building(seed: int, wall: RGB) -> Callable[[Shape], None]:
  def paint(shape: Shape) -> None:
    rng = random.Random(seed)
    shape([(-6, 0), (6, 0), (6, 21), (-6, 21)], wall)
    shape([(2.6, 0), (6, 0), (6, 21), (2.6, 21)], mix(wall, (4, 4, 12), 0.4))
    shape([(-3, 21), (1, 21), (1, 22.6), (-3, 22.6)], mix(wall, (4, 4, 12), 0.2))
    for y in np.arange(4.2, 20, 2.0):
      for x in np.arange(-5.3, 5.2, 1.55):
        tint = mix(wall, (90, 100, 150), 0.16)
        if rng.random() < 0.42:  # somebody is in
          tint = mix(wall, rng.choice(((255, 214, 140), (255, 236, 200), (180, 216, 255))), (0.55 + 0.4 * rng.random()) * (0.6 if x > 2 else 1))
        shape([(x, y), (x + 1.0, y), (x + 1.0, y + 1.25), (x, y + 1.25)], tint)
    shape([(-5.2, 0.4), (1.9, 0.4), (1.9, 2.8), (-5.2, 2.8)], mix(wall, (255, 196, 120), 0.75))  # a shop, and its sign
    shape([(-4.6, 3.0), (0.6, 3.0), (0.6, 3.5), (-4.6, 3.5)], ((255, 84, 120), (84, 220, 255), (120, 255, 170))[seed % 3])
  return paint


def leafy(*tones: RGB) -> Callable[[Shape], None]:
  def paint(shape: Shape) -> None:
    rng = random.Random(4)
    shape([(-0.22, 0), (0.22, 0), (0.14, 3.2), (-0.14, 3.2)], (78, 54, 46))
    for i in range(46):
      a, far = rng.random() * 2 * math.pi, math.sqrt(rng.random())
      x, y, r = 1.75 * far * math.cos(a), 4.6 + 1.9 * far * math.sin(a), 0.5 + 0.45 * rng.random()
      tint = mix(tones[i % len(tones)], (60, 20, 24), 0.28 - 0.2 * math.sin(a) * far + 0.12 * x)
      shape(list(zip(x + r * np.cos(CIRCLE[::2]), y + r * np.sin(CIRCLE[::2]), strict=True)), tint)
  return paint


def flag(shape: Shape) -> None:
  shape([(-0.9, 0), (-0.82, 0), (-0.82, 3), (-0.9, 3)], (220, 222, 228))
  shape([(-0.82, 1.9), (0.9, 1.9), (0.9, 3), (-0.82, 3)], (92, 148, 255))
  shape(list(zip(0.04 + 0.3 * np.cos(CIRCLE), 2.45 + 0.3 * np.sin(CIRCLE), strict=True)), WHITE)


# ---- the worlds


@dataclass(frozen=True)
class Thing:
  paint: Callable[[Shape], None]
  wide: float  # m, of the picture
  tall: float
  size: tuple[float, float] = (0.85, 1.2)  # they are not all the same
  away: tuple[float, float] = (5.9, 11.4)  # m from the edge of the road to its middle

  def pictures(self, scale: int) -> list[np.ndarray]:
    """In all of SPRITE_HEIGHTS."""
    canvas = Canvas(self.wide, self.tall, MASTER * scale / self.tall)
    canvas = Canvas(math.ceil(canvas.w / 30) * 30 / canvas.scale, self.tall, canvas.scale)  # so that every size comes out even
    self.paint(lambda points, tint, alpha=1.0: canvas.shape([(x + canvas.wide / 2, y) for x, y in points], tint, alpha))
    return [canvas.pixels(MASTER // height) for height in SPRITE_HEIGHTS]


@dataclass(frozen=True)
class Row:
  """What stands along both sides of the road, one thing every so many meters."""
  left: tuple[Thing, ...]
  right: tuple[Thing, ...]
  every: float
  solid: bool = False  # nothing shows through or beside them, so most of the ones behind are not drawn


@dataclass(frozen=True)
class World:
  look: Look
  backdrop: Callable[[Canvas, Look], None]
  rows: tuple[Row, ...]  # from the back to the front
  tint: RGB = WHITE  # the light on the things
  dark_tint: RGB = IN_THE_DARK  # and on them and the backdrop after sunset
  moon: bool = True  # after dark
  sun: float = 70.0  # px right of the middle
  air: float = 1.0  # how much sunrise, sunset and rain there is
  sea: bool = False  # right of the road
  lights: bool = False  # in the northern sky
  earth: bool = False
  falling: str = ""  # "snow" or "leaves"

  @property
  def by_day(self) -> bool:
    """Whether there is a day at all. The others are at night, whatever time it is, so the real clouds do not go with them."""
    return self.look.stars < 0.5


def along(*things: Thing, every: float) -> Row:
  return Row(things, things, every)


def rocks(tone: RGB, shade: RGB, size: tuple[float, float], away: tuple[float, float]) -> Thing:
  return Thing(rock(tone, shade), 3.2, 1.5, size, away)


def tree(*tones: RGB) -> Thing:
  return Thing(leafy(*tones), 4.8, 7.4)


GOLDEN = blend(DAY, SUNSET, 0.62)
STILL_LIT = (214, 214, 226)

WORLDS = {
  "mountains": World(
    replace(DAY, ground=(74, 112, 76), top=(40, 104, 190), low=(190, 220, 240)), paint_mountains,
    (along(Thing(pine(False), 4.4, 8.8), every=15),)),
  "coast": World(
    replace(SUNSET, ground=(112, 78, 72), low=(255, 126, 78), top=(74, 44, 118), road=(44, 34, 48), height=1.15), paint_coast,
    (Row((Thing(palm, 6.4, 10.2, away=(6.2, 9.7)),), (Thing(palm, 6.4, 10.2, away=(0.9, 1.4)),), every=26),),
    tint=(255, 214, 200), sun=150, sea=True),
  "desert": World(
    replace(GOLDEN, ground=(196, 122, 78), low=(255, 206, 150), top=(86, 126, 190), road=(82, 68, 72), edge=(250, 226, 190), height=1.9),
    paint_desert, (along(Thing(cactus, 2.8, 4.6, (0.8, 1.5), (4.9, 10.4)), rocks((176, 98, 70), (128, 62, 56), (0.6, 1.4), (5.1, 10.6)),
                         Thing(cactus, 2.8, 4.6, (0.7, 1.1), (8.4, 17.4)), every=19),)),
  "fall": World(
    replace(GOLDEN, ground=(150, 116, 60), low=(255, 214, 160), top=(98, 142, 196), road=(70, 62, 68), height=2.2), paint_fall,
    (along(tree((214, 92, 36), (238, 146, 44)), tree((186, 50, 38), (220, 90, 44)), tree((236, 186, 66), (214, 146, 44)), every=14),), falling="leaves"),
  "city": World(
    replace(NIGHT, low=(66, 40, 96), top=(8, 8, 26), ground=(34, 32, 52), road=(26, 26, 40), edge=(150, 146, 180), stars=0.7), paint_city,
    (Row(*[tuple(Thing(building(i, wall), 12.4, 23, (0.7, 1.15), (15.2, 18.2)) for i, wall in enumerate(((44, 40, 78), (58, 42, 72), (36, 44, 80))))] * 2,
         every=15, solid=True),
     Row((Thing(lamp(1), 6.2, 10.0, (1, 1), (1.2, 1.2)),), (Thing(lamp(-1), 6.2, 10.0, (1, 1), (1.2, 1.2)),), every=30)),
    dark_tint=STILL_LIT, moon=False, air=0.9),
  "winter": World(
    replace(NIGHT, top=(6, 12, 40), low=(34, 60, 104), ground=(150, 168, 208), road=(48, 54, 78), edge=(206, 218, 240), dash=WHITE), paint_winter,
    (along(Thing(pine(True), 4.4, 8.8), every=15),), tint=(150, 166, 214), moon=False, air=0.8, lights=True, falling="snow"),
  "moon": World(
    replace(NIGHT, top=(2, 2, 6), low=(6, 6, 12), ground=(148, 148, 154), road=(92, 92, 100), edge=(236, 236, 240), dash=WHITE), paint_moon,
    (along(rocks((176, 176, 182), (96, 96, 104), (0.7, 1.8), (4.6, 15.6)), rocks((160, 160, 166), (86, 86, 94), (0.4, 1.0), (3.6, 9.1)),
           *[rocks((168, 168, 174), (90, 90, 98), (0.5, 1.5), (5.6, 16.6))] * 6, Thing(flag, 2.4, 3.2, (1, 1), (4.2, 5.2)), every=16),),
    moon=False, air=0.0, earth=True),
}


def after_dark(look: Look) -> Look:
  """The same place at night, so dark that it does not blind you."""
  kept = {"top": 0.12, "low": 0.14, "ground": 0.20, "road": 0.25, "edge": 0.25, "dash": 0.25}
  colors = {name: mix(getattr(NIGHT, name), getattr(look, name), share) for name, share in kept.items()}
  return replace(NIGHT, **colors, stars=max(look.stars, 0.9))


@dataclass(frozen=True)
class Light:
  """The light outside."""
  darkness: float = 0.0  # 0 by day, 1 at night
  sun: float | None = None  # degrees above the horizon, None when nobody knows
  climbing: bool = False  # before noon
  rain: float = 0.0  # up to 1
  clouds: float = 0.0  # how much of the sky they cover, up to 1

  @property
  def overcast(self) -> float:
    """How gray the day is. Single clouds do not change that."""
    return smooth((self.clouds - 0.4) / 0.5)


# from a while before sunset until the end of dusk, by how high the sun is, and the same for the morning, from the bottom to the top.
# How much of it there is, the sky at its top and at the horizon, the glow around the sun, and the light on everything below
SUN_AT = (-9.0, -6.0, -3.0, 0.0, 4.0, 10.0)
HOW_MUCH = (0.0, 0.7, 1.0, 1.0, 0.85, 0.0)
EVENING = (((8, 8, 26), (20, 18, 54), (50, 34, 98), (88, 62, 138), (92, 104, 172), (70, 110, 180)),
           ((30, 20, 54), (112, 58, 112), (236, 92, 118), (255, 132, 78), (255, 196, 118), (255, 214, 150)),
           ((110, 40, 90), (150, 60, 110), (240, 84, 96), (255, 120, 60), (255, 196, 110), (255, 226, 170)),
           ((240, 226, 250), (236, 214, 240), (246, 198, 204), (255, 206, 172), (255, 230, 198), WHITE))
MORNING = (((8, 10, 30), (24, 28, 72), (56, 62, 128), (96, 112, 180), (98, 146, 208), (80, 130, 200)),
           ((26, 24, 58), (100, 74, 130), (240, 134, 146), (255, 172, 138), (255, 218, 168), (255, 228, 190)),
           ((100, 50, 100), (150, 80, 130), (246, 120, 124), (255, 160, 110), (255, 214, 150), (255, 236, 190)),
           ((236, 228, 250), (230, 216, 244), (244, 206, 214), (255, 216, 194), (255, 236, 214), WHITE))


def low_sun(world: World, light: Light) -> tuple[float, RGB, RGB, RGB, RGB]:
  """What the sun does to the sky while it is low: see above."""
  if light.sun is None:
    return 0.0, WHITE, WHITE, WHITE, WHITE
  sun = light.sun

  def now(steps) -> RGB:
    red, green, blue = (float(np.interp(sun, SUN_AT, [step[c] for step in steps])) for c in range(3))
    return red, green, blue
  top, low, glow, below = MORNING if light.climbing else EVENING
  return float(np.interp(sun, SUN_AT, HOW_MUCH)) * world.air, now(top), now(low), now(glow), now(below)


def _through(light: RGB, tint: RGB, strength: float) -> RGB:
  """A color in a colored light."""
  return mix(tint, (tint[0] * light[0] / 255, tint[1] * light[1] / 255, tint[2] * light[2] / 255), strength)


def _gray(tint: RGB, light: float) -> RGB:
  """The color of a rain cloud that is as bright as this."""
  bright = (0.30 * tint[0] + 0.59 * tint[1] + 0.11 * tint[2]) * light
  return bright * 0.94, bright * 0.99, bright * 1.09


def look_of(world: World, light: Light) -> Look:
  look = blend(world.look, after_dark(world.look), light.darkness)
  strength, top, low, glow, below = low_sun(world, light)
  if strength > 0:
    height = look.height
    if world.look.height > 0 and light.sun is not None:  # where it does not show by day, it does not come out in the evening either
      height = float(np.interp(light.sun, (-1.5, 0.0, 10.0), (-0.5, 0.45, world.look.height)))
    look = replace(look, top=mix(look.top, top, strength), low=mix(look.low, low, strength), glow=mix(look.glow, glow, strength),
                   sun=mix(look.sun, mix(glow, WHITE, 0.45), strength), ground=_through(below, look.ground, strength),
                   road=_through(below, look.road, strength), height=height, shine=look.shine + (0.85 - look.shine) * strength,
                   stars=look.stars * (1 - 0.7 * strength))
  if (gray := light.overcast * world.air) > 0:
    look = replace(look, top=mix(look.top, _gray(look.top, 0.95), 0.90 * gray), low=mix(look.low, _gray(look.low, 0.86), 0.85 * gray),
                   ground=mix(look.ground, _gray(look.ground, 0.85), 0.30 * gray), road=mix(look.road, _gray(look.road, 0.90), 0.40 * gray),
                   shine=look.shine * (1 - gray) ** 2, stars=look.stars * (1 - gray))
  if (rain := light.rain * world.air) > 0:
    clouds = math.sqrt(rain)  # even a little rain comes from a gray sky
    look = replace(look, top=mix(look.top, _gray(look.top, 0.95), 0.92 * clouds), low=mix(look.low, _gray(look.low, 0.72), 0.88 * clouds),
                   ground=mix(look.ground, _gray(look.ground, 0.72), 0.55 * rain), road=mix(look.road, _gray(look.road, 0.62), 0.80 * rain),
                   shine=look.shine * (1 - clouds) ** 2, stars=look.stars * (1 - clouds))
  return look


def in_light(world: World, light: Light, tint: RGB) -> RGB:
  """A color with the low sun, the clouds or the rain on it."""
  strength, *_, below = low_sun(world, light)
  dull = _through((214, 220, 230), _through(below, tint, strength), light.overcast * world.air)
  return _through((190, 200, 216), dull, light.rain * world.air)


def light_on_clouds(look: Look) -> tuple[RGB, RGB]:
  """What the single clouds and the sheet are tinted with: some of the sky's color, and as bright as that."""
  most = max(look.low)
  bright = mix((look.low[0] * 235 / most, look.low[1] * 235 / most, look.low[2] * 235 / most), WHITE, 0.62)
  strength = min(1.0, 0.12 + most / 255)
  gray = mix(_gray(look.low, 1.0), look.low, 0.35)
  return (bright[0] * strength, bright[1] * strength, bright[2] * strength), (min(255, 1.15 * gray[0]), min(255, 1.15 * gray[1]), min(255, 1.15 * gray[2]))


def light_on(world: World, light: Light) -> tuple[RGB, RGB]:
  """What the backdrop and the things beside the road are tinted with."""
  dark = (world.dark_tint[0] / 255, world.dark_tint[1] / 255, world.dark_tint[2] / 255)
  things = (world.tint[0] * dark[0], world.tint[1] * dark[1], world.tint[2] * dark[2])
  return (in_light(world, light, mix(WHITE, world.dark_tint, light.darkness)), in_light(world, light, mix(world.tint, things, light.darkness)))


def next_world(seen: str | None) -> tuple[str, str]:
  """A world for a new drive, and what to remember for the one after it. All of them get their turn before any of them comes back."""
  before = [name for name in (seen or "").split(",") if name in WORLDS]
  if len(set(before)) == len(WORLDS):
    before = before[-1:]  # not the same one twice in a row
  name = random.choice([name for name in WORLDS if name not in before])
  return name, ",".join([*before, name])


def paint_backdrop(world: World, scale: int) -> np.ndarray:
  canvas = Canvas(ROUND, HIGH, FINE * scale, around=True)
  world.backdrop(canvas, world.look)
  return canvas.pixels(FINE)
