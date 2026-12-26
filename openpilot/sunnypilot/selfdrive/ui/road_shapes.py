"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The roads that meet yours, as shapes for the drawn road. Working them out takes a while, so it is done once every hundred meters or so,
away from the screen, and the screen only moves them along.
"""
from dataclasses import dataclass

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.road_map import BEHIND, Road

SHOULDER, EDGE_IN = 0.5, 0.35  # m
EDGE_HALF, MIDDLE_HALF = 0.10, 0.13  # m, of the painted lines
SQUARE = 35.0  # degrees. From here on it is a side street, with a wide mouth and a gap in your lane lines
FLARE, CURB = 4.0, 7.0  # m: how much wider a side street is at its mouth, and over how much of it
PAINTED = 175.0  # m ahead, up to where your own road has edge lines

Line = tuple[np.ndarray, np.ndarray, np.ndarray]  # along, side, and half as wide as it is there


@dataclass(frozen=True)
class Shapes:
  """All in meters: along your road from where you were, and to the right of its middle."""
  along: np.ndarray  # every point of everything below
  side: np.ndarray
  shoulders: list[slice]
  surfaces: list[slice]
  paint: slice  # triangles
  yellow: np.ndarray  # which of their points are
  gaps: tuple[list[tuple[float, float]], list[tuple[float, float]]]  # where your left and right edge lines are open
  crossings: list[tuple[float, float]]  # where your lane lines stop
  ends: float | None  # where your road does
  lines: list[Line]
  number: int = 0
  after: int = 0  # the number of the ones it goes on from, 0 if this is another road
  shift: float = 0.0  # m, from along those to along these

  def off(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """m from the edge of the nearest of these roads. Below 0 it is on one."""
    return off_roads(self.lines, x, y)


def off_roads(lines: list[Line], x: np.ndarray, y: np.ndarray) -> np.ndarray:
  """How far each point is from the edge of the nearest road. A road does not reach back past its start: that is on yours, and the other side is not on it."""
  best = np.full(x.shape, np.inf)
  for rx, ry, wide in lines:
    ax, ay, dx, dy = rx[:-1], ry[:-1], np.diff(rx), np.diff(ry)
    share = ((x[:, None] - ax) * dx + (y[:, None] - ay) * dy) / np.maximum(dx * dx + dy * dy, 1e-9)
    before = share[:, 0] < 0
    share = np.clip(share, 0, 1)
    gap = np.hypot(x[:, None] - ax - share * dx, y[:, None] - ay - share * dy) - (wide[:-1] + share * np.diff(wide))
    gap[before, 0] = np.inf
    best = np.minimum(best, gap.min(1))
  return best


def sides_of(x: np.ndarray, y: np.ndarray, wide) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
  """The two edges of a road from its middle."""
  dx, dy = np.gradient(x), np.gradient(y)
  size = np.maximum(np.hypot(dx, dy), 1e-6)
  ox, oy = -dy / size * wide, dx / size * wide
  return x + ox, y + oy, x - ox, y - oy


def stretches(on: np.ndarray, x: np.ndarray) -> list[tuple[float, float]]:
  """From where to where it holds."""
  change = np.flatnonzero(np.diff(np.concatenate([[False], on, [False]]).astype(np.int8)))
  return [(float(x[a]), float(x[min(b, len(x) - 1)])) for a, b in zip(change[::2], change[1::2], strict=True)]


def middle_of(road: Road, half: float) -> Line:
  wide, side = np.full_like(road.side, road.half), road.side
  if road.meets is None:  # it never overlaps yours
    side = np.sign(side) * np.maximum(np.abs(side), half + road.half + 1.0)
  elif road.angle > SQUARE:
    wide += FLARE * np.clip(1 - (np.abs(side) - half) / CURB, 0, 1) ** 2
  return road.along, side, wide


def lay(roads: list[Road], ends: float | None, half: float) -> Shapes:
  """half is half as wide as your road is, as the camera sees it."""
  lines = [middle_of(road, half) for road in roads]
  along, side = [np.empty(0)], [np.empty(0)]
  shoulders: list[slice] = []
  surfaces: list[slice] = []
  at = 0
  for grow, parts in ((SHOULDER, shoulders), (0.0, surfaces)):
    for x, y, wide in lines:
      x0, y0, x1, y1 = sides_of(x, y, wide + grow)
      along += [x0, x1[::-1]]
      side += [y0, y1[::-1]]
      parts.append(slice(at, at + 2 * len(x)))
      at += 2 * len(x)
  paint_from, yellow = at, [np.empty(0, bool)]
  for road, (x, y, wide) in zip(roads, lines, strict=True):  # a yellow line down the middle, or a white one along each edge
    edges = sides_of(x, y, wide - EDGE_IN)
    others = [line for other, line in zip(roads, lines, strict=True) if other.meets != road.meets] if road.meets is not None else []
    for lx, ly in ((edges[:2], edges[2:]) if road.one_way else ((x, y),)):
      clear = np.abs(ly) > half + 0.8  # not across your road, and not across the others
      if ends is not None:
        clear |= lx > ends + 1.0
      clear &= off_roads(others, lx, ly) > 0.2
      good = clear[:-1] & clear[1:]
      ax, ay, bx, by = sides_of(lx, ly, EDGE_HALF if road.one_way else MIDDLE_HALF)
      for near, far, out in ((ax, bx, along), (ay, by, side)):
        out.append(np.stack([near[:-1], far[:-1], far[1:], near[:-1], far[1:], near[1:]], 1)[good].reshape(-1))
      yellow.append(np.full(6 * int(good.sum()), not road.one_way))
      at += 6 * int(good.sum())
  meeting = [line for road, line in zip(roads, lines, strict=True) if road.meets is not None]
  x = np.arange(-BEHIND, PAINTED, 1.0)
  left, right = (stretches(off_roads(meeting, x, np.full_like(x, y)) < 0.1, x) for y in (EDGE_IN - half, half - EDGE_IN))
  crossings = [(road.meets - road.half - 2, road.meets + road.half + 2) for road in roads if road.meets is not None and road.angle > SQUARE]
  return Shapes(np.concatenate(along), np.concatenate(side), shoulders, surfaces, slice(paint_from, at), np.concatenate(yellow), (left, right),
                crossings, ends, lines)


NOTHING = lay([], None, 6.0)
