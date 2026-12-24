"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.constants import CV
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.speed_notes import Slowdown, SpeedSign, Why

MPH = CV.MPH_TO_MS


class TestSpeedSign(OpenpilotTestCase):
  def read(self, sign: SpeedSign, limit: float, speed: float, last: float = 0.0, offset: float = 0.0, is_metric: bool = False):
    units = CV.KPH_TO_MS if is_metric else MPH
    sign.update(limit * units, last * units, offset * units, speed * units, is_metric)
    return sign.limit, sign.known_now, sign.over

  def test_number(self):
    assert self.read(SpeedSign(), 45, 40) == (45, True, False)
    assert self.read(SpeedSign(), 80, 70, is_metric=True) == (80, True, False)
    assert self.read(SpeedSign(), 0, 40) == (None, False, False)

  def test_amber_only_when_well_over(self):
    sign = SpeedSign()
    assert [self.read(sign, 45, speed)[2] for speed in (45, 50, 51, 50, 49)] == [False, False, True, True, False]
    assert not self.read(SpeedSign(), 80, 90, is_metric=True)[2] and self.read(SpeedSign(), 80, 91, is_metric=True)[2]

  def test_your_own_offset_counts(self):
    assert not self.read(SpeedSign(), 45, 55, offset=10)[2]
    assert self.read(SpeedSign(), 45, 56, offset=10)[2]
    assert not self.read(SpeedSign(), 45, 50, offset=-5)[2]  # an offset below the limit does not make the limit too fast

  def test_an_old_limit_never_warns(self):
    assert self.read(SpeedSign(), 0, 90, last=45) == (45, False, False)

  def test_clear(self):
    sign = SpeedSign()
    self.read(sign, 45, 90)
    sign.clear()
    assert (sign.limit, sign.known_now, sign.over) == (None, False, False)


class TestSlowdown(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.slowdown, self.now = Slowdown(), 100.0

  def run_for(self, seconds: float, *, for_curve=False, target=55.0, speed=55.0, set_speed=55.0, limit: float | None = None):
    seen = []
    for _ in range(round(seconds / 0.05)):
      self.now += 0.05
      self.slowdown.update(self.now, for_curve, target * MPH, speed * MPH, set_speed * MPH, None if limit is None else limit * MPH)
      seen.append(self.slowdown.why)
    return seen

  def test_curve(self):
    assert set(self.run_for(5)) == {None}
    seen = self.run_for(4, for_curve=True, target=40)
    assert seen[0] is None and seen[-1] == Why.CURVE
    assert self.run_for(4, for_curve=True, target=40, speed=40)[-1] == Why.CURVE  # until it is over, also once you are slow enough
    assert self.run_for(1)[-1] is None

  def test_a_moment_is_not_a_slowdown(self):
    assert set(self.run_for(0.2, for_curve=True, target=40) + self.run_for(3)) == {None}

  def test_nothing_when_the_curve_asks_for_nothing(self):
    assert set(self.run_for(5, for_curve=True, target=54.5)) == {None}  # hardly slower
    assert set(self.run_for(5, for_curve=True, target=50, speed=45)) == {None}  # you are slower already

  def test_a_note_stays_long_enough_to_read(self):
    self.run_for(0.6, for_curve=True, target=40)
    seen = self.run_for(4)
    assert 2.5 < seen.count(Why.CURVE) * 0.05 < 3.1 and seen[-1] is None

  def test_lower_limit_until_you_are_down_to_it(self):
    assert set(self.run_for(3, limit=55)) == {None}
    assert self.run_for(3.5, limit=45)[-1] == Why.LIMIT
    assert self.run_for(1, limit=45, speed=45)[-1] is None

  def test_first_or_higher_limit_is_no_reason(self):
    assert set(self.run_for(3, limit=45)) == {None}
    assert set(self.run_for(3, limit=65)) == {None}

  def test_higher_limit_takes_it_back(self):
    self.run_for(1, limit=55)
    self.run_for(3.5, limit=45)
    assert self.run_for(0.2, limit=55)[-1] is None

  def test_limit_note_does_not_stay_forever(self):
    self.run_for(1, limit=55)
    assert self.run_for(15, limit=45)[-1] is None  # behind you, or you keep your foot down

  def test_curve_goes_before_the_limit(self):
    self.run_for(1, limit=55)
    self.run_for(1, limit=45)
    assert self.run_for(1, limit=45, for_curve=True, target=35)[-1] == Why.CURVE

  def test_age_begins_with_each_note(self):
    self.run_for(0.6, for_curve=True, target=40)
    assert 0 <= self.slowdown.age < 0.3
    self.run_for(2, for_curve=True, target=40)
    assert 1.9 < self.slowdown.age < 2.4
    self.slowdown.clear()
    assert self.slowdown.why is None and self.slowdown.age == 0
