"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import unittest

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.road_map import MOST_ROADS, RoadMap, Way, beside, spaced, turned
from openpilot.sunnypilot.selfdrive.ui.road_shapes import NOTHING, lay


def way(*points: tuple[float, float], lanes: int = 0, one_way: bool = False, number: int = 0) -> Way:
  return Way(np.array(points, float), lanes, one_way, number)


# you drive north on it, along x = 0
MAIN = way((0, -100), (0, 0), (0, 100), (0, 200), (0, 400), number=1)


def look(*ways: Way, at: tuple[float, float] = (1.5, 20), heading: float = 0.0):
  roads = RoadMap(list(ways))
  spot = roads.locate(np.array(at, float), heading)
  assert spot is not None
  route = roads.route(spot)
  return route, roads.around(route)


class TestWhereYouAre(unittest.TestCase):
  def test_the_nearest_road_that_goes_your_way(self):
    across = way((-200, 0), (0, 0), (200, 0), number=2)
    roads = RoadMap([MAIN, across])
    for heading, number, forward in ((0, 1, True), (180, 1, False), (90, 2, True), (270, 2, False)):
      spot = roads.locate(np.array([3.0, 3.0]), heading)
      assert spot is not None and (roads.ways[spot.way].number, spot.forward) == (number, forward)

  def test_none_when_there_is_no_such_road(self):
    assert RoadMap([]).locate(np.zeros(2), 0.0) is None
    roads = RoadMap([MAIN])
    assert roads.locate(np.array([40.0, 50.0]), 0.0) is None  # a parking lot
    assert roads.locate(np.array([0.0, 50.0]), 70.0) is None
    assert RoadMap([way((0, 0), (0, 100), one_way=True)]).locate(np.array([0.0, 50.0]), 180.0) is None  # nobody drives that way

  def test_it_stays_on_the_road_you_were_on(self):
    beside_it = way((8, -100), (8, 400), number=2)
    roads = RoadMap([MAIN, beside_it])
    for stay, number in ((None, 2), (1, 1), (2, 2)):
      spot = roads.locate(np.array([4.5, 50.0]), 0.0, stay)
      assert spot is not None and roads.ways[spot.way].number == number
    spot = roads.locate(np.array([8.0, 50.0]), 0.0, 1)
    assert spot is not None and roads.ways[spot.way].number == 2  # but not when it is clearly the other one


class TestWhatMeetsYours(unittest.TestCase):
  def test_a_side_street_on_each_side(self):
    route, roads = look(MAIN, way((0, 100), (120, 100), number=2), way((-90, 200), (0, 200), number=3))
    assert route.ends is None
    first, second = sorted(roads, key=lambda road: road.meets or 0)
    assert first.meets is not None and second.meets is not None
    np.testing.assert_allclose((first.meets, second.meets), (80, 180), atol=1)
    np.testing.assert_allclose((first.side[0], first.side[-1]), (0, 120), atol=1)  # to the right
    np.testing.assert_allclose((second.side[0], second.side[-1]), (0, -90), atol=1)
    assert min(first.angle, second.angle) > 85

  def test_a_road_across_is_one_on_each_side(self):
    _, roads = look(MAIN, way((-100, 100), (0, 100), (100, 100), number=2))
    assert sorted(float(np.sign(road.side[-1])) for road in roads) == [-1, 1]

  def test_a_bridge_over_yours_is_not_a_junction(self):
    _, roads = look(MAIN, way((-100, 50), (100, 50), number=2))
    assert roads == []

  def test_yours_goes_on_when_its_name_changes(self):
    route, roads = look(way((0, 0), (0, 100), number=1), way((0, 100), (10, 200), (30, 300), number=2))
    assert route.ends is None and roads == [] and route.along[-1] > 200

  def test_a_fork_and_a_ramp(self):
    ramp = way((0, 100), (6, 160), (30, 230), (90, 260), lanes=1, one_way=True, number=2)
    route, (road,) = look(MAIN, ramp)
    assert route.ends is None and road.one_way and road.angle < 15 and road.half < 3
    np.testing.assert_allclose(road.meets, 80, atol=1)
    joins = way((90, 20), (30, 50), (6, 120), (0, 200), lanes=1, one_way=True, number=2)  # coming in from behind
    _, (road,) = look(MAIN, joins)
    assert road.along[-1] < road.along[0] and road.angle < 15

  def test_the_other_half_of_a_divided_road(self):
    yours, other = way((0, -100), (0, 400), lanes=2, one_way=True, number=1), way((-16, 400), (-16, -100), lanes=2, one_way=True, number=2)
    _, (road,) = look(yours, other)
    assert road.meets is None and road.one_way
    np.testing.assert_allclose(road.side, -16, atol=0.5)
    _, roads = look(yours, way((-80, 400), (-80, -100), one_way=True, number=2))  # too far off to be that
    assert roads == []

  def test_the_other_half_of_a_long_one(self):
    """However long it is, however few points it has and wherever it starts."""
    for every in (100, 1000, 2500):
      line = [float(y) for y in range(-7500, 7501, every)]
      yours = way(*((0.0, y) for y in line), lanes=2, one_way=True, number=1)
      other = way(*((-16.0, y) for y in line[::-1]), lanes=2, one_way=True, number=2)
      for y in range(-5000, 5001, 330):
        _, roads = look(yours, other, at=(0, y))
        assert len(roads) == 1, (every, y)
        np.testing.assert_allclose((roads[0].along[0], roads[0].along[-1]), (-45, 230), atol=9)

  def test_where_a_road_becomes_divided_the_other_half_is_there_once(self):
    apart = way((-14, 1300), (-14, 160), (0, 100), lanes=2, one_way=True, number=2)
    together = way((0, -300), (0, 100), number=1), way((0, 100), (0, 1300), lanes=2, one_way=True, number=3)
    for y in (-60, 20, 90, 130):  # it is ahead of you, and then behind you
      _, roads = look(*together, apart, at=(0, y))
      covered = np.zeros(230, int)
      for road in roads:
        on = np.arange(230)
        covered += (on > road.along.min() + 1) & (on < road.along.max() - 1)
      assert covered.max() == 1, y
      assert covered[max(0, 105 - y):215].mean() > 0.95, y  # and it goes on, with no more than a small gap

  def test_a_side_street_inside_a_tight_bend(self):
    """Past the middle of the bend it would be just as near to another part of your road."""
    turn = np.radians(np.arange(0, 91, 6))
    bend = [(60 - 60 * math.cos(a), 100 + 60 * math.sin(a)) for a in turn]
    yours = way((0, -100), (0, 60), *bend, (300, 160), number=1)
    _, roads = look(yours, way((0, 60), (200, 60), number=2), at=(0, 0))
    (road,) = roads
    assert road.side[-1] > 30 and np.ptp(road.along) < 15
    _, (road,) = look(yours, way((0, 60), (-200, 60), number=2), at=(0, 0))  # there is room on the outside
    assert road.side[-1] < -150

  def test_where_yours_ends(self):
    yours = way((0, 0), (0, 120), number=1)
    route, roads = look(yours, way((-100, 120), (0, 120), (100, 120), number=2))
    assert route.ends is not None and len(roads) == 2
    np.testing.assert_allclose(route.ends, 100, atol=1)
    route, _ = look(yours)  # a dead end, or the map just stops
    assert route.ends is None
    route, _ = look(yours, way((0, 300), (0, 120), one_way=True, number=2), way((0, 120), (100, 120), number=3))  # straight on is one way, against you
    assert route.ends is None

  def test_a_road_in_a_circle_comes_to_an_end(self):
    turn = np.radians(np.arange(0, 361, 10))
    circle = Way(np.round(np.stack([25 * np.cos(turn), 25 * np.sin(turn)], 1), 3), 1, True, 1)
    roads = RoadMap([circle, way((25, 0), (200, 0), number=2)])
    spot = roads.locate(circle.points[5], -40.0)
    assert spot is not None
    route = roads.route(spot)
    assert route.along[-1] < 260
    roads.around(route)

  def test_along_a_bend(self):
    turn = np.radians(np.linspace(0, 90, 19))
    bend = Way(np.stack([100 * (1 - np.cos(turn)), 100 * np.sin(turn)], 1), 2, False, 1)
    route, _ = look(bend, at=(0, 1))
    assert turned(route, 0.0, 0.0) < 8
    assert turned(route, 80.0, 0.0) > 35  # further on it points another way
    assert turned(route, 80.0, math.degrees(80 / 100)) < 8
    along, side = beside(np.array([[100 - 95 * math.cos(0.8), 95 * math.sin(0.8)]]), route)
    np.testing.assert_allclose((along[0], side[0]), (79, 5), atol=1.5)

  def test_a_road_that_turns_back_on_itself(self):
    there_and_back = way((0, 0), (0, 60), (0, 0), (0, -50), number=1)
    route, roads = look(there_and_back, way((0, 60), (40, 60), number=2), at=(1, 30))
    assert np.isfinite(route.along).all() and all(np.isfinite(road.side).all() for road in roads)

  def test_never_more_than_the_screen_can_take(self):
    yours = way(*((0, north) for north in range(-100, 400, 5)), number=1)
    _, roads = look(yours, *(way((0, north), (100, north), number=north) for north in range(-90, 390, 5)))
    assert len(roads) == MOST_ROADS and max(abs(road.meets or 0) for road in roads) <= 45

  def test_what_goes_on_past_the_end_of_it_does_not_meet_it(self):
    yours = way(*((0, north) for north in range(-400, 1000, 100)), number=1)
    route, roads = look(yours)
    assert roads == [] and route.ends is None and route.whole == (False, False)
    route, roads = look(way((0, 0), (0, 400), number=1), way((-100, 0), (0, 0), (100, 0), number=2))  # you just turned onto it
    assert route.whole == (True, False) and len(roads) == 2 and all(road.meets == -20 for road in roads)

  def test_points_every_few_meters(self):
    points, far = spaced(np.array([(0, 0), (0, 0), (0, 12), (9, 12)], float), 5.0)
    assert np.diff(far).max() <= 5 and far[-1] == 21 and points[-1].tolist() == [9, 12]


class TestShapes(unittest.TestCase):
  def test_a_side_street_opens_your_edge_line(self):
    route, roads = look(MAIN, way((0, 100), (120, 100), number=2))
    shapes = lay(roads, route.ends, 6.0)
    left, right = shapes.gaps
    assert left == [] and len(right) == 1 and right[0][0] < 80 < right[0][1] and right[0][1] - right[0][0] < 30
    (start, stop), = shapes.crossings
    assert start < 75 < 85 < stop
    assert shapes.yellow.all() and len(shapes.yellow) > 0
    paint = shapes.side[shapes.paint]
    assert len(paint) == len(shapes.yellow) and paint.min() > 6  # none of it on your own road
    on, off = shapes.off(np.array([80.0, 80.0]), np.array([30.0, -30.0]))
    assert on < 0 < off

  def test_a_ramp_has_white_edges_and_does_not_stop_your_lanes(self):
    ramp = way((0, 100), (6, 160), (30, 230), (90, 260), lanes=1, one_way=True, number=2)
    route, roads = look(MAIN, ramp)
    shapes = lay(roads, route.ends, 6.0)
    assert shapes.crossings == [] and not shapes.yellow.any() and len(shapes.gaps[1]) == 1

  def test_the_other_half_never_overlaps_yours(self):
    yours, other = way((0, -100), (0, 400), lanes=2, one_way=True, number=1), way((-9, 400), (-9, -100), lanes=2, one_way=True, number=2)
    route, roads = look(yours, other)
    shapes = lay(roads, route.ends, 8.0)
    assert shapes.gaps == ([], []) and shapes.side[shapes.surfaces[0]].max() < -8

  def test_nothing(self):
    assert NOTHING.surfaces == NOTHING.crossings == [] and len(NOTHING.along) == 0 and NOTHING.ends is None
    assert np.isinf(NOTHING.off(np.zeros(2), np.zeros(2))).all()
