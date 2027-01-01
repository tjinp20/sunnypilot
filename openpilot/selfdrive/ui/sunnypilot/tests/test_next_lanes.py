"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import next_lanes
from openpilot.sunnypilot.selfdrive.ui.next_lanes import MOST, SURE, NextLanes, Point, Road

ALONG = np.linspace(-10, 200, 43)
LANE, DT = 3.6, 0.05


def straight(middle: float = 0.0, left: float = -9.0, right: float = 9.0) -> Road:
  return Road(ALONG, np.full_like(ALONG, middle), np.full_like(ALONG, middle + left), np.full_like(ALONG, middle + right))


class TestNextLanes(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.lanes = NextLanes()

  def see(self, *points: Point, times: int = 1, v: float = 25.0, leads: tuple[tuple[float, float], ...] = (), road: Road | None = None) -> NextLanes:
    for _ in range(times):
      self.lanes.update(list(points), list(leads), v, DT, road or straight())
    return self.lanes

  def test_a_car_in_the_next_lane_once_it_is_sure(self):
    self.see((40, LANE, 0.0), times=SURE - 1)
    assert self.lanes.cars == []
    (car,) = self.see((40, LANE, 0.0)).cars
    assert abs(car.ahead - 40) < 0.1 and abs(car.off - LANE) < 0.1

  def test_what_stands_or_comes_towards_you_is_none(self):
    assert self.see((40, LANE, -25.0), (50, -LANE, -26.0), (60, -LANE, -50.0), times=40).cars == []

  def test_a_car_that_stops_stays(self):
    self.see((20, LANE, 0.0), times=SURE, v=10.0)
    for v in np.linspace(10, 0, 60):
      self.see((20, LANE, 0.0), v=float(v))
    assert len(self.see((20, LANE, 0.0), times=100, v=0.0).cars) == 1

  def test_your_own_lane_is_left_to_the_ones_openpilot_follows(self):
    assert self.see((40, 0.4, 0.0), times=40).cars == []

  def test_next_to_the_road_is_no_car(self):
    assert self.see((40, 8.0, 0.0), times=40, road=straight(right=5.0)).cars == []
    assert len(self.see((40, 8.0, 0.0), times=40, road=straight(right=9.0)).cars) == 1

  def test_two_points_side_by_side_are_one_car_and_it_does_not_move_when_one_goes(self):
    self.see((40, LANE - 0.5, 0.0), (40.3, LANE + 0.5, 0.0), times=40)
    (car,) = self.lanes.cars
    place = car.off
    self.see((40.3, LANE + 0.5, 0.0))
    assert len(self.lanes.cars) == 1 and abs(car.off - place) < 0.1

  def test_a_truck_is_one_and_two_cars_in_a_jam_are_two(self):
    assert len(self.see((40, LANE, 0.0), (49, LANE, 0.0), times=40, v=25.0).cars) == 1
    self.lanes.forget()
    assert len(self.see((20, LANE, 0.0), (28, LANE, 0.0), times=40, v=4.0).cars) == 2

  def test_a_gap_in_what_the_radar_says_does_not_show(self):
    self.see((40, LANE, -2.0), times=30)
    (car,) = self.lanes.cars
    before = car.ahead
    self.see(times=10)
    assert self.lanes.cars == [car] and abs(car.ahead - (before - 2.0 * 10 * DT)) < 0.1  # it goes on as it went
    self.see((car.ahead - 0.1, LANE, -2.0))
    assert self.lanes.cars == [car] and car.missing == 0
    self.see(times=20)
    assert self.lanes.cars == []

  def test_a_blip_is_never_shown(self):
    for i in range(100):
      self.see(*([(40, LANE, 0.0)] if i % 8 < 4 else []))
      assert self.lanes.cars == []

  def test_a_signpost_beside_it_does_not_take_its_place(self):
    self.see((40, LANE, 0.0), times=20)
    (car,) = self.lanes.cars
    for i in range(40):
      self.see((40, LANE, 0.0), (60 - 25 * DT * i, LANE + 1.0, -25.0))
    assert self.lanes.cars == [car] and abs(car.ahead - 40) < 0.3 and abs(car.speed) < 0.1

  def test_the_ones_openpilot_follows_are_not_drawn_twice(self):
    assert self.see((40, LANE, 0.0), times=40, leads=((40.5, LANE - 0.4),)).cars == []
    self.see((40, LANE, 0.0), times=SURE)
    assert len(self.lanes.cars) == 1
    self.see((40, LANE - 1.0, 0.0), leads=((40.0, LANE - 1.0),))  # it moves into your lane
    assert self.lanes.cars == []

  def test_a_car_beside_the_one_you_follow_stays(self):
    assert len(self.see((40, 0.0, 0.0), (41, LANE, 0.0), times=40, leads=((40.0, 0.0),)).cars) == 1

  def test_nothing_jumps_in_a_lane_change(self):
    self.see((40, LANE, 0.0), (60, -LANE, 0.0), times=30)
    before = {car.number: car.off for car in self.lanes.cars}
    at = 0.0
    for at in np.linspace(0, 1.7, 30):  # you move over to the left. Seen from you, all else goes to the right
      self.see((40, LANE + at, 0.0), (60, -LANE + at, 0.0), road=straight(middle=float(at)))
    self.see((40, LANE + at, 0.0), (60, -LANE + at, 0.0), road=straight(middle=float(at) - LANE, left=-5.4, right=12.6))  # and now it is another lane
    places = {car.number: car.off + at - LANE for car in self.lanes.cars}
    assert abs(places[0] - (before[0] + at)) < 0.1
    assert 1 not in places or abs(places[1] - (before[1] + at)) < 0.1

  def test_in_a_bend_it_stays_in_its_lane(self):
    bend = 6e-4 * np.maximum(ALONG, 0) ** 2
    road = Road(ALONG, bend, bend - 9, bend + 9)
    (car,) = self.see((70, float(np.interp(70, ALONG, bend)) - LANE, 0.0), times=40, road=road).cars
    assert abs(car.off + LANE) < 0.1

  def test_only_the_nearest_ones(self):
    points = [(20.0 + 15 * i, side, 0.0) for i in range(5) for side in (-LANE, LANE)]
    cars = self.see(*points, times=40).cars
    assert len(cars) == MOST and [car.ahead for car in cars] == sorted(car.ahead for car in cars) and cars[-1].ahead < 51

  def test_nonsense(self):
    rng = np.random.default_rng(3)
    for i in range(400):
      points = np.stack([rng.uniform(-20, 250, 14), rng.uniform(-30, 30, 14), rng.uniform(-60, 60, 14)], 1)
      points[rng.random((14, 3)) < 0.05] = np.nan
      road = Road(ALONG, rng.uniform(-20, 20, len(ALONG)), rng.uniform(-20, 0, len(ALONG)), rng.uniform(0, 20, len(ALONG)))
      lead = float(rng.uniform(0, 100)), float(rng.uniform(-5, 5))
      self.see(*((a, b, c) for a, b, c in points.tolist()), v=float(rng.uniform(-1, 40)), leads=(lead,) * (i % 3), road=road)
      assert all(np.isfinite([car.ahead, car.off, car.speed]).all() for car in self.lanes.cars)
      assert len(self.lanes._all) < 60
    assert next_lanes.MOST >= len(self.lanes.cars)
