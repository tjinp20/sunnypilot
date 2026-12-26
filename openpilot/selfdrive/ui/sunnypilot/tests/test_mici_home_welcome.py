"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import datetime
import itertools
import json
from types import SimpleNamespace
from unittest import mock

import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import home_welcome
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home_welcome import MiciHomeWelcome, Readiness
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import MousePos
from openpilot.system.ui.sunnypilot.widgets import road_scene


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

  def test_last_position(self):
    assert home_welcome.last_position(json.dumps({"latitude": 39.0, "longitude": -105.0})) == (39.0, -105.0)
    for position in (None, "", "{}", "not json", "[]", json.dumps({"latitude": 39.0}), json.dumps({"latitude": "x", "longitude": 1}),
                     json.dumps({"latitude": 0.0, "longitude": 0.0}), json.dumps({"latitude": 95.0, "longitude": 1.0})):
      with self.subTest(position=position):
        assert home_welcome.last_position(position) is None

  def test_sun_height(self):
    # sunrise and sunset from the almanac, when the sun is on the horizon to within a degree or so
    for when, latitude, longitude, climbing in (
      (datetime.datetime(2026, 12, 23, 14, 18), 39.74, -104.99, True),  # Denver, 7:18 am
      (datetime.datetime(2026, 12, 23, 23, 40), 39.74, -104.99, False),  # 4:40 pm
      (datetime.datetime(2026, 6, 21, 11, 32), 39.74, -104.99, True),  # 5:32 am
      (datetime.datetime(2026, 6, 22, 2, 31), 39.74, -104.99, False),  # 8:31 pm, already tomorrow in UTC
    ):
      with self.subTest(when=when):
        height, rising = home_welcome.sun_height(when.replace(tzinfo=datetime.UTC), latitude, longitude)
        assert abs(height) < 2 and rising == climbing

  def test_sky_follows_the_sun_outside(self):
    denver = (39.74, -104.99)
    assert home_welcome.sky_look(utc(19), denver) == road_scene.DAY  # noon
    assert home_welcome.sky_look(utc(5), denver) == road_scene.NIGHT  # 10 pm
    evening = home_welcome.sky_look(utc(23, 39), denver)
    assert 0 < evening.height < 0.62 and evening.low[0] > evening.low[2]  # the sun on the horizon in a warm sky
    summer = datetime.datetime(2026, 6, 21, 23, 39, tzinfo=datetime.UTC)
    assert home_welcome.sky_look(summer, denver) == road_scene.DAY  # the same clock time in June

  def test_sky_changes_slowly(self):
    for latitude in (0.0, 39.74, 55.0, -33.9):  # closer to the poles dusk turns straight into dawn at midnight in summer
      looks = [home_welcome.sky_look(utc(0) + datetime.timedelta(minutes=i), (latitude, -104.99)) for i in range(24 * 60 + 1)]
      for a, b in itertools.pairwise(looks):
        assert abs(a.height - b.height) < 0.12

  def test_evening_sky_without_a_clock_or_position(self):
    assert home_welcome.sky_look(None, (39.74, -104.99)) == home_welcome.sky_look(utc(17), None) == road_scene.DUSK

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

  def _refreshed(self, car: str = "HONDA_CRV_6G", car_on_road: bool = True, season_scenes: bool = True, clock: bool = True):
    """What the home screen makes of the car, the clock and the switches."""
    home = object.__new__(MiciHomeWelcome)
    home._platforms, home._car_picture = {}, mock.Mock()
    CP = SimpleNamespace(carFingerprint=car, brand="honda", notCar=False) if car else None
    params = {"LastGPSPositionFused": json.dumps({"latitude": 39.74, "longitude": -104.99})}
    with mock.patch.object(ui_state, "CP", CP), mock.patch.object(ui_state, "params", mock.Mock(get=params.get)), \
         mock.patch.object(ui_state, "car_on_road", car_on_road), mock.patch.object(ui_state, "season_scenes", season_scenes), \
         mock.patch.object(home_welcome, "system_time_valid", return_value=clock):
      home._refresh()
    return home

  def test_the_detected_car_is_on_the_road(self):
    for car, on, expected in (("HONDA_CRV_6G", True, "HONDA_CRV_6G"), ("HONDA_CRV_6G", False, ""), ("", True, "")):
      with self.subTest(car=car, on=on):
        self._refreshed(car, car_on_road=on)._car_picture.set_car.assert_called_once_with(expected)

  def test_the_moon_is_the_real_one(self):
    phase = self._refreshed()._moon_phase
    assert phase is not None and 0 <= phase < 1
    assert self._refreshed(season_scenes=False)._moon_phase is None
    assert self._refreshed(clock=False)._moon_phase is None

  def _starting(self, **now):
    """Two seconds after the car was turned on, with the greeting in full swing and nothing from the car yet."""
    home = object.__new__(MiciHomeWelcome)
    home._rect = rl.Rectangle(now.get("x", 0), 0, 536, 240)
    home._wake_pending, home._wake_start = False, now.get("words")
    home._car_picture = mock.Mock(settled=lambda at: now.get("parked", False))
    sm = {"carState": SimpleNamespace(standstill=now.get("standstill", False))}
    with mock.patch.object(ui_state, "sm", sm), mock.patch.object(ui_state, "received_since_started", lambda service: "standstill" in now), \
         mock.patch.object(type(ui_state), "engaged", now.get("engaged", False)), \
         mock.patch.object(home_welcome, "get_alert", return_value=now.get("alert")):
      return home.keeps_the_screen(now.get("since", 2.0))

  def test_the_greeting_plays_to_its_end(self):
    assert self._starting()  # the car is still pulling up
    assert self._starting(words=1.0, parked=True)  # the words are still coming in
    assert not self._starting(parked=True)
    assert self._starting(standstill=True)  # the car is on and stands still

  def test_nothing_waits_for_the_greeting(self):
    assert not self._starting(standstill=False)  # you drive off
    assert not self._starting(engaged=True)
    assert not self._starting(alert=object())
    assert not self._starting(since=home_welcome.LONGEST_GREETING + 0.1)
    assert not self._starting(x=-400)  # you swiped to the driving screen yourself

  def _home(self, alert_count: int):
    home = object.__new__(MiciHomeWelcome)
    home._rect = rl.Rectangle(0, 0, 536, 240)
    home._chip_rect = rl.Rectangle(16, 128, 280, 46)
    home._did_long_press = False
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

  def test_a_long_press_opens_nothing(self):
    # holding the home screen switches experimental mode on this base, so letting go must not also open a page
    for position in (MousePos(100, 150), MousePos(100, 40), MousePos(500, 200)):  # chip, settings side, alerts side
      with self.subTest(position=position):
        home = self._home(alert_count=2)
        home._did_long_press = True
        home._handle_mouse_release(position)
        assert home.opened == []
        assert not home._did_long_press  # the next tap is a normal tap again
