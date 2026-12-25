"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import json

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.home_place import DECIMALS, Whereabouts, dump_home, load_home
from openpilot.sunnypilot.selfdrive.ui.route_line import METERS_PER_DEGREE, meters_between
from openpilot.sunnypilot.sunnylink.athena.params_guard import is_local_param

HOME = (39.7392, -104.9903)


def north(meters: float) -> tuple[float, float]:
  return HOME[0] + meters / METERS_PER_DEGREE, HOME[1]


class TestHomePlace(OpenpilotTestCase):
  def test_saved_and_read_again(self):
    place = (39.739241, -104.990272)
    saved = json.loads(json.dumps(dump_home(place)))
    home = load_home(saved)
    assert home is not None and meters_between(home, place) < 10
    assert all(round(value, DECIMALS) == value for value in saved.values())  # no more exact than it needs to be

  def test_nonsense_is_no_home(self):
    for data in (None, [], "here", {}, {"latitude": 39.7}, {"latitude": "39.7", "longitude": -105}, {"latitude": 0, "longitude": 0},
                 {"latitude": 91, "longitude": 0}, {"latitude": float("nan"), "longitude": 1}, {"latitude": True, "longitude": 1}):
      assert load_home(data) is None, data

  def test_never_leaves_the_device(self):
    assert is_local_param("HomePlace")

  def test_at_home(self):
    whereabouts = Whereabouts()
    assert not whereabouts.at(HOME, 0)
    for meters, home in ((0, True), (90, True), (140, True), (170, False), (5000, False)):
      whereabouts.add(10, 1000, *north(meters), 5)
      assert whereabouts.at(HOME, 1000) == home, meters
      assert not whereabouts.at(None, 1000)

  def test_gps_gone_in_the_garage(self):
    whereabouts = Whereabouts()
    whereabouts.add(10, 1000, *HOME, 5)
    assert whereabouts.at(HOME, 1030)
    assert not whereabouts.at(HOME, 1500)  # driven on without GPS: nobody knows where that is
    assert not whereabouts.at(HOME, 0)  # from another drive

  def test_a_poor_fix_does_not_count(self):
    whereabouts = Whereabouts()
    whereabouts.add(10, 1000, *HOME, 200)
    whereabouts.add(10, 1000, 0, 0, 1)
    whereabouts.add(10, 1000, float("nan"), 1, 1)
    assert not whereabouts.at(HOME, 1000) and whereabouts.right_now(10) is None

  def test_right_now(self):
    whereabouts = Whereabouts()
    whereabouts.add(10, 1000, *HOME, 5)
    assert whereabouts.right_now(12) == HOME
    assert whereabouts.right_now(20) is None
    whereabouts.forget()
    assert whereabouts.right_now(12) is None
