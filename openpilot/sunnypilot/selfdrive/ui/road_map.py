"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Which roads meet yours, from a map: side streets, forks, ramps and the other half of a divided road. For the drawn road.

A map is a list of ways, each a line of points in meters east and north. Two ways meet where they share a point, as in OpenStreetMap. A
road that only crosses over or under yours shares none, so it never shows up as a junction.

Everything comes back measured along your own road: how far ahead, and how far to the right of its middle. The drawn road follows the
camera, and these are hung onto it, so only how far along you are has to come from GPS.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field, replace

import numpy as np

LANE = 3.5  # m
BEHIND, REACH, SIDEWAYS = 45.0, 230.0, 170.0  # m of your road, and of the ones that meet it
OFF_ROAD, OFF_HEADING = 18.0, 40.0  # m and degrees. Further off than this, it is not the road you are on
STAY = 5.0  # m by which another road has to be the better one
ON_AND_ON, TURN = 60.0, 50.0  # degrees. Bends that are still the same road: for the ones that meet yours, and for yours
FAR_HALF = (7.0, 45.0)  # m to the other half of a divided road
HOLE = 20.0  # m. With more than this between two points it is not one piece
FOLD = 1.6  # times as long as it really is. From there on it is inside a bend of yours, just as near to another part of it
MOST_POINTS = 600  # of one road, whatever the map says
MOST_ROADS = 16  # that meet yours: the nearest ones. Each takes the screen some time


@dataclass(frozen=True)
class Way:
  points: np.ndarray  # n by 2: meters east and north, no two in a row the same
  lanes: int = 0  # 0 when the map does not say
  one_way: bool = False
  number: int = -1  # the same as long as the map is

  @property
  def half(self) -> float:
    """m, half as wide as it is."""
    return (self.lanes or (1 if self.one_way else 2)) * LANE / 2 + (0.6 if self.one_way else 0.2)


@dataclass(frozen=True)
class Spot:
  """Where you are on the map."""
  way: int
  part: int  # between this point of it and the next
  share: float
  forward: bool  # along its points, or against them


@dataclass(frozen=True)
class Road:
  """One that meets yours or runs beside it."""
  along: np.ndarray  # m ahead of you, along your road
  side: np.ndarray  # m to the right of the middle of your road
  half: float  # m, half as wide as it is
  one_way: bool
  meets: float | None  # m ahead, or None for the other half of a divided road
  angle: float  # degrees between the two, 90 for a side street


@dataclass(frozen=True)
class Route:
  nodes: np.ndarray  # as they are on the map
  points: np.ndarray  # a smooth line through them
  along: np.ndarray  # m, 0 where you are
  ends: float | None  # m ahead: a road across, and yours does not go on
  parts: frozenset[tuple[int, int]] = field(default_factory=frozenset)  # (way, part) that it is made of
  whole: tuple[bool, bool] = (True, True)  # False where it just was enough, behind you and ahead of you: there it goes on, and nothing meets it


def heading(a: np.ndarray, b: np.ndarray) -> float:
  return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))


def apart(a: float, b: float) -> float:
  """Between two headings, in degrees."""
  return abs((a - b + 180) % 360 - 180)


def rounded(points: np.ndarray, reach: float = 14.0) -> np.ndarray:
  """Bends instead of corners, so a line with few points looks like a road. It stays within a meter or two, and its ends stay where they are."""
  if len(points) < 3:
    return points
  step = np.diff(points, axis=0)
  size = np.maximum(np.hypot(*step.T), 1e-9)
  cut = step * np.minimum(reach / size, 0.5)[:, None]
  points = np.concatenate([np.stack([points[:-1], points[:-1] + cut, points[1:] - cut], 1).reshape(-1, 2), points[-1:]])
  for _ in range(3):
    a, b = points[:-1], points[1:]
    points = np.concatenate([points[:1], np.stack([0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b], 1).reshape(-1, 2)[1:-1], points[-1:]])
  return points


def spaced(points: np.ndarray, every: float, up_to: float = math.inf) -> tuple[np.ndarray, np.ndarray]:
  """The same line with a point every few meters, and how far along each of them is."""
  steps = np.hypot(*np.diff(points, axis=0).T)
  points = points[np.concatenate([[True], steps > 1e-6])]
  far = np.concatenate([[0.0], np.cumsum(steps[steps > 1e-6])])
  end = min(far[-1], up_to)
  at = np.linspace(0, end, max(2, math.ceil(end / every) + 1))
  return np.stack([np.interp(at, far, points[:, 0]), np.interp(at, far, points[:, 1])], 1), at


def beside(points: np.ndarray, route: Route) -> tuple[np.ndarray, np.ndarray]:
  """Any points, as meters along your road and to the right of its middle."""
  a, step = route.points[:-1], np.diff(route.points, axis=0)
  size = np.maximum(np.hypot(*step.T), 1e-6)  # 0 where it turns back on itself
  out = points[:, None] - a[None]
  share = (out * step).sum(2) / size ** 2
  low, high = np.zeros(len(a)), np.ones(len(a))
  low[0], high[-1] = -np.inf, np.inf  # it goes straight on at both ends
  held = np.clip(share, low, high)
  off = out - step * held[..., None]
  gap = np.hypot(off[..., 0], off[..., 1])
  nearest, row = np.argmin(gap, 1), np.arange(len(points))
  right = np.stack([step[:, 1], -step[:, 0]], 1)
  side = (off[row, nearest] * right[nearest]).sum(1)
  return route.along[nearest] + held[row, nearest] * size[nearest], np.where(side < 0, -1, 1) * gap[row, nearest]


def evened(x: np.ndarray) -> np.ndarray:
  """Without small wiggles, which beside() leaves on the outside of a bend. The ends stay where they are."""
  for _ in range(4):
    x = np.concatenate([x[:1], (x[:-2] + 2 * x[1:-1] + x[2:]) / 4, x[-1:]])
  return x


def before_fold(points: np.ndarray, along: np.ndarray, side: np.ndarray) -> int:
  """How many points of a road that meets yours have one clear place beside it. Past the middle of a tight bend they have not."""
  far = np.hypot(np.diff(along), np.diff(side)) > FOLD * np.hypot(*np.diff(points, axis=0).T)
  return max(2, 1 + int(np.argmax(far))) if far.any() else len(points)


def turned(route: Route, along: float, way: float) -> float:
  """How many degrees this heading is away from your road at that point of it."""
  i = int(np.clip(np.searchsorted(route.along, along), 1, len(route.along) - 1))
  return apart(heading(route.points[i - 1], route.points[i]), way)


class RoadMap:
  def __init__(self, ways: list[Way]):
    self.ways = ways
    self._at: dict[tuple[float, float], list[tuple[int, int]]] = defaultdict(list)  # every point, and which ways have it
    for w, way in enumerate(ways):
      for i, point in enumerate(way.points.tolist()):
        self._at[self._key(point)].append((w, i))
    none = np.empty((0, 2))
    self._a = np.concatenate([none, *(way.points[:-1] for way in ways)])
    self._step = np.concatenate([none, *(np.diff(way.points, axis=0) for way in ways)])
    counts = [len(way.points) - 1 for way in ways]
    self._way = np.repeat(np.arange(len(ways)), counts)
    self._part = np.concatenate([np.empty(0, int), *(np.arange(count) for count in counts)])
    self._heading = np.degrees(np.arctan2(self._step[:, 0], self._step[:, 1]))
    self._length2 = np.maximum((self._step ** 2).sum(1), 1e-9)
    self._one_way = np.repeat(np.array([way.one_way for way in ways], bool), counts)
    self._number = np.repeat(np.array([way.number for way in ways], int), counts)

  @staticmethod
  def _key(point) -> tuple[float, float]:
    return round(float(point[0]), 2), round(float(point[1]), 2)

  # ---- where you are

  def locate(self, place: np.ndarray, way: float, stay: int | None = None) -> Spot | None:
    """The road you are on: close by, and going your way. stay is the number of the one you were on: it wins when another is about as good."""
    if not len(self._a):
      return None
    share = np.clip(((place - self._a) * self._step).sum(1) / self._length2, 0, 1)
    off = np.hypot(*(self._a + self._step * share[:, None] - place).T)
    turn = np.abs((self._heading - way + 180) % 360 - 180)
    against = turn > 90
    turn = np.where(against & ~self._one_way, 180 - turn, turn)
    cost = off + 0.25 * turn
    if stay is not None:
      cost -= STAY * (self._number == stay)
    cost[(off > OFF_ROAD) | (turn > OFF_HEADING)] = np.inf
    best = int(np.argmin(cost))
    if not np.isfinite(cost[best]):
      return None
    return Spot(int(self._way[best]), int(self._part[best]), float(share[best]), not bool(against[best]))

  # ---- along a road

  def _follow(self, way: int, i: int, forward: bool, length: float, turn: float, one_way: bool = False,
              came: np.ndarray | None = None) -> tuple[list[np.ndarray], list[tuple[int, int]], bool | None]:
    """From point i of a way on: its points, the parts it is made of, and whether it ends at a road across, None when it is just long enough.
    came is the point before. With one_way, it never goes on against the traffic."""
    points, parts = [self.ways[way].points[i]], []
    while length > 0 and len(points) < MOST_POINTS:
      line, step = self.ways[way].points, 1 if forward else -1
      if 0 <= i + step < len(line):
        parts.append((way, i if forward else i - 1))
        i += step
        length -= math.dist(points[-1], line[i])
        points.append(line[i])
        continue
      before = points[-2] if len(points) > 1 else came
      if before is None:
        return points, parts, False
      now, best, against_traffic = heading(before, points[-1]), None, False
      others = [(w, j) for w, j in self._at[self._key(line[i])] if w != way]
      for w, j in others:
        other = self.ways[w]
        for on, k in ((True, j + 1), (False, j - 1)):
          if not 0 <= k < len(other.points):
            continue
          bend = apart(heading(line[i], other.points[k]), now)
          if bend >= turn:
            continue
          if one_way and other.one_way and not on:
            against_traffic = True  # there is a road ahead, just not one for you
          elif best is None or bend < best[0]:
            best = bend, w, j, on
      if best is None:
        return points, parts, len(others) > 0 and not against_traffic
      _, way, i, forward = best
    return points, parts, None

  def route(self, spot: Spot) -> Route:
    """Your road: a bit of it behind you, and straight on ahead as long as there is a straight on."""
    points = self.ways[spot.way].points
    here = points[spot.part] + (points[spot.part + 1] - points[spot.part]) * spot.share
    nose, tail = (spot.part + 1, spot.part) if spot.forward else (spot.part, spot.part + 1)
    ahead, parts, ends = self._follow(spot.way, nose, spot.forward, REACH - math.dist(here, points[nose]), TURN, True, came=points[tail])
    behind, before, starts = self._follow(spot.way, tail, not spot.forward, BEHIND - math.dist(here, points[tail]), TURN, came=points[nose])
    nodes = np.array([*behind[::-1], *ahead])
    smooth, along = spaced(rounded(nodes), 5.0)
    route = Route(nodes, smooth, along, None, frozenset([*parts, *before, (spot.way, spot.part)]), (starts is not None, ends is not None))
    along = along - beside(here[None], route)[0][0]
    return replace(route, along=along, ends=float(along[-1]) if ends else None)

  # ---- what meets it

  def around(self, route: Route) -> list[Road]:
    """The roads that meet yours, and the other half of a divided road."""
    roads: list[Road] = []
    used = set(route.parts)
    drawn: dict[int, list[tuple[float, float]]] = defaultdict(list)  # from where to where along yours, by way
    nodes = route.nodes[0 if route.whole[0] else 1:len(route.nodes) - (not route.whole[1])]
    for at, point in zip(beside(nodes, route)[0], nodes, strict=True):
      for w, i in self._at.get(self._key(point), ()):
        way = self.ways[w]
        for forward, part in ((True, i), (False, i - 1)):
          if not 0 <= part < len(way.points) - 1 or (w, part) in used:
            continue
          line, parts, _ = self._follow(w, i, forward, SIDEWAYS, ON_AND_ON)
          used.update(parts)
          points, _ = spaced(rounded(np.array(line)), 5.0, SIDEWAYS)
          along, side = beside(points, route)
          clear = before_fold(points, along, side)
          along, side = evened(along[:clear]), evened(side[:clear])
          for other in {way for way, _ in parts}:
            drawn[other].append((float(along.min()), float(along.max())))
          k = min(3, len(along) - 1)
          angle = math.degrees(math.atan2(abs(side[k]), abs(along[k] - along[0])))
          roads.append(Road(along, side, way.half, way.one_way, float(at), angle))
    nearest = sorted(roads, key=lambda road: abs(road.meets or 0.0))
    return nearest[:MOST_ROADS] + self._other_half(route, drawn)[:MOST_ROADS]

  def _other_half(self, route: Route, drawn: dict[int, list[tuple[float, float]]]) -> list[Road]:
    """Where it leaves yours or comes back to it, it is one of the roads that meet yours, and already drawn for a bit."""
    here = int(np.argmin(np.abs(route.along)))
    way, place = heading(route.points[max(0, here - 1)], route.points[min(len(route.points) - 1, here + 1)]), route.points[here]
    share = np.clip(((place - self._a) * self._step).sum(1) / self._length2, 0, 1)
    near = np.hypot(*(self._a + self._step * share[:, None] - place).T) < REACH + 100
    against = np.abs((self._heading - way + 180) % 360 - 180) > 150
    at = np.flatnonzero(near & against & self._one_way)
    yours = {w for w, _ in route.parts}
    out = []
    for w in np.unique(self._way[at]).tolist():
      if w in yours:
        continue
      parts = self._part[at[self._way[at] == w]]
      points, _ = spaced(rounded(self.ways[w].points[parts.min():parts.max() + 2]), 8.0)  # it can be many kilometers long
      points = points[np.hypot(*(points - place).T) < REACH + 100]
      if len(points) < 3:
        continue
      along, side = beside(points, route)
      keep = (along > -BEHIND) & (along < REACH) & (np.abs(side) > FAR_HALF[0]) & (np.abs(side) < FAR_HALF[1])
      for start, stop in drawn.get(w, ()):
        keep &= (along < start) | (along > stop)
      order = np.argsort(along[keep])
      along, side = along[keep][order], side[keep][order]
      pieces = np.split(np.arange(len(along)), np.flatnonzero(np.diff(along) > HOLE) + 1)
      out += [Road(along[piece], side[piece], self.ways[w].half, True, None, 0.0) for piece in pieces if len(piece) >= 3]
    return out
