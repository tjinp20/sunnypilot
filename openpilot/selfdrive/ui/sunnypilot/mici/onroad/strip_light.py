"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Light on the edge of the comma four's status strip.

When openpilot starts steering a light runs along the strip, and when it stops the edge fades out in white. In a car with
its own look the edge also keeps that car's color. The strip's icons still say who is in control: green, white or dim.

The strip gives way to the stock screen while an alert shows, and this goes with it.
"""
import numpy as np
import raylib_nb as rl

from openpilot.system.ui.sunnypilot.widgets.road_scene import RGB, WHITE, color, mix, smooth

GREEN = (0, 255, 64)  # the stock engaged green

MARGIN = 12  # pixels around the strip that the light reaches
ACCENT_STRENGTH = 0.62  # of a car's own color
SWEEP_SECONDS = 0.75
AFTERGLOW, AFTERGLOW_START, AFTERGLOW_SECONDS = 0.55, 0.45, 0.9
FADE, FADE_SECONDS = 0.5, 0.9
STALE_SECONDS = 0.5  # not drawn for this long, for example behind an alert: what changed meanwhile is old news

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

  def light(self, now: float, accent: RGB | None, glow: bool) -> tuple[RGB, float, float | None]:
    """The color of the edge, how strong it is all the way round, and how far along the running light is, 0 to 1."""
    since = now - self._changed
    tint, strength, sweep = accent or GREEN, ACCENT_STRENGTH if accent else 0.0, None
    if not glow:
      return tint, strength, None
    if self._on:
      if since < SWEEP_SECONDS:
        sweep = since / SWEEP_SECONDS
      after = AFTERGLOW * smooth(since / 0.4) * (1 - smooth((since - AFTERGLOW_START) / AFTERGLOW_SECONDS))
      return tint, max(strength, after), sweep
    fade = 1 - smooth(since / FADE_SECONDS)
    return mix(tint, WHITE, fade) if accent else WHITE, max(strength, FADE * fade), None


class EdgeLight:
  """The pixels of the light, for a strip of one size."""

  def __init__(self, width: int, height: int):
    self.width, self.height = width, height
    self.w, self.h = width + 2 * MARGIN, height + 2 * MARGIN
    yy, xx = np.mgrid[:self.h, :self.w].astype(np.float32) + 0.5 - MARGIN
    radius = height / 2
    distance = np.hypot(xx - np.clip(xx, radius, width - radius), yy - radius) - radius  # to the edge of the strip, negative inside
    self._x = xx[0]
    self._rim = np.exp(-(distance / 1.7) ** 2)
    self._halo = np.where(distance > 0, np.exp(-np.maximum(distance, 0) / 4.5) * 0.55, np.exp(np.minimum(distance, 0) / 7) * 0.40)

    self._edge = self._texture(self.w)
    alpha = np.clip(self._rim + self._halo * 0.6, 0, 1)
    rl.update_texture(self._edge, np.ascontiguousarray(np.dstack([np.full((self.h, self.w, 3), 255.0), 255 * alpha]).astype(np.uint8)))
    self._band_w = min(2 * BAND_REACH, self.w)
    self._band = self._texture(self._band_w)

  def _texture(self, width: int) -> rl.Texture:
    return rl.load_texture_from_image(rl.Image(None, width, self.h, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))

  def draw(self, x: float, y: float, tint: RGB, strength: float, sweep: float | None) -> None:
    """x and y are the top left corner of the strip."""
    if strength > 0.01:
      rl.draw_texture_ex(self._edge, rl.Vector2(x - MARGIN, y - MARGIN), 0.0, 1.0, color(tint, strength))
    if sweep is not None:
      left, pixels = self.band_pixels(tint, sweep)
      rl.update_texture(self._band, pixels)
      rl.draw_texture_ex(self._band, rl.Vector2(x - MARGIN + left, y - MARGIN), 0.0, 1.0, rl.WHITE)

  def band_pixels(self, tint: RGB, sweep: float) -> tuple[int, np.ndarray]:
    """The running light, and how far from the left it goes. Only the part that is lit is worked out."""
    at = -60 + (self.width + 120) * sweep
    left = int(np.clip(round(at + MARGIN - self._band_w / 2), 0, self.w - self._band_w))
    part = slice(left, left + self._band_w)
    band = np.exp(-((self._x[part] - at) / BAND) ** 2)
    rim = self._rim[:, part]
    white = (rim * band * 0.55)[..., None]
    rgb = np.array(tint, dtype=np.float32) * (1 - white) + 255 * white
    alpha = 255 * np.clip((rim + self._halo[:, part]) * band, 0, 1)
    return left, np.ascontiguousarray(np.dstack([rgb, alpha]).astype(np.uint8))
