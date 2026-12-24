"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.constants import CV
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.gap_meter import GapMeter

MPH = CV.MPH_TO_MS
DT = 1 / 20


class TestGapMeter(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.meter = GapMeter()

  def drive(self, seconds: float, gap: float | None, mph: float = 60, side: float = 0.0) -> None:
    for _ in range(round(seconds / DT)):
      self.meter.update(DT, None if gap is None else (gap * mph * MPH, side), mph * MPH)

  def test_only_the_line_while_there_is_room(self):
    self.drive(5, 2.4)
    assert self.meter.line == 1 and self.meter.number == 0
    assert self.meter.gap is not None and abs(self.meter.gap - 2.4) < 0.01 and self.meter.shown == 2.4

  def test_the_seconds_when_close(self):
    self.drive(5, 2.4)
    self.drive(2, 1.5)
    assert self.meter.number == 1 and self.meter.shown == 1.5
    self.drive(3, 1.9)  # not at the line
    assert self.meter.number == 1
    self.drive(3, 2.4)
    assert self.meter.number == 0 and self.meter.line == 1

  def test_the_number_can_be_read(self):
    self.drive(3, 2.2)
    self.drive(0.5, 1.6)
    self.drive(1.0, 2.4)
    assert self.meter.number == 1
    self.drive(1.5, 2.4)
    assert self.meter.number == 0

  def test_nothing_without_a_car_or_far_away(self):
    self.drive(3, None)
    assert self.meter.line == 0 and self.meter.gap is None
    self.drive(3, 6.0)
    assert self.meter.line == 0

  def test_nothing_in_slow_traffic(self):
    self.drive(3, 1.2, mph=12)
    assert self.meter.line == 0 and self.meter.number == 0
    self.drive(1, 1.2, mph=18)  # not yet
    assert self.meter.line == 0
    self.drive(1, 1.2, mph=25)
    assert self.meter.line == 1
    self.drive(1, 1.2, mph=18)  # and still
    assert self.meter.line == 1
    self.drive(1, 1.2, mph=0)
    assert self.meter.line == 0

  def test_losing_the_car_for_a_moment(self):
    self.drive(3, 1.5)
    self.drive(0.3, None)
    assert self.meter.line == 1 and self.meter.number == 1 and self.meter.shown == 1.5
    self.drive(1.0, None)
    assert self.meter.line == 0 and self.meter.number == 0 and self.meter.gap is None

  def test_another_car_cuts_in(self):
    self.drive(3, 3.0)
    self.drive(DT, 1.2)
    assert self.meter.shown == 1.2  # at once, not by way of everything in between
    ahead = self.meter.ahead
    self.drive(DT, 1.2, side=-3.5)
    assert self.meter.side == -3.5 and self.meter.ahead == ahead

  def test_tenths_do_not_flip(self):
    self.drive(3, 1.5)
    seen = set()
    for i in range(200):
      self.drive(DT, 1.55 + (0.012 if i % 7 < 4 else -0.012))
      seen.add(self.meter.shown)
    assert len(seen) == 1

  def test_clear(self):
    self.drive(3, 1.5)
    self.meter.clear()
    assert self.meter.line == 0 and self.meter.number == 0 and self.meter.gap is None
