"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A house with a garage at the end of the road, for when you park at home. Its lights come on one after another. In December
it has snow on the roof and colored lights. It is nobody's house in particular.
"""
import math

import raylib_nb as rl

from openpilot.system.ui.sunnypilot.widgets.road_scene import RGB, WHITE, Look, clamp01, color, disc, ellipse, fill, mix, smooth

LAMP = (255, 206, 128)
HOLIDAY = ((255, 74, 66), (76, 222, 112), (255, 204, 84), (88, 156, 255))
LIGHTS_ON = {"garage": 1.55, "porch": 1.85, "living": 2.15, "kitchen": 2.4, "left": 2.65, "right": 2.85}  # seconds
HOLIDAY_ON = 2.3


class House:
  """In pixels of the 536 wide screen for the nearest it gets, from the middle of the garage door. y goes up from the ground."""

  def __init__(self, x: float, y: float, size: float, look: Look, t: float, holiday: bool):
    """t is in seconds, for the lights."""
    self.x, self.y, self.size, self.t, self.holiday = x, y, size, t, holiday
    self.dark = clamp01(look.stars * 1.2)
    self.wall = mix(mix(look.near, (238, 214, 206), 0.34), (46, 42, 70), self.dark)
    self.side = mix(self.wall, look.near, 0.30)
    self.roof = mix(mix(look.near, (20, 10, 26), 0.35), (30, 27, 52), self.dark)
    self.tiles = mix(mix((236, 224, 238), (150, 158, 196), self.dark), self.roof, 0.10) if holiday else self.roof  # snow on the roof
    self.trim = mix(mix(self.wall, WHITE, 0.45), (92, 88, 124), self.dark)

  def at(self, x: float, y: float) -> rl.Vector2:
    return rl.Vector2(self.x + x * self.size, self.y - y * self.size)

  def shape(self, points: list[tuple[float, float]], tint: RGB, alpha: float = 1.0) -> None:
    fill([self.at(*p) for p in points], color(tint, alpha))

  def box(self, left: float, low: float, right: float, high: float, tint: RGB, alpha: float = 1.0) -> None:
    self.shape([(left, low), (right, low), (right, high), (left, high)], tint, alpha)

  def lit(self, name: str) -> float:
    since = self.t - LIGHTS_ON[name]
    return smooth(since / 0.22) * (1 - 0.35 * math.sin(math.pi * clamp01((since - 0.10) / 0.22)))  # a short dip, like a real lamp

  def glow(self, x: float, y: float, radius: float, strength: float) -> None:
    if strength > 0.01:
      rl.draw_circle_gradient(self.at(x, y), radius * self.size, color(LAMP, strength), color(LAMP, 0))

  def window(self, name: str, x: float, y: float, w: float, h: float) -> None:
    on = self.lit(name)
    self.glow(x, y, 34, 0.34 * on)
    self.box(x - w / 2 - 1.8, y - h / 2 - 1.8, x + w / 2 + 1.8, y + h / 2 + 1.8, self.trim)
    self.box(x - w / 2, y - h / 2, x + w / 2, y + h / 2, mix(mix(self.roof, (90, 96, 130), 0.25), LAMP, on))
    self.box(x - w / 2, y - h / 2, x + w / 2, y - h / 2 + h * 0.4, (255, 176, 88), 0.35 * on)  # warmer towards the bottom
    self.box(x - 0.7, y - h / 2, x + 0.7, y + h / 2, self.trim)
    self.box(x - w / 2, y - 0.7, x + w / 2, y + 0.7, self.trim)

  def tree(self, x: float, tall: float) -> None:
    leaf = mix(self.roof, (24, 44, 44), 0.55)
    self.box(x - 1.8, 0, x + 1.8, 10, self.roof)
    for i, (low, wide) in enumerate(((0.12, 0.30), (0.38, 0.24), (0.62, 0.17))):
      self.shape([(x - wide * tall, low * tall), (x + wide * tall, low * tall), (x, (0.62 + 0.19 * i) * tall)], mix(leaf, WHITE, 0.03 * i))
    if self.holiday:
      for i in range(9):
        up = 0.16 + 0.085 * i
        self.bulb(x + math.sin(i * 2.4) * 0.25 * tall * (1 - up), up * tall, i)

  def bulb(self, x: float, y: float, i: int) -> None:
    on = smooth((self.t - HOLIDAY_ON - 0.03 * (i % 30)) / 0.2) * (0.72 + 0.28 * math.sin(self.t * 3.2 + i * 1.9))
    if on > 0.02:
      tint = HOLIDAY[i % len(HOLIDAY)]
      at = self.at(x, y)
      for radius, strength in ((5.2, 0.12), (3.2, 0.22)):  # dozens of them, so a glow of two flat discs will do
        disc(at.x, at.y, radius * self.size, color(tint, strength * on))
      disc(at.x, at.y, 1.5 * self.size, color(mix(tint, WHITE, 0.25), on))

  def string(self, a: tuple[float, float], b: tuple[float, float], first: int, count: int) -> None:
    for i in range(count):
      k = i / (count - 1)
      self.bulb(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k - 1.6, first + i)

  def spill(self, x: float, y: float, wide: float, deep: float, on: float) -> None:
    """Light on the ground, softer towards the edge."""
    if on > 0.02:
      spot = self.at(x, y)
      for i in range(7):
        grow = 1.15 - 0.15 * i
        ellipse(spot.x, spot.y, wide * grow * self.size, deep * grow * self.size, color(LAMP, 0.032 * on), steps=28)

  def draw(self) -> None:
    self.tree(-196, 74)
    self.tree(84, 58)

    # the chimney, and the main part with two floors
    self.box(-78, 70, -66, 104, self.side)
    self.box(-80, 102, -64, 106, self.roof)
    self.box(-172, 0, -48, 62, self.wall)
    self.shape([(-181, 60), (-39, 60), (-60, 92), (-160, 92)], self.tiles)
    self.box(-172, 30.4, -48, 31.8, self.side)
    # the garage in front of it, with its own gable
    self.box(-52, 0, 52, 44, self.wall)
    self.shape([(-60, 42), (60, 42), (0, 76)], self.tiles)
    self.shape([(-46, 44), (46, 44), (0, 69)], self.wall)

    on = self.lit("garage")
    self.box(-41, 0, 41, 36, self.trim)
    self.box(-38, 0, 38, 33.5, mix(self.side, WHITE, 0.16 * (1 - 0.5 * self.dark)))
    for i in range(1, 4):
      self.box(-38, i * 8.4 - 0.5, 38, i * 8.4 + 0.5, self.roof, 0.42)
    for i in range(4):
      self.box(-33 + i * 17.5, 26.6, -20 + i * 17.5, 31.6, mix(self.roof, LAMP, on))
    for x in (-46.5, 46.5):  # a lamp on each side of the door
      self.glow(x, 29, 26, 0.55 * on)
      self.box(x - 1.6, 26, x + 1.6, 32, mix(self.roof, (255, 236, 200), on))

    porch = self.lit("porch")
    self.glow(-68, 26, 30, 0.45 * porch)
    self.box(-76, 0, -60, 27, self.trim)
    self.box(-74.4, 0, -61.6, 25.4, mix((112, 40, 48), (150, 62, 56), porch * 0.6))
    self.box(-71.6, 16.5, -64.4, 22.6, mix(self.roof, LAMP, porch))
    self.window("living", -110, 15.5, 28, 17)
    self.window("kitchen", -150, 15.5, 18, 17)
    self.window("left", -146, 46, 19, 16)
    self.window("right", -96, 46, 19, 16)
    if self.holiday:
      self.string((-180, 60), (-62, 60), 0, 20)
      self.string((-59, 42), (0, 75.5), 20, 11)
      self.string((0, 75.5), (59, 42), 31, 11)

    # light on the ground in front
    for name, x, wide in (("living", -114, 40), ("kitchen", -156, 26), ("porch", -72, 24)):
      self.spill(x, -5, wide, 6, self.lit(name))
    self.spill(0, -9, 70, 11, on)
