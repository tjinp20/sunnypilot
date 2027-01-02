"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Which lane lines are solid and which have gaps, for the drawn road.

The driving model says where a line is, but not how it is painted. So this looks at the camera picture, right where the model sees the
line, and lays what it finds along the road as you drive over it. A solid line has paint nearly all the way. One with gaps has it for about
a quarter of the way, and again every forty feet.

It is only for the picture on the screen, and nothing that drives the car knows about it. Looking takes too long for the screen, so
road_camera_reader.py does it, see road_camera.py.
"""
from dataclasses import dataclass
from enum import IntEnum

import numpy as np

LINES = 4  # as the model has them: the one past your lane on the left, the left and the right one of your lane, and the one past it on the right
STEP = 0.5  # m, along the road
AHEAD = np.arange(7.0, 19.0, STEP)  # m. Nearer is under the hood, and further away a line is only a few pixels wide
ACROSS = np.arange(-0.7, 0.701, 0.05)  # m, to both sides of where the model sees the line
AT = 6  # which of AHEAD tells where a line is: 10 m
KEEP = 80  # steps, 40 m: three times from one dash to the next
RING = KEEP + len(AHEAD) + 8
KNOWN = 0.85  # how much of that it has to have seen
FAINT, WEAK = 0.15, 0.12  # how much brighter than the road the paint is. Under this it could be anything
DASHED_RHYTHM = 0.35  # how much of the light and dark comes back with every dash
RHYTHMS = np.array([11.6, 12.2, 12.8])  # m from one dash to the next. It is forty feet, and the speed is not exact
WAVES = np.exp(-2j * np.pi * np.arange(KEEP) * STEP / RHYTHMS[:, None])
FORGET = 80.0  # m after which it no longer counts when nothing new speaks for it
ANOTHER = 1.0  # m from one look to the next. Then it is not the same line any more
DARK = 12.0  # of 255. A road at night is not darker than this


class Kind(IntEnum):
  UNKNOWN = 0
  DASHED = 1
  SOLID = 2


@dataclass(frozen=True)
class Look:
  """What to look at: one frame of the camera, and where the model sees the lines in it."""
  frame: int
  travel: float  # m that you have driven
  sides: np.ndarray  # LINES by AHEAD: m to the right
  heights: np.ndarray  # and m down, as the model has them
  seen: np.ndarray  # for each line, whether there is one
  picture_from_road: np.ndarray  # 3 by 3


@dataclass(frozen=True)
class Paint:
  """What came of it."""
  travel: float
  sides: np.ndarray  # m to the right, 10 m ahead, for each line
  kinds: tuple[Kind, ...]
  tints: np.ndarray  # how much less blue the paint is than the road, for each line. White paint is at 0


def measure(data: np.ndarray, width: int, height: int, stride: int, uv_offset: int, look: Look) -> tuple[np.ndarray, np.ndarray]:
  """How much brighter the paint is than the road around it, and how much less blue. LINES by AHEAD, nan for what is not in the picture."""
  sides = look.sides[..., None] + ACROSS
  points = np.stack([np.broadcast_to(AHEAD[:, None], sides.shape), sides, np.broadcast_to(look.heights[..., None], sides.shape)], -1)
  u, v, depth = np.moveaxis(points @ look.picture_from_road.T, -1, 0)
  with np.errstate(all="ignore"):
    u, v = u / depth, v / depth
    inside = (depth > 0) & (u >= 0) & (u < width - 1) & (v >= 0) & (v < height - 1)
  good = inside.all(-1) & look.seen[:, None]
  u, v = (np.where(inside, at, 0).astype(np.int64) for at in (u, v))
  light = data[v * stride + u].astype(np.float32)
  road = np.median(light, -1)
  pairs = (light[..., :-1] + light[..., 1:]) / 2
  best = pairs.argmax(-1)[..., None]
  paint = (np.take_along_axis(pairs, best, -1)[..., 0] - road) / np.maximum(road, DARK)
  blue = data[uv_offset + v // 2 * stride + u // 2 * 2].astype(np.float32)
  tint = np.median(blue, -1) - np.take_along_axis(blue, best, -1)[..., 0]
  return np.where(good, paint, np.nan), np.where(good, tint, np.nan)


def kind_of(paint: np.ndarray) -> tuple[Kind, np.ndarray]:
  """From the last KEEP steps along a line, nan where it was not seen. Also says where the paint is."""
  known = np.isfinite(paint)
  nowhere = np.zeros(len(paint), bool)
  if known.mean() < KNOWN:
    return Kind.UNKNOWN, nowhere
  paint = np.where(known, paint, np.median(paint[known]))
  strong = float(np.percentile(paint, 92))
  if strong < FAINT:
    return Kind.UNKNOWN, nowhere
  on = paint > max(WEAK, 0.45 * strong)
  share, wave = on.mean(), paint - paint.mean()
  rhythm = float((np.abs(WAVES @ wave) ** 2).max()) * 2 / KEEP / max(float((wave ** 2).sum()), 1e-9)
  if rhythm > DASHED_RHYTHM and share < 0.6:
    return Kind.DASHED, on & known
  return (Kind.SOLID if share > 0.8 else Kind.UNKNOWN), on & known


def moved_over(before: np.ndarray, after: np.ndarray) -> int | None:
  """The model counts the lines from your car, so in a lane change they get other numbers. Both are m to the right, nan for no line.

  Returns by how much: line i is the one that was i + that. None when they are other lines altogether."""
  off_now = np.abs(after - before)
  if (known := np.isfinite(off_now)).any() and (off_now[known] < ANOTHER).all():  # nearly always
    return 0

  def off(by: int) -> float:
    gaps = np.abs(after[max(0, -by):LINES - max(0, by)] - before[max(0, by):LINES + min(0, by)])
    gaps = gaps[np.isfinite(gaps)]
    return float(np.median(gaps)) if len(gaps) else np.inf
  if (stays := off(0)) < ANOTHER or stays == np.inf:
    return 0
  by = min((-1, 1), key=off)
  return by if off(by) < ANOTHER else None


def shifted(values: np.ndarray, by: int, empty: float) -> np.ndarray:
  """Gives the values of the lines to the ones they are now."""
  out = np.full_like(values, empty)
  out[max(0, -by):LINES - max(0, by)] = values[max(0, by):LINES + min(0, by)]
  return out


class PaintMemory:
  """What was seen of the four lines over the last 40 m."""

  def __init__(self):
    self._where = np.full(RING, -1, np.int64)  # which step of the road each place in here is
    self._paint, self._tint, self._count = (np.zeros((LINES, RING), np.float32) for _ in range(3))
    self._kinds = np.zeros(LINES)
    self._proven = np.full(LINES, -np.inf)  # m, when it last spoke for that
    self._tints = np.zeros(LINES)
    self._sides = np.full(LINES, np.nan)
    self._last = -np.inf

  def _forget(self, lines=slice(None)) -> None:
    self._count[lines], self._kinds[lines], self._proven[lines], self._tints[lines] = 0, 0, -np.inf, 0

  def _renumber(self, sides: np.ndarray) -> None:
    by = moved_over(self._sides, sides)
    if by is None:
      self._forget()
    elif by:
      self._paint, self._tint, self._count = (shifted(x, by, 0) for x in (self._paint, self._tint, self._count))
      self._kinds, self._tints = shifted(self._kinds, by, 0), shifted(self._tints, by, 0)
      self._proven, self._sides = shifted(self._proven, by, -np.inf), shifted(self._sides, by, np.nan)
    with np.errstate(invalid="ignore"):
      self._forget(np.flatnonzero(np.abs(sides - self._sides) > ANOTHER) if by is not None else [])
    self._sides = np.where(np.isfinite(sides), sides, self._sides)

  def add(self, look: Look, paint: np.ndarray, tint: np.ndarray) -> Paint:
    if not 0 <= look.travel - self._last < KEEP * STEP:  # the first one, or too long ago
      self._forget()
      self._sides[:] = np.nan
    self._last = look.travel
    self._renumber(np.where(look.seen, look.sides[:, AT], np.nan))

    steps = np.floor((look.travel + AHEAD) / STEP).astype(np.int64)
    places = steps % RING
    new = self._where[places] != steps
    self._where[places] = steps
    self._count[:, places[new]] = self._paint[:, places[new]] = self._tint[:, places[new]] = 0
    good = np.isfinite(paint)
    self._paint[:, places] += np.where(good, paint, 0)
    self._tint[:, places] += np.where(good, tint, 0)
    self._count[:, places] += good

    last = steps[-1] - np.arange(KEEP)[::-1]
    places = last % RING
    there = self._where[places] == last
    with np.errstate(all="ignore"):
      along, tints = (np.where(there, x[:, places] / self._count[:, places], np.nan) for x in (self._paint, self._tint))
    for i in range(LINES):
      kind, on = kind_of(along[i])
      if kind != Kind.UNKNOWN:
        self._kinds[i], self._proven[i], self._tints[i] = kind, look.travel, float(np.median(tints[i][on]))
      elif look.travel - self._proven[i] > FORGET:
        self._kinds[i] = self._tints[i] = 0
    return Paint(look.travel, look.sides[:, AT].copy(), tuple(Kind(int(kind)) for kind in self._kinds), self._tints.copy())
