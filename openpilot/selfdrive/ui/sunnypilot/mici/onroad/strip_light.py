"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Light on the edge of the comma four's status strip.

When openpilot starts steering a light runs along the strip, and when it stops the edge fades out in white. In a car with
its own look the edge also keeps that car's color. The strip's icons still say who is in control: green, white or dim.

While you signal, the light runs from the middle to that side, at about the pace of the blinker. When sunnypilot notices
that the light turned green or the car ahead left, the edge pulses twice.

In a hybrid the edge is bright blue while the engine is off, and faint once it runs.

The strip gives way to the stock screen while an alert shows, and this goes with it. Only the lane change prompt keeps it.
"""
import math

import numpy as np
import raylib_nb as rl

from openpilot.system.ui.sunnypilot.widgets.road_scene import RGB, WHITE, clamp01, color, mix, smooth

GREEN = (0, 255, 64)  # the stock engaged green

MARGIN = 12  # pixels around the strip that the light reaches
ACCENT_STRENGTH = 0.62  # of a car's own color
SWEEP_SECONDS = 0.75
AFTERGLOW, AFTERGLOW_START, AFTERGLOW_SECONDS = 0.55, 0.45, 0.9
FADE, FADE_SECONDS = 0.5, 0.9
STALE_SECONDS = 0.5  # not drawn for this long, for example behind an alert: what changed meanwhile is old news

ELECTRIC = (40, 208, 255)
WITH_ENGINE, ON_BATTERY = 0.20, 1.0  # how strong the edge of a hybrid is
ELECTRIC_ON, ELECTRIC_OFF, ELECTRIC_FLOW = 0.7, 0.9, 0.95  # seconds to light up, to fade, and for the light that runs along
ELECTRIC_HALO = 0.42

FLOW_PERIOD, FLOW_RUN = 0.86, 0.66  # seconds from one run to the side to the next, and how long each takes
PULSE_PERIOD, PULSES = 0.62, 2

BAND = 62  # how wide the light that runs along is
BAND_REACH = 150  # it is gone this far from its middle


class SteeringLight:
  """How the edge is lit, from when steering turned on and off."""

  def __init__(self):
    self._on: bool | None = None
    self._changed = float("-inf")
    self._last = float("-inf")

  def update(self, now: float, on: bool) -> None:
    if self._on is None or now - self._last > STALE_SECONDS:
      self._on, self._changed = on, float("-inf")
    elif on != self._on:
      self._on, self._changed = on, now
    self._last = now

  def light(self, now: float, accent: RGB | None, glow: bool, accent_strength: float = ACCENT_STRENGTH) -> tuple[RGB, float, float | None]:
    """The color of the edge, how strong it is all the way round, and how far along the running light is, 0 to 1."""
    since = now - self._changed
    tint, strength, sweep = accent or GREEN, accent_strength if accent else 0.0, None
    if not glow:
      return tint, strength, None
    if self._on:
      if since < SWEEP_SECONDS:
        sweep = since / SWEEP_SECONDS
      after = AFTERGLOW * smooth(since / 0.4) * (1 - smooth((since - AFTERGLOW_START) / AFTERGLOW_SECONDS))
      return tint, max(strength, after), sweep
    fade = 1 - smooth(since / FADE_SECONDS)
    return mix(tint, WHITE, fade) if accent else WHITE, max(strength, FADE * fade), None


class ElectricLight:
  """How far the edge has gone over to electric, from whether the engine is off. None is a car without that, or not known yet."""

  def __init__(self):
    self._off: bool | None = None
    self._since = self._last = float("-inf")
    self._known = self._level = 0.0

  def update(self, now: float, off: bool | None) -> None:
    dt = now - self._last
    if dt > STALE_SECONDS:  # behind an alert, for example: what changed meanwhile is old news
      dt = float("inf")
    elif off and self._off is False:
      self._since = now
    if off is not None:
      self._level = clamp01(self._level + (dt / ELECTRIC_ON if off else -dt / ELECTRIC_OFF))
    self._known = clamp01(self._known + (dt if off is not None else -dt) / ELECTRIC_ON)
    self._off, self._last = off, now

  @property
  def level(self) -> float:
    """0 to 1: how bright the electric light is."""
    return smooth(self._level) * smooth(self._known)

  def edge(self, accent: RGB | None) -> tuple[RGB | None, float]:
    """The color of the edge and its strength, starting from the car's own color."""
    known, level = smooth(self._known), smooth(self._level)
    if known <= 0 or (accent is None and level <= 0):
      return accent, ACCENT_STRENGTH
    own = ACCENT_STRENGTH if accent else 0.0
    faint = WITH_ENGINE if accent else 0.0
    strength = own + (faint + (ON_BATTERY - faint) * level - own) * known
    return mix(accent or ELECTRIC, ELECTRIC, level * known), strength

  def flow(self, now: float) -> float | None:
    """How far the light is on its way to both sides, 0 to 1, right after the engine went off."""
    along = (now - self._since) / ELECTRIC_FLOW
    return along if self._off and 0 <= along < 1 else None


def pulse(age: float) -> float:
  """How bright the edge is this many seconds after a notice, 0 to 1."""
  if not 0 <= age < PULSES * PULSE_PERIOD:
    return 0.0
  return math.sin(math.pi * (age % PULSE_PERIOD) / PULSE_PERIOD) ** 2


class SignalLight:
  """Which way the light runs: the side you signal, and the side you are moving to until the lane change is over."""

  def __init__(self):
    self.side = 0  # -1 to the left, 1 to the right
    self._since = 0.0

  def update(self, now: float, left: bool, right: bool, changing_lanes: bool) -> None:
    if left != right:
      side = 1 if right else -1
    else:
      side = self.side if changing_lanes and not left else 0  # both at once are the hazard lights
    if side != self.side:
      self.side, self._since = side, now

  def progress(self, now: float) -> float | None:
    """How far to the side the light is, 0 to 1. None between two runs."""
    along = ((now - self._since) % FLOW_PERIOD) / FLOW_RUN
    return along if self.side and along < 1 else None


class EdgeLight:
  """The pixels of the light, for a strip of one size.

  It is drawn on every frame, so it does no more than it has to: the edge is one channel, colored while it is drawn, and
  the running light is worked out for the top half only, which the bottom half mirrors."""

  def __init__(self, width: int, height: int):
    self.width, self.height = width, height
    self.w, self.h = width + 2 * MARGIN, height + 2 * MARGIN
    self._half = (self.h + 1) // 2
    yy, xx = np.mgrid[:self._half, :self.w].astype(np.float32) + 0.5 - MARGIN
    radius = height / 2
    distance = np.hypot(xx - np.clip(xx, radius, width - radius), yy - radius) - radius  # to the edge of the strip, negative inside
    self._x = xx[0]
    rim = np.exp(-(distance / 1.7) ** 2)
    halo = np.where(distance > 0, np.exp(-np.maximum(distance, 0) / 4.5) * 0.55, np.exp(np.minimum(distance, 0) / 7) * 0.40)
    self._light = rim + halo

    # the running light is whiter on the rim. These are the pixels where that makes a difference, from left to right
    columns, rows = np.nonzero(rim.T > 1e-8)
    self._rim_at, self._rim = (rows, columns), rim[rows, columns]
    self._rim_from = np.searchsorted(columns, np.arange(self.w + 1))  # where each column starts among them

    self._edge = np.ascontiguousarray(self._mirrored((255 * np.clip(rim + halo * 0.6, 0, 1)).astype(np.uint8)))
    self._band_w = min(2 * BAND_REACH, self.w)
    self._band = rl.load_texture_from_image(rl.Image(None, self._band_w, self.h, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))

  def _mirrored(self, top: np.ndarray) -> np.ndarray:
    return np.concatenate([top, top[:self.h - self._half][::-1]])

  def draw(self, x: float, y: float, tint: RGB, strength: float, sweep: float | None) -> None:
    """x and y are the top left corner of the strip."""
    if strength > 0.01:
      rl.cpu.target_raylib()
      rl.cpu.blit(self._edge, self.w, self.h, self.w, True, rl.Rectangle(0, 0, self.w, self.h),
                  rl.Rectangle(x - MARGIN, y - MARGIN, self.w, self.h), rl.Vector2(0, 0), 0.0, color(tint, strength), False)
    if sweep is not None:
      left, pixels = self.band_pixels(tint, sweep)
      rl.update_texture(self._band, pixels)
      rl.draw_texture_ex(self._band, rl.Vector2(x - MARGIN + left, y - MARGIN), 0.0, 1.0, rl.WHITE)

  def band_pixels(self, tint: RGB, sweep: float) -> tuple[int, np.ndarray]:
    """The running light, and how far from the left it goes. Only the part that is lit is worked out."""
    left, top = self._top_half(tint, sweep)
    return left, self._mirrored(top)

  def _top_half(self, tint: RGB, sweep: float) -> tuple[int, np.ndarray]:
    at = -60 + (self.width + 120) * sweep
    left = int(np.clip(round(at + MARGIN - self._band_w / 2), 0, self.w - self._band_w))
    part = slice(left, left + self._band_w)
    band = np.exp(-((self._x[part] - at) / BAND) ** 2)

    top = np.empty((self._half, self._band_w, 4), dtype=np.uint8)
    top[:] = (*(int(c) for c in tint), 0)
    top[..., 3] = 255 * np.minimum(self._light[:, part] * band, 1)

    rim = slice(self._rim_from[left], self._rim_from[left + self._band_w])
    rows, columns = self._rim_at[0][rim], self._rim_at[1][rim] - left
    white = (self._rim[rim] * band[columns] * 0.55)[:, None]
    top[rows, columns, :3] = np.array(tint, dtype=np.float32) * (1 - white) + 255 * white
    return left, top

  def draw_flow(self, x: float, y: float, tint: RGB, side: int, progress: float, strength: float = 1.0) -> None:
    """The light on its way from the middle to one side."""
    left, pixels = self.flow_pixels(tint, side, progress, strength)
    rl.update_texture(self._band, pixels)
    for _ in range(2):  # twice, for a light that also shows on a bright road
      rl.draw_texture_ex(self._band, rl.Vector2(x - MARGIN + left, y - MARGIN), 0.0, 1.0, rl.WHITE)

  def flow_pixels(self, tint: RGB, side: int, progress: float, strength: float = 1.0) -> tuple[int, np.ndarray]:
    left, top = self._top_half(tint, 0.5 + side * (0.62 * smooth(progress) - 0.04))
    this_side = np.clip(1 + side * (self._x[left:left + self._band_w] - self.width / 2) / 70, 0, 1)  # nothing on the other one
    comes_and_goes = smooth(progress / 0.25) * (1 - smooth((progress - 0.8) / 0.2))
    top[..., 3] = top[..., 3] * this_side * comes_and_goes * strength
    return left, self._mirrored(top)

  def draw_pulse(self, x: float, y: float, tint: RGB, strength: float) -> None:
    """A wider halo around the strip, which also shows from the corner of your eye."""
    for grow in (3, 6, 9):
      halo = rl.Rectangle(x - grow, y - grow, self.width + 2 * grow, self.height + 2 * grow)
      rl.draw_rectangle_rounded_lines_ex(halo, 1.0, 24, 3, color(tint, 0.34 * strength * (1 - grow / 12)))
