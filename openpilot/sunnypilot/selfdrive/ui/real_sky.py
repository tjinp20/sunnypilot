"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

How much of the sky is clouds, for the drawn road.

Two things tell: clouds make a sky uneven, and a gray sky is less blue than a clear one that is as bright. A clear sky is not the same blue
everywhere, near the sun it is nearly white, but it gets there without any steps. While the sun is at the horizon a clear sky is not blue
either, so then only the clouds themselves count.

It is only for the picture on the screen. road_camera_reader.py looks every few seconds, see road_camera.py, and keeps only this one number.
"""
from collections import deque

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.drive_shot import COLUMNS, ROWS, find_sky, small_picture

ENOUGH = 300  # pixels of the small picture that are sky. Between houses or under a bridge there can be less
CLEAR_BLUE = ((0.35, 0.42, 0.55, 0.68, 0.80, 0.90), (0.55, 0.50, 0.39, 0.29, 0.17, 0.08))  # how blue a clear sky is, by how bright it is
GRAY = (0.05, 0.27)  # how much less blue than that it is where clouds begin, and where there is nothing else
UNEVEN = (0.011, 0.030)  # the same for how uneven it is
LOW_SUN = 4.0  # degrees
EVENING = 0.06  # a sky that is less blue than this while the sun is low has the colors of the evening
KEEP, FIRST = 11, 3  # looks, of which the one in the middle counts, and how many it takes at least

Y, X = np.mgrid[:ROWS, :COLUMNS]
SHAPE = np.stack([np.ones(Y.shape), X / COLUMNS, Y / ROWS, (X / COLUMNS) ** 2, X * Y / COLUMNS / ROWS, (Y / ROWS) ** 2], -1)


def inner(sky: np.ndarray) -> np.ndarray:
  """Without what is next to a tree or a wire."""
  out = sky.copy()
  for axis, far in ((0, 1), (1, 1), (1, 2)):
    for step in (-far, far):
      moved = np.roll(sky, step, axis)
      edge = (slice(None),) * axis + (slice(0, step) if step > 0 else slice(step, None),)
      moved[edge] = True
      out &= moved
  return out


def ramp(value: float, ends: tuple[float, float]) -> float:
  return min(1.0, max(0.0, (value - ends[0]) / (ends[1] - ends[0])))


def clouds_in(picture: np.ndarray, sun: float | None) -> float | None:
  """0 for a clear sky up to 1 for a gray one, None when there is not enough of it to see. picture is a small_picture()."""
  sky = inner(find_sky(picture))
  if sky.sum() < ENOUGH:
    return None
  pixels = picture[sky]
  light = pixels.mean(axis=1)
  blue = float(np.median((pixels[:, 2] - pixels[:, 0]) / np.maximum(pixels.max(axis=1), 0.02)))

  shape = SHAPE[sky]
  away = light - shape @ np.linalg.lstsq(shape, light, rcond=None)[0]
  most = 4.5 * float(np.median(np.abs(away))) + 0.002  # a bird or a lamp is not a cloud
  uneven = ramp(float(np.sqrt(np.mean(np.clip(away, -most, most) ** 2)) / light.mean()), UNEVEN)

  gray = ramp(float(np.interp(np.median(light), *CLEAR_BLUE)) - blue, GRAY)
  if sun is not None and sun < LOW_SUN and blue < EVENING:
    gray = 0.0
  return min(1.0, 0.7 * gray + 0.6 * uneven)


class SkyMemory:
  def __init__(self):
    self._looks: deque[float] = deque(maxlen=KEEP)

  def add(self, y: np.ndarray, uv: np.ndarray, sun: float | None) -> float | None:
    """y and uv are the camera picture, as drive_shot.py takes them. None while it is not known."""
    seen = clouds_in(small_picture(y, uv), sun)
    if seen is not None:
      self._looks.append(seen)
    return float(np.median(self._looks)) if len(self._looks) >= FIRST else None
