"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.route_line import METERS_PER_DEGREE, MOST_POINTS, Place, RouteRecorder, flat_line, meters_between

START = (39.74, -104.99)


def place(east: float, north: float) -> Place:
  """Meters from the start."""
  return START[0] + north / METERS_PER_DEGREE, START[1] + east / METERS_PER_DEGREE / math.cos(math.radians(START[0]))


class TestRouteLine(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.places: list[Place] = []
    self.recorder = RouteRecorder(self.places)

  def test_meters(self):
    np.testing.assert_allclose(meters_between(START, place(300, 400)), 500, rtol=1e-3)

  def test_standing_still_adds_nothing(self):
    for second in range(100):
      self.recorder.add(second, *place(second % 3, 0))
    assert len(self.places) == 1

  def test_a_long_drive_stays_small(self):
    for second in range(4 * 3600):
      self.recorder.add(second, *place(30 * second, 0))
    assert MOST_POINTS / 2 <= len(self.places) < MOST_POINTS
    gaps = [meters_between(a, b) for a, b in zip(self.places, self.places[1:], strict=False)]
    assert max(gaps[:-1]) < 3 * min(gaps[:-1])  # and even
    np.testing.assert_allclose(sum(gaps), 30 * 4 * 3600, rtol=0.01)

  def test_wrong_fixes_are_left_out(self):
    self.recorder.add(0, *START)
    self.recorder.add(1, 0.0, 0.0)
    self.recorder.add(1, float("nan"), 0.0)
    self.recorder.add(1, *place(20_000, 0))
    self.recorder.add(1, *place(30, 0), 200.0)
    assert self.places == [START]
    self.recorder.add(2, *place(40, 0))
    assert len(self.places) == 2

  def test_goes_on_after_a_tunnel(self):
    self.recorder.add(0, *START)
    self.recorder.add(120, *place(3000, 0))
    assert len(self.places) == 2

  def test_lies_flat_and_starts_on_the_left(self):
    for angle in range(0, 360, 30):
      with self.subTest(angle=angle):
        a = math.radians(angle)
        shape = [(x, 80 * math.sin(x / 300)) for x in range(0, 3000, 50)]
        line = flat_line([place(x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)) for x, y in shape], 200)
        assert line is not None and line.shape == (200, 2)
        wide, tall = np.ptp(line, axis=0)
        assert wide > 2800 and tall < 250 and line[0, 0] < line[-1, 0]
        steps = np.hypot(*np.diff(line, axis=0).T)
        assert steps[2:-2].max() < 1.1 * steps[2:-2].min()

  def test_it_is_not_mirrored(self):
    left_turn = [place(x, 0) for x in range(0, 2000, 50)] + [place(2000, y) for y in range(0, 800, 50)]
    line = flat_line(left_turn, 200)
    assert line is not None
    a, b = line[50] - line[0], line[-1] - line[-20]
    assert a[0] * b[1] - a[1] * b[0] < 0  # to the left, with y down

  def test_too_little_of_it(self):
    assert flat_line([], 100) is None
    assert flat_line([place(20 * i, 0) for i in range(8)], 100) is None
    assert flat_line([place(100 * math.cos(i), 100 * math.sin(i)) for i in range(40)], 100) is None
