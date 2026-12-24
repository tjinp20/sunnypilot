"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Paints the shapes of states for the comma four, with numpy only. It takes a moment, so do it in a thread of its own.
"""
import math
from collections.abc import Callable, Iterable

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.states import STATES, Outlines

Box = tuple[float, float, float, float]  # west, south, east, north
Tint = tuple[float, float, float]

FINER = 3  # painted this much larger each way, then averaged
FAR_AWAY = ("AK", "HI")  # a map with one of these next to any other state would be mostly ocean
MARGIN = 0.12
LEAST_DEGREES = 3.4  # north to south. Closer than that a small state is a map of nothing
LAND, BORDER, LIT_BORDER = (44, 46, 62), (84, 88, 112), (250, 246, 236)


def bounds(outlines: Outlines, codes: Iterable[str]) -> Box:
  rings = [ring for code in codes for ring in outlines[code]]
  west, south = np.min([ring.min(axis=0) for ring in rings], axis=0)
  east, north = np.max([ring.max(axis=0) for ring in rings], axis=0)
  return float(west), float(south), float(east), float(north)


def largest_part(outlines: Outlines, code: str) -> Outlines:
  """The mainland alone, for a small picture."""
  def size(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
  rings = outlines[code]
  most = max(size(ring) for ring in rings)
  return {code: [ring for ring in rings if size(ring) > 0.04 * most and np.ptp(ring[:, 0]) < 180]}


def map_box(outlines: Outlines, visited: list[str]) -> Box:
  """Around every state you have been to, with a bit of the ones next to them."""
  codes = [code for code in visited if code in outlines and code not in FAR_AWAY] or [code for code in visited if code in outlines][-1:]
  west, south, east, north = bounds({code: rings for c in codes for code, rings in largest_part(outlines, c).items()}, codes)
  tall = max((north - south) * (1 + 2 * MARGIN), LEAST_DEGREES)
  wide = (east - west) * (1 + 2 * MARGIN)
  x, y = (west + east) / 2, (south + north) / 2
  return x - wide / 2, y - tall / 2, x + wide / 2, y + tall / 2


def fitted(box: Box, width: float, height: float) -> Callable[[np.ndarray], np.ndarray]:
  """Longitudes and latitudes to pixels, with the box in the middle of the picture."""
  west, south, east, north = box
  squeeze = math.cos(math.radians((south + north) / 2))
  k = min(width / ((east - west) * squeeze), height / (north - south))
  left, top = (width - (east - west) * squeeze * k) / 2, (height - (north - south) * k) / 2
  return lambda ring: np.stack([left + (ring[:, 0] - west) * squeeze * k, top + (north - ring[:, 1]) * k], axis=1)


def cover(rings: list[np.ndarray], width: int, height: int) -> np.ndarray:
  """Which pixels are inside, by the even-odd rule. Rings are in pixels."""
  turns = np.zeros((height, width + 1), np.int32)
  for ring in rings:
    x, y = ring[:, 0], ring[:, 1] - 0.5
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    first = np.clip(np.ceil(np.minimum(y, y2)), 0, height).astype(int)
    count = np.clip(np.ceil(np.maximum(y, y2)), 0, height).astype(int) - first
    edge = np.repeat(np.arange(len(x)), count)
    row = np.arange(len(edge)) - np.repeat(np.cumsum(count) - count, count) + first[edge]
    at = x[edge] + (row - y[edge]) * (x2[edge] - x[edge]) / (y2[edge] - y[edge])
    np.add.at(turns, (row, np.clip(np.ceil(at - 0.5), 0, width).astype(int)), 1)
  return np.cumsum(turns[:, :width], axis=1) % 2 == 1


def thinner(mask: np.ndarray, by: int) -> np.ndarray:
  for _ in range(by):
    grown = np.pad(mask, 1, mode="edge")
    mask = mask & grown[:-2, 1:-1] & grown[2:, 1:-1] & grown[1:-1, :-2] & grown[1:-1, 2:]
  return mask


def average(picture: np.ndarray) -> np.ndarray:
  h, w = picture.shape[0] // FINER, picture.shape[1] // FINER
  return picture.reshape(h, FINER, w, FINER, -1).mean(axis=(1, 3))


def paint(outlines: Outlines, tints: dict[str, tuple[Tint, Tint]], box: Box, width: int, height: int, border: Tint, border_width: float) -> np.ndarray:
  """These states as RGBA pixels. Each has two colors, from its left to its right."""
  w, h = width * FINER, height * FINER
  place = fitted(box, w, h)
  out = np.zeros((h, w, 4), np.float32)  # with the colors already multiplied by alpha, so the average is right
  for code, (left, right) in tints.items():
    rings = [place(ring) for ring in outlines[code]]
    low, high = np.min([r.min(axis=0) for r in rings], axis=0), np.max([r.max(axis=0) for r in rings], axis=0)
    if high[0] < 0 or high[1] < 0 or low[0] > w or low[1] > h:
      continue
    x, y = (max(0, int(v) - 1) for v in low)  # only the part of the picture it is in
    x2, y2 = min(w, int(high[0]) + 2), min(h, int(high[1]) + 2)
    mask = cover([ring - (x, y) for ring in rings], x2 - x, y2 - y)
    edge = mask & ~thinner(mask, max(1, round(border_width * FINER)))
    share = np.clip(((np.arange(x, x2) - low[0]) / max(high[0] - low[0], 1) - 0.15) / 0.7, 0, 1)[:, None]
    row = np.array(left, np.float32) * (1 - share) + np.array(right, np.float32) * share
    part = out[y:y2, x:x2]
    part[mask] = np.column_stack([row, np.full(len(row), 255, np.float32)])[np.nonzero(mask)[1]]
    part[edge] = (*border, 255)
  small = average(out)
  small[..., :3] *= 255 / np.maximum(small[..., 3:], 1)
  return np.ascontiguousarray(small.clip(0, 255).astype(np.uint8))


def flag_shape(outlines: Outlines, code: str, width: int, height: int, scale: int) -> np.ndarray:
  """One state in its own two colors, for the welcome."""
  shape = largest_part(outlines, code)
  return paint(shape, {code: STATES[code].colors}, bounds(shape, [code]), width * scale, height * scale, LIT_BORDER, 0.55 * scale)


def _soft_edge(size: int, first: float, last: float) -> np.ndarray:
  """0 at both ends, 1 between: the land goes on, so the picture should not end in a straight cut."""
  at = np.arange(size) + 0.5
  ramp = np.clip(np.minimum(at / first, (size - at) / last), 0, 1)
  return ramp * ramp * (3 - 2 * ramp)


def map_layers(outlines: Outlines, visited: list[str], new: list[str], width: int, height: int, scale: int) -> list[np.ndarray]:
  """The land, the states you had been to, and then one layer for each new one."""
  box, w, h = map_box(outlines, visited), width * scale, height * scale

  def lit(codes: list[str]) -> np.ndarray:
    tints: dict[str, tuple[Tint, Tint]] = {code: (STATES[code].colors[0], STATES[code].colors[0]) for code in codes if code in outlines}
    return paint(outlines, tints, box, w, h, LIT_BORDER, 0.5 * scale)
  land = paint(outlines, dict.fromkeys(outlines, (LAND, LAND)), box, w, h, BORDER, 0.35 * scale)
  land[..., 3] = land[..., 3] * _soft_edge(w, 44 * scale, 12 * scale) * _soft_edge(h, 12 * scale, 12 * scale)[:, None]
  return [land, lit([code for code in visited if code not in new]), *(lit([code]) for code in new)]
