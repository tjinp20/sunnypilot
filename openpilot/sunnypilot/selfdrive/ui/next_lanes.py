"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The cars ahead in the lanes next to yours, from what the car's radar or camera follows.

A radar tells about everything that reflects: two or three points for one car, more for a truck, and each post of a guardrail. Here the points
that move with the traffic and are on the road become cars, one each, that do not flicker. A camera tells about cars only, one point each, see
camera_cars.py, and the same goes for those. It is only for the picture. Your own lane is left to the cars that openpilot follows itself, and
nothing here tells it anything.
"""
import itertools
import math
from dataclasses import dataclass

import numpy as np

MOVING = 3.0  # m/s. What was never faster than this can be a sign or a parked car. Oncoming cars are far below zero
FURTHEST, LOST_AT = 100.0, 115.0  # m ahead, for a new one and for one that is there
LANE_HALF, STILL_NEXT = 1.8, 1.2  # m from the middle of your lane, for a new one and for one that is there
OUTER = 9.2  # m. Two lanes over
PAST_EDGE = 1.5  # m. The model moves the edge of the road back and forth, so one that is there stays
CAR_WIDE, CAR_LONG = 1.7, 5.0  # m between points that can be the same car
HEADWAY = 0.3  # seconds. Nobody drives this close, so points that are belong to one truck
NEAR_LEAD = 3.0  # m before one of the cars openpilot follows, where it is still that one

OFF_AHEAD, OFF_SPEED = 2.5, 2.5  # m and m/s, how far from where it should be a car is still the same
SURE = 10  # times seen before it is shown
GIVE_UP, GONE = 0.15, 0.8  # seconds without a point, before and after that
SETTLE, SETTLE_FAR = 0.25, 0.008  # seconds, and more for each m ahead: the further, the more a point moves from side to side
OTHER_LANE = 1.5  # m. When the middle of your lane moves this much at once, it is the middle of another lane
MOST = 5  # the nearest ones. Each takes time to draw

Point = tuple[float, float, float]


@dataclass(slots=True)
class Road:
  """How the road goes, in m to the right of the comma."""
  along: np.ndarray  # m ahead of the comma
  middle: np.ndarray  # of your lane
  left: np.ndarray  # the edges
  right: np.ndarray

  def at(self, ahead: list[float], line: np.ndarray) -> list[float]:
    return np.interp(ahead, self.along, line).tolist() if ahead else []


@dataclass(slots=True)
class NextCar:
  number: int
  ahead: float  # m ahead of the comma
  off: float  # m to the right of the middle of your lane
  speed: float  # m/s faster than you
  seen: int = 1
  missing: float = 0.0  # seconds

  @property
  def sure(self) -> bool:
    return self.seen >= SURE


class NextLanes:
  def __init__(self):
    self._numbers = itertools.count()
    self._all: list[NextCar] = []
    self._road: Road | None = None

  @property
  def cars(self) -> list[NextCar]:
    """The ones to show, the nearest first."""
    return [car for car in self._all if car.sure][:MOST]

  def forget(self) -> None:
    self._all, self._road = [], None

  def update(self, points: list[Point], leads: list[tuple[float, float]], v: float, dt: float, road: Road) -> None:
    """For every word from the radar or the camera. A point is how far ahead of the comma it is, how far to the right, and how much faster than you. A lead is
    the first two of these. Plain lists, since for so few points they are faster than arrays."""
    self._same_places(road)
    points = [point for point in points if math.isfinite(sum(point))]
    middle = road.at([ahead for ahead, *_ in points], road.middle)
    free = [(ahead, side - place, speed) for (ahead, side, speed), place in zip(points, middle, strict=True)]
    long = CAR_LONG + HEADWAY * max(v, 0.0)
    for car in self._all:
      car.ahead += car.speed * dt
    for (x, y), place in zip(leads, road.at([x for x, _ in leads], road.middle), strict=True):
      free = [point for point in free if not (abs(point[1] - y + place) < CAR_WIDE and -NEAR_LEAD < point[0] - x < long)]
      self._all = [car for car in self._all if not (abs(car.off - y + place) < CAR_WIDE and abs(car.ahead - x) < NEAR_LEAD)]

    for car in self._all:
      free = self._find(car, free, long, dt)
    self._all = [car for car in self._all if car.missing <= (GONE if car.sure else GIVE_UP)]
    there = self._next_to_you([(car.ahead, car.off) for car in self._all], road, True)
    self._all = [car for car, still in zip(self._all, there, strict=True) if still]

    free = sorted(point for point in free if point[2] + v > MOVING and LANE_HALF < abs(point[1]) < OUTER)
    for point, there in zip(free, self._next_to_you([point[:2] for point in free], road, False), strict=True):
      if there and not any(self._same(car, point, long) for car in self._all if car.seen == 1):
        self._all.append(NextCar(next(self._numbers), *point))
    self._all.sort(key=lambda car: car.ahead)

  def _same_places(self, road: Road) -> None:
    """In a lane change the middle of your lane becomes that of the next one. The cars stay where they are."""
    last, self._road = self._road, road
    if last is None or last is road or not self._all:
      return
    (before,), (after,) = last.at([10.0], last.middle), road.at([10.0], road.middle)
    if abs(after - before) > OTHER_LANE:
      places = [car.ahead for car in self._all]
      for car, before, after in zip(self._all, last.at(places, last.middle), road.at(places, road.middle), strict=True):
        car.off += before - after

  @staticmethod
  def _same(car: NextCar, point: Point, long: float) -> bool:
    return abs(point[1] - car.off) < CAR_WIDE and -OFF_AHEAD < point[0] - car.ahead < long

  def _find(self, car: NextCar, free: list[Point], long: float, dt: float) -> list[Point]:
    """Returns the points that are not this car."""
    here = [point for point in free if abs(point[0] - car.ahead) < OFF_AHEAD and abs(point[1] - car.off) < CAR_WIDE and abs(point[2] - car.speed) < OFF_SPEED]
    if not here:
      car.missing += dt
      return free
    car.ahead += (min(point[0] for point in here) - car.ahead) * 0.5
    car.speed += (sum(point[2] for point in here) / len(here) - car.speed) * 0.5
    car.off += (sum(point[1] for point in here) / len(here) - car.off) * (1 - math.exp(-dt / (SETTLE + SETTLE_FAR * max(car.ahead, 0.0))))
    car.seen, car.missing = car.seen + 1, 0.0
    return [point for point in free if not self._same(car, point, long)]

  @staticmethod
  def _next_to_you(places: list[tuple[float, float]], road: Road, there: bool) -> list[bool]:
    """places are how far ahead, and how far from the middle of your lane."""
    aheads = [ahead for ahead, _ in places]
    furthest, least, most, spare = (LOST_AT, STILL_NEXT, OUTER + PAST_EDGE, PAST_EDGE) if there else (FURTHEST, LANE_HALF, OUTER, 0.0)
    return [0 < ahead < furthest and least < abs(off) < most and left - spare < middle + off < right + spare
            for (ahead, off), middle, left, right in zip(places, *(road.at(aheads, line) for line in (road.middle, road.left, road.right)), strict=True)]
