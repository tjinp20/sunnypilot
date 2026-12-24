"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.constants import CV
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import traffic
from openpilot.sunnypilot.selfdrive.ui.traffic import TrafficWatch

MPH = CV.MPH_TO_MS
STEP = 0.1


class TestTraffic(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.watch, self.now = TrafficWatch(), 50.0

  def drive(self, seconds: float, speed: float, car_ahead: bool = True, limit: float = 0.0):
    for _ in range(round(seconds / STEP)):
      self.now += STEP
      self.watch.update(self.now, STEP, speed * MPH, car_ahead, limit * MPH)

  def test_a_jam_counts_from_where_it_began(self):
    self.drive(60, 65, limit=65)
    self.drive(100, 5, limit=65)
    assert self.watch.seconds is None  # it could still be a light at the end of a ramp
    self.drive(140, 5, limit=65)
    assert self.watch.seconds is not None and abs(self.watch.seconds - 240) < 1
    np.testing.assert_allclose(self.watch.total, 240, atol=1)

  def test_clear_road_ends_it_and_says_how_long(self):
    self.drive(60, 65)
    self.drive(600, 6)
    self.drive(4, 50)
    assert self.watch.seconds is not None and self.watch.cleared is None  # one gap in it is not the end
    self.drive(5, 50)
    assert self.watch.seconds is None and self.watch.cleared is not None and abs(self.watch.cleared - 600) < 2
    np.testing.assert_allclose(self.watch.total, 600, atol=2)
    self.drive(traffic.CLEAR_NOTE_SECONDS + 1, 60)
    assert self.watch.cleared is None

  def test_two_jams_add_up(self):
    for _ in range(2):
      self.drive(60, 65)
      self.drive(300, 6)
    self.drive(20, 65)
    np.testing.assert_allclose(self.watch.total, 600, atol=5)

  def test_the_next_one_begins_before_you_are_up_to_speed(self):
    self.drive(60, 65)
    self.drive(300, 6)
    self.drive(30, 38)
    self.drive(200, 6)
    assert self.watch.seconds is not None and self.watch.total > 480

  def test_streets_are_not_traffic(self):
    self.drive(60, 65, limit=65)
    self.drive(30, 30, limit=35)
    self.drive(400, 5, limit=35)
    assert self.watch.seconds is None and self.watch.total == 0

  def test_one_wrong_sign_does_not_end_it(self):
    self.drive(60, 65, limit=65)
    self.drive(300, 5, limit=65)
    self.drive(10, 5, limit=25)
    assert self.watch.seconds is not None

  def test_other_reasons_to_be_slow(self):
    for name, speed, car_ahead in (("nobody ahead", 5, False), ("parked", 0, True), ("a slow road", 22, True)):
      with self.subTest(name):
        self.watch = TrafficWatch()
        self.drive(60, 65)
        self.drive(900, speed, car_ahead)
        assert self.watch.seconds is None and self.watch.total == 0

  def test_slow_from_the_start_is_not_traffic(self):
    self.drive(900, 6)
    assert self.watch.seconds is None
