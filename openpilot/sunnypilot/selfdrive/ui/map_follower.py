"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Follows the car on the downloaded map, and tells the screen which roads meet yours. See map_roads.py, which starts it.

It only listens to where the car is, and only talks to the screen: through its own output, never through anything that is recorded.
"""
import os
import pickle
import select
import time
from collections.abc import Callable
from dataclasses import replace

import numpy as np

from openpilot.cereal import messaging
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.map_roads import Fix
from openpilot.sunnypilot.selfdrive.ui.offline_map import Square, path_of
from openpilot.sunnypilot.selfdrive.ui.road_map import RoadMap, Route, beside, turned
from openpilot.sunnypilot.selfdrive.ui.road_shapes import Shapes, lay

LOOK_EVERY = 0.2  # seconds
ROUGH = 15.0  # m. With GPS worse than this it could be any road
SLOW = 2.0  # m/s. Below this GPS alone does not know which way the car points
SPARE = 60.0  # m past the edge of a file before the next one is read, so a road along the edge does not go back and forth
CUT_OUT, MOVE_ON = 1000.0, 500.0  # m: how much of the map is used at a time, and how far you get before it is cut out again
AGAIN = 70.0  # m after which the shapes are worked out again, with more road ahead
STRAIGHT = 18.0  # degrees between the car and its road. More than this is a turn
SURE = 3  # looks in a row before it is another road
SAME = 5.0  # m between two lines that are the same road
WIDER = 0.6  # m


class Follower:
  def __init__(self, load: Callable[[str], Square] = Square):
    self.half = 7.0  # m, half as wide as your road is
    self._load = load
    self._path = ""
    self._square: Square | None = None
    self._map: RoadMap | None = None
    self._cut_at = np.zeros(2)
    self._route: Route | None = None  # None after the map was cut out again for another square
    self._parts: frozenset[tuple[int, int]] = frozenset()  # of it, with the numbers the ways have in the file
    self._laid_half = 0.0
    self._line: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None  # some of your road, in degrees and meters along it
    self._stay: int | None = None
    self._one_way, self._lanes = False, 0  # your road
    self._number = 0
    self._doubt = 0  # looks in a row at which it seemed to be another road, or none

  def update(self, now: float, latitude: float, longitude: float, heading: float) -> list[Shapes | Fix]:
    """What is new for the screen. heading is in degrees."""
    if not self._fetch(latitude, longitude):
      return [Fix(now, self._number, 0.0, False)]
    assert self._map is not None and self._square is not None
    here = self._square.meters(latitude, longitude)
    spot = self._map.locate(here, heading, self._stay)
    known = (spot is not None and self._route is not None and (self._map.ways[spot.way].number, spot.part) in self._parts
             and turned(self._route, self._along(here), heading) < 90)  # not after you turned around
    self._doubt = 0 if known else self._doubt + 1
    news: list[Shapes | Fix] = []
    if spot is not None and (known or self._route is None or self._doubt >= SURE):
      way = self._map.ways[spot.way]
      self._stay, self._one_way, self._lanes = way.number, way.one_way, way.lanes
      if not known or self._along(here) > AGAIN or abs(self.half - self._laid_half) > WIDER:
        route = self._map.route(spot)
        if turned(route, 0.0, heading) < STRAIGHT:
          news.append(self._lay(route))
    if self._route is None or (self._doubt >= SURE and not news):
      return [Fix(now, self._number, 0.0, False)]
    along = self._along(here)
    return [*news, Fix(now, self._number, along, turned(self._route, along, heading) < STRAIGHT, self._one_way, self._lanes)]

  def _along(self, here: np.ndarray) -> float:
    assert self._route is not None
    return float(beside(here[None], self._route)[0][0])

  def _fetch(self, latitude: float, longitude: float) -> bool:
    """Has the map around you ready. False where there is none."""
    if self._square is None or not self._square.holds(self._square.meters(latitude, longitude), SPARE):
      path = path_of(latitude, longitude)
      if path != self._path:
        self._path, self._square, self._map, self._route, self._stay = path, None, None, None, None
        try:
          self._square = self._load(path)
        except FileNotFoundError:
          pass
        except Exception as e:  # without the message, which could say where you are
          cloudlog.error(f"map follower: could not read this part of the map, {type(e).__name__}")
    if self._square is None:
      return False
    here = self._square.meters(latitude, longitude)
    if self._map is None or np.hypot(*(here - self._cut_at)) > MOVE_ON:
      self._map, self._cut_at = RoadMap(self._square.ways_near(latitude, longitude, CUT_OUT)), here
    return True

  def _lay(self, route: Route) -> Shapes:
    """The shapes for this road, and how they go on from the last ones."""
    assert self._map is not None and self._square is not None
    if not self._square.holds(route.nodes[-1]):  # it may well go on in the next file
      route = replace(route, ends=None)
    after, shift = 0, 0.0
    if self._line is not None:
      south, west, was = self._line
      along, side = beside(self._square.meters(south, west), route)
      if np.abs(side).max() < SAME and (np.diff(along) > 0).all():
        after, shift = self._number, float(np.median(along - was))
    self._number += 1
    self._route, self._laid_half, self._doubt = route, self.half, 0
    self._parts = frozenset((self._map.ways[way].number, part) for way, part in route.parts)
    # it is worked out again before you are at the end of this
    piece = (route.along > min(AGAIN, route.along[-1] - 30) - 5) & (route.along < AGAIN + 40)
    south, west = self._square.degrees(route.points[piece])
    self._line = (south, west, route.along[piece]) if piece.sum() > 2 else None
    return replace(lay(self._map.around(route), route.ends, self.half), number=self._number, after=after, shift=shift)


def main() -> None:
  out = os.fdopen(os.dup(1), "wb")
  os.dup2(2, 1)  # whatever else is printed does not end up in between
  follower, gps = Follower(), messaging.sub_sock("gpsLocationSP", conflate=True)
  while True:
    if select.select([0], [], [], LOOK_EVERY)[0]:
      said = os.read(0, 4096)
      if not said:  # the screen is gone, or does not need it any more
        return
      follower.half = min(14.0, max(3.0, float(said.split()[-1])))
    message = messaging.recv_one_or_none(gps)
    if message is None:
      continue
    fix, now = message.gpsLocationSP, min(time.monotonic(), message.logMonoTime * 1e-9)
    if not (message.valid and fix.hasFix and 0 < fix.horizontalAccuracy < ROUGH and (fix.fused or fix.speed > SLOW)):
      continue  # the screen notices when it does not hear anything for a while
    for news in follower.update(now, fix.latitude, fix.longitude, fix.bearingDeg):
      pickle.dump(news, out, protocol=pickle.HIGHEST_PROTOCOL)
    out.flush()


if __name__ == "__main__":
  try:
    main()
  except (BrokenPipeError, KeyboardInterrupt):
    pass
  except Exception as e:
    cloudlog.error(f"map follower: stopped, {type(e).__name__}")
