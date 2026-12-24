"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import itertools

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.sky import darkness, local_time, moon_phase

DENVER = (39.74, -104.99)


def utc(*when: int) -> datetime.datetime:
  return datetime.datetime(*when, tzinfo=datetime.UTC)


class TestSky(OpenpilotTestCase):
  def test_dark_at_night_only(self):
    assert darkness(utc(2026, 12, 23, 19), DENVER) == 0  # noon
    assert darkness(utc(2026, 12, 23, 23), DENVER) == 0  # 4 pm, the sun is still up
    assert 0 < darkness(utc(2026, 12, 24, 0, 5), DENVER) < 1  # dusk
    assert darkness(utc(2026, 12, 24, 5), DENVER) == 1  # 10 pm

  def test_day_when_nobody_knows(self):
    assert darkness(None, DENVER) == darkness(utc(2026, 12, 24, 5), None) == 0

  def test_no_jumps(self):
    levels = [darkness(utc(2026, 12, 23) + datetime.timedelta(minutes=i), DENVER) for i in range(24 * 60)]
    assert max(abs(a - b) for a, b in itertools.pairwise(levels)) < 0.05

  def test_moon_phase_against_the_almanac(self):
    for when, phase in ((utc(2024, 4, 8, 18, 21), 0.0), (utc(2025, 3, 14, 6, 55), 0.5), (utc(2026, 8, 12, 17, 37), 0.0), (utc(2026, 12, 24, 1, 28), 0.5)):
      with self.subTest(when=when):
        off = abs(moon_phase(when) - phase)
        assert min(off, 1 - off) < 0.025  # 0.7 of a day

  def test_the_day_is_the_one_where_you_are(self):
    local = local_time(utc(2026, 12, 24, 5), DENVER[1])
    assert local is not None and local.date() == datetime.date(2026, 12, 23)
