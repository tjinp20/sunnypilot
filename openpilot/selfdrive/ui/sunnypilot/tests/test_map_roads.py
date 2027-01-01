"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import os
import pickle
import sys
import time
from dataclasses import replace

import numpy as np

from openpilot.cereal import messaging
from openpilot.common.hardware.hw import Paths
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import map_follower
from openpilot.sunnypilot.selfdrive.ui.map_follower import SURE, Follower
from openpilot.sunnypilot.selfdrive.ui.map_roads import Fix, MapRoads
from openpilot.sunnypilot.selfdrive.ui.offline_map import METERS, Square, offline, path_of
from openpilot.sunnypilot.selfdrive.ui.road_shapes import NOTHING, Shapes

LAT, LON = 40.1, -105.1  # near Denver. The roads are made up
Line = tuple[list[tuple[float, float]], int, bool]  # points in meters from there, lanes, one way


def place(east: float, north: float) -> tuple[float, float]:
  return LAT + north / METERS, LON + east / (METERS * math.cos(math.radians(LAT)))


def write_map(lines: list[Line]) -> str:
  message = offline.Offline.new_message()
  for way, (points, lanes, one_way) in zip(message.init("ways", len(lines)), lines, strict=True):
    places = [place(*point) for point in points]
    for node, (latitude, longitude) in zip(way.init("nodes", len(places)), places, strict=True):
      node.latitude, node.longitude = latitude, longitude
    way.lanes, way.oneWay = lanes, one_way
    way.minLat, way.maxLat = min(p[0] for p in places), max(p[0] for p in places)
    way.minLon, way.maxLon = min(p[1] for p in places), max(p[1] for p in places)
  path = path_of(LAT, LON)
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, "wb") as f:
    f.write(message.to_bytes_packed())
  return path


# you drive north. A side street at 200, and at 600 your road ends at another one
MAIN: Line = ([(0, -200), (0, 200), (0, 400), (0, 600)], 2, False)
SIDE: Line = ([(0, 200), (150, 200)], 0, False)
ACROSS: Line = ([(-300, 600), (0, 600), (300, 600)], 2, False)


class TestOfflineMap(OpenpilotTestCase):
  def test_which_file(self):
    root = os.path.join(Paths.mapd_root(), "offline")
    assert path_of(40.1, -105.1) == os.path.join(root, "40", "-106", "40.000000_-105.250000_40.250000_-105.000000")
    assert path_of(39.99, -103.99) == os.path.join(root, "38", "-104", "39.750000_-104.000000_40.000000_-103.750000")

  def test_the_roads_around_a_place(self):
    square = Square(write_map([MAIN, SIDE, ACROSS, ([(5000, 0), (5000, 100)], 1, True), ([(10, 10), (10, 10)], 1, False)]))
    ways = square.ways_near(LAT, LON, 400)
    assert [way.number for way in ways] == [0, 1] and (ways[0].lanes, ways[0].one_way) == (2, False)
    here = square.meters(LAT, LON)
    np.testing.assert_allclose(ways[1].points - here, SIDE[0], atol=0.2)
    np.testing.assert_allclose(ways[0].points[1], ways[1].points[0])  # they meet there
    np.testing.assert_allclose(np.stack(square.degrees(here)), (LAT, LON))
    assert [way.number for way in square.ways_near(*place(5000, 0), 400)] == [3]

  def test_the_edge_of_the_file(self):
    square = Square(write_map([MAIN]))
    assert square.holds(square.meters(40.2499, -105.0001))
    assert not square.holds(square.meters(40.2501, -105.1)) and square.holds(square.meters(40.2501, -105.1), 60)

  def test_not_a_map(self):
    path = write_map([MAIN])
    for data in (b"", b"nonsense" * 50):
      with open(path, "wb") as f:
        f.write(data)
      with self.assertRaises(ValueError):
        Square(path)


class TestFollower(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    write_map([MAIN, SIDE, ACROSS])
    self.follower = Follower()
    self.now = 0.0

  def go(self, east: float, north: float, heading: float = 0.0) -> tuple[list[Shapes], Fix]:
    self.now += 0.2
    *shapes, fix = self.follower.update(self.now, *place(east, north), heading)
    assert isinstance(fix, Fix) and fix.time == self.now
    return [one for one in shapes if isinstance(one, Shapes)], fix

  def test_along_a_road(self):
    (first,), fix = self.go(2, 0)
    assert fix == Fix(self.now, first.number, fix.along, True, lanes=2) and abs(fix.along) < 0.5
    assert first.after == 0 and len(first.surfaces) == 1 and first.ends is None
    laid, last = [first], fix
    for north in range(3, 560, 3):  # 15 m/s
      new, fix = self.go(2, north)
      assert fix.clear and len(new) <= 1
      if new:
        assert new[0].after == laid[-1].number
        np.testing.assert_allclose(last.along + 3 + new[0].shift, fix.along, atol=0.6)  # nothing jumps on the screen
        laid += new
      else:
        np.testing.assert_allclose(fix.along - last.along, 3, atol=0.6)
      last = fix
    assert 6 <= len(laid) <= 9
    ends = laid[-1].ends
    assert ends is not None
    np.testing.assert_allclose(ends - last.along, 600 - 558, atol=2)

  def test_a_turn(self):
    self.go(2, 170)
    new, fix = self.go(2, 185, 25.0)
    assert not fix.clear and not new
    new, fix = self.go(3, 190, 60.0)  # in the corner
    assert not fix.clear and not new
    numbers = []
    for east in range(14, 50, 4):
      new, fix = self.go(east, 199, 90.0)
      numbers += [(one.number, one.after) for one in new]
    assert numbers == [(2, 0)] and fix.clear  # another road, so the old ones have to go first

  def test_one_odd_look_changes_nothing(self):
    self.go(2, 170)
    for _ in range(SURE - 1):
      new, _ = self.go(12, 199, 90.0)
      assert new == []
    new, fix = self.go(2, 199)
    assert new == [] and fix.clear and fix.number == 1

  def test_off_the_road_and_back(self):
    self.go(2, 50)
    for _ in range(5):
      new, fix = self.go(80, 60)
      assert new == []
    assert not fix.clear
    _, fix = self.go(2, 70)
    assert fix.clear

  def test_turning_around(self):
    write_map([MAIN, SIDE])
    follower = Follower()
    (first, fix) = follower.update(0, *place(2, 100), 0)
    assert isinstance(first, Shapes) and isinstance(fix, Fix) and fix.clear
    news = [follower.update(1 + i, *place(-2, 100 - i), 180) for i in range(SURE + 1)]
    laid = [new for look in news for new in look if isinstance(new, Shapes)]
    assert len(laid) == 1 and laid[0].after == 0  # the same road, the other way
    fix = news[-1][-1]
    assert isinstance(fix, Fix) and fix.clear and fix.number == laid[0].number

  def test_no_map_here(self):
    asked = []

    def load(path):
      asked.append(path)
      raise FileNotFoundError
    self.follower = Follower(load)
    for north in range(5):
      new, fix = self.go(0, north)
      assert new == [] and not fix.clear
    assert len(asked) == 1  # it does not look for it all the time

  def test_a_broken_map(self):
    with open(path_of(LAT, LON), "wb") as f:
      f.write(b"nonsense")
    for north in range(3):
      new, fix = self.go(0, north)
      assert new == [] and not fix.clear

  def test_a_wider_road(self):
    (first,), _ = self.go(2, 0)
    self.follower.half = 12.0
    (second,), fix = self.go(2, 3)
    assert (second.number, second.after) == (2, 1) and fix.clear
    first_mouth, second_mouth = (np.abs(one.side[one.paint]).min() for one in (first, second))
    assert second_mouth > 12 > first_mouth

  def test_your_road_does_not_end_where_the_file_does(self):
    north = (40.25 - LAT) * METERS
    write_map([([(0, north - 300), (0, north + 5)], 2, False), ([(-90, north + 5), (0, north + 5), (90, north + 5)], 2, False)])
    (shapes,), _ = self.go(0, north - 100)
    assert shapes.ends is None and len(shapes.surfaces) == 2


# says who it is, then the same width it hears, until nobody talks to it
ECHO = """
import os, pickle, sys
from openpilot.sunnypilot.selfdrive.ui.map_roads import Fix
out = os.fdopen(1, "wb")
def say(x):
  pickle.dump(x, out)
  out.flush()
say(Fix(1.0, os.getpid(), 0.0, True))
for line in sys.stdin:
  say(Fix(2.0, 0, float(line), True))
"""


class TestMapRoads(OpenpilotTestCase):
  def roads(self, *command: str) -> MapRoads:
    roads = MapRoads(list(command)) if command else MapRoads()
    self.addCleanup(roads.run, False)
    return roads

  def wait(self, condition) -> None:
    until = time.monotonic() + 30
    while not condition() and time.monotonic() < until:
      time.sleep(0.01)
    assert condition()

  @staticmethod
  def runs(pid: int) -> bool:
    try:
      os.kill(pid, 0)
    except ProcessLookupError:
      return False
    return True

  def test_it_only_runs_while_it_is_needed(self):
    roads = self.roads(sys.executable, "-c", ECHO)
    assert roads.fix is None and roads.shapes is None and not roads.tell(6.0)
    pids = []
    for _ in range(2):
      roads.run(True)
      roads.run(True)
      self.wait(lambda: roads.fix is not None)
      assert roads.fix is not None
      pids.append(roads.fix.number)
      assert roads.knows is None  # a new one has not heard what the last one did
      assert roads.tell(6.25) and roads.knows == 6.25
      self.wait(lambda: roads.fix is not None and roads.fix.along == 6.25)
      roads.run(False)
      assert roads.fix is None and not roads.tell(7.0)
      self.wait(lambda: not self.runs(pids[-1]))
    assert pids[0] != pids[1]

  def test_off_again_before_it_is_up(self):
    roads = self.roads(sys.executable, "-c", ECHO)
    for _ in range(3):
      roads.run(True)
      follower = roads._follower
      roads.run(False)
      assert follower is not None
      self.wait(lambda follower=follower: follower._process is not None and follower._process.poll() is not None)
      assert roads.fix is None and roads.shapes is None

  def test_when_it_stops_by_itself(self):
    for command in ((sys.executable, "-c", "print('hello')"), (sys.executable, "-c", "import sys; sys.exit(1)"), ("/no/such/program",)):
      roads = self.roads(*command)
      roads.run(True)
      follower = roads._follower
      assert follower is not None
      time.sleep(0.5)
      for _ in range(3):
        roads.run(True)
      assert roads._follower is follower and roads.shapes is None and roads.fix is None  # it is not started over and over
      roads.tell(6.0)

  def test_shapes_get_through(self):
    shapes = pickle.loads(pickle.dumps(replace(NOTHING, number=3, ends=12.0)))
    assert shapes.number == 3 and shapes.ends == 12.0 and shapes.gaps == ([], [])

  def test_the_real_one(self):
    write_map([MAIN, SIDE, ACROSS])
    gps = messaging.pub_sock("gpsLocationSP")
    roads = self.roads()
    roads.run(True)
    self.wait(lambda: roads.tell(6.5))

    def drive(ok: bool = True) -> None:
      message = messaging.new_message("gpsLocationSP", valid=ok)
      fix = message.gpsLocationSP
      fix.latitude, fix.longitude = place(2, 0)
      fix.hasFix = fix.fused = True
      fix.horizontalAccuracy, fix.speed = 2.0, 10.0
      gps.send(message.to_bytes())

    def heard() -> bool:
      drive()
      time.sleep(0.05)
      return roads.shapes is not None and roads.fix is not None and roads.fix.clear
    self.wait(heard)
    shapes, fix = roads.shapes, roads.fix
    assert shapes is not None and fix is not None and len(shapes.surfaces) == 1 and fix.number == shapes.number
    assert 0 <= time.monotonic() - fix.time < 5
    for _ in range(10):  # without a good place it says nothing
      drive(ok=False)
      time.sleep(0.05)
    fix = roads.fix
    time.sleep(3 * map_follower.LOOK_EVERY)
    assert roads.fix is fix
