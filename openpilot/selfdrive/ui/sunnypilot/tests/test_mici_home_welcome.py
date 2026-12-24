"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import datetime
import json
from unittest import mock

import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import home_welcome
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home_welcome import MiciHomeWelcome, Readiness
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import MousePos


def utc(hour: int, minute: int = 0) -> datetime.datetime:
  return datetime.datetime(2026, 12, 23, hour, minute, tzinfo=datetime.UTC)


class TestMiciHomeWelcome(OpenpilotTestCase):
  def test_local_hour_follows_the_longitude(self):
    assert home_welcome.local_hour(utc(23, 30), -75.0) == 18.5  # US east coast
    assert home_welcome.local_hour(utc(23, 30), -118.2) == 15.5  # US west coast
    assert home_welcome.local_hour(utc(23, 30), 139.7) == 8.5  # Tokyo, already tomorrow
    assert home_welcome.local_hour(utc(2), -75.0) == 21.0  # wraps back past midnight
    assert home_welcome.local_hour(utc(12), 0.0) == 12.0

  def test_no_position_means_no_local_hour(self):
    assert home_welcome.local_hour(utc(12), None) is None
    assert home_welcome.local_hour(utc(12), 500.0) is None

  def test_greeting_by_time_of_day(self):
    for hour, text in ((4, "Good morning"), (11.9, "Good morning"), (12, "Good afternoon"), (16.9, "Good afternoon"),
                       (17, "Good evening"), (23.5, "Good evening"), (0, "Good evening"), (3.9, "Good evening")):
      with self.subTest(hour=hour):
        assert home_welcome.greeting(hour) == text

  def test_greeting_without_a_clock_or_position(self):
    assert home_welcome.greeting(None) == "Welcome back"

  def test_last_longitude(self):
    assert home_welcome.last_longitude(json.dumps({"latitude": 39.0, "longitude": -77.1})) == -77.1
    for position in (None, "", "{}", "not json", "[]", json.dumps({"latitude": 39.0}), json.dumps({"latitude": "x", "longitude": 1}),
                     json.dumps({"latitude": 0.0, "longitude": 0.0})):
      with self.subTest(position=position):
        assert home_welcome.last_longitude(position) is None

  def test_readiness_says_the_most_pressing_thing(self):
    assert home_welcome.readiness(0, car_known=True, always_offroad=False) == Readiness.READY
    assert home_welcome.readiness(0, car_known=False, always_offroad=False) == Readiness.NO_CAR
    assert home_welcome.readiness(0, car_known=True, always_offroad=True) == Readiness.ALWAYS_OFFROAD
    assert home_welcome.readiness(0, car_known=False, always_offroad=True) == Readiness.ALWAYS_OFFROAD
    # alerts come first, whatever else is true
    for car_known in (False, True):
      for always_offroad in (False, True):
        assert home_welcome.readiness(2, car_known=car_known, always_offroad=always_offroad) == Readiness.ATTENTION

  def test_never_ready_when_something_is_wrong(self):
    for alert_count in (0, 1, 3):
      for car_known in (False, True):
        for always_offroad in (False, True):
          ready = home_welcome.readiness(alert_count, car_known, always_offroad) == Readiness.READY
          assert ready == (alert_count == 0 and car_known and not always_offroad)

  def test_always_offroad_before_the_first_params_read(self):
    # the app draws home before ui_state has read the params for the first time
    had, value = hasattr(ui_state, "always_offroad"), getattr(ui_state, "always_offroad", None)
    try:
      if had:
        del ui_state.always_offroad
      assert home_welcome.always_offroad() is False
    finally:
      if had:
        ui_state.always_offroad = value
    with mock.patch.object(ui_state, "always_offroad", True, create=True):
      assert home_welcome.always_offroad() is True

  def test_readiness_text(self):
    assert home_welcome.readiness_text(Readiness.READY, 0) == "Ready to drive"
    assert home_welcome.readiness_text(Readiness.ATTENTION, 1) == "1 thing needs a look"
    assert home_welcome.readiness_text(Readiness.ATTENTION, 3) == "3 things need a look"
    assert home_welcome.readiness_text(Readiness.ALWAYS_OFFROAD, 0) == "Always offroad is on"
    assert home_welcome.readiness_text(Readiness.NO_CAR, 0) == "Start your car to set up"
    assert set(home_welcome.DOT_COLORS) == set(Readiness)

  def test_background_is_black_with_a_glow_on_the_right(self):
    pixels = home_welcome.glow_pixels(536, 240)
    assert pixels.shape == (240, 536, 4) and pixels.dtype.name == 'uint8'
    assert (pixels[..., 3] == 255).all()  # opaque, it is the background
    assert pixels[:, :150, :3].max() <= 12  # dark under the text on the left
    r, g, b = (int(v) for v in pixels[10, 520, :3])
    assert r > 80 and r > g and r > b  # warm in the top right corner

  def _home(self, alert_count: int):
    home = object.__new__(MiciHomeWelcome)
    home._rect = rl.Rectangle(0, 0, 536, 240)
    home._chip_rect = rl.Rectangle(16, 128, 280, 46)
    home.opened = []
    home._alert_count_callback = lambda: alert_count
    home._on_alerts_click = lambda: home.opened.append("alerts")
    home._on_settings_click = lambda: home.opened.append("settings")
    return home

  def test_tap_on_the_chip_opens_the_alerts(self):
    home = self._home(alert_count=2)
    home._handle_mouse_release(MousePos(100, 150))
    assert home.opened == ["alerts"]

  def test_other_taps_are_the_stock_ones(self):
    home = self._home(alert_count=2)
    home._handle_mouse_release(MousePos(100, 40))  # left side: settings
    home._handle_mouse_release(MousePos(500, 200))  # right side: alerts
    assert home.opened == ["settings", "alerts"]

    # with nothing to look at, the chip is not a button and the right side does nothing
    home = self._home(alert_count=0)
    home._handle_mouse_release(MousePos(100, 150))
    home._handle_mouse_release(MousePos(500, 200))
    assert home.opened == ["settings"]
