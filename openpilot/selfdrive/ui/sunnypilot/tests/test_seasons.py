"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import os
import tempfile
from typing import Any
from unittest import mock

import raylib_nb as rl

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.tests.test_sunrise_spinner import FPS, SCREEN, FakeRaylib, horizon_light
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets import road_scene, screen_saver, seasons, sunrise_spinner
from openpilot.system.ui.sunnypilot.widgets.road_scene import RoadScene
from openpilot.system.ui.sunnypilot.widgets.screen_saver import NightRoadScreenSaver
from openpilot.system.ui.sunnypilot.widgets.seasons import Fall, Halloween, NewYear, Spring, Summer, season_on
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import SunriseSpinner

ALL = (NewYear, Spring, Summer, Fall, Halloween)


class SeasonCase(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.fake = FakeRaylib()
    patchers: list[Any] = [mock.patch.object(module, "rl", self.fake) for module in (road_scene, seasons, sunrise_spinner, screen_saver)]
    patchers += [mock.patch.object(gui_app, "font"), mock.patch.object(seasons, "measure_text_cached", return_value=rl.Vector2(380, 50))]
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)


class TestCalendar(OpenpilotTestCase):
  def test_dates(self):
    for month, day, season in ((12, 30, None), (12, 31, NewYear), (1, 1, NewYear), (1, 2, NewYear), (1, 3, None), (2, 14, None), (3, 19, None), (3, 20, Spring),
                               (5, 31, Spring), (6, 1, Summer), (9, 21, Summer), (9, 22, Fall), (10, 24, Fall), (10, 25, Halloween), (10, 31, Halloween),
                               (11, 1, Halloween), (11, 2, Fall), (11, 30, Fall), (12, 1, None)):
      with self.subTest(month=month, day=day):
        assert season_on(datetime.date(2026, month, day)) is season

  def test_never_on_a_guess(self):
    with mock.patch.object(seasons, "system_time_valid", return_value=False), mock.patch.object(seasons, "season_on", return_value=Fall):
      assert seasons.season_now() is None
    with mock.patch.object(seasons, "system_time_valid", return_value=True), mock.patch.object(seasons, "season_on", return_value=Fall):
      assert seasons.season_now() is Fall


class TestSwitch(OpenpilotTestCase):
  def test_reads_the_real_switch(self):
    # without the params library, so make sure it looks in the same place
    params = Params()
    folder = os.path.dirname(params.get_param_path(seasons.PARAM))
    for state in (False, True):
      params.put_bool(seasons.PARAM, state, block=True)
      with mock.patch.dict(os.environ, {"PARAMS_ROOT": os.path.dirname(folder), "OPENPILOT_PREFIX": os.path.basename(folder)}):
        assert seasons.switched_on() == state

  def test_on_unless_turned_off(self):
    with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"PARAMS_ROOT": root, "OPENPILOT_PREFIX": "d"}):
      assert seasons.switched_on()

  def test_off_is_the_plain_sunrise(self):
    for on in (False, True):
      with mock.patch.object(sunrise_spinner, "switched_on", return_value=on), \
           mock.patch.object(sunrise_spinner, "season_now", return_value=Fall), \
           mock.patch.object(sunrise_spinner, "is_snow_season", return_value=True):
        spinner = SunriseSpinner()
        assert (spinner._season_type, spinner._snowy) == ((Fall, True) if on else (None, False))


class TestSeasonsOnTheLoadingScreen(SeasonCase):
  def run_for(self, spinner: SunriseSpinner, seconds: float):
    for _ in range(round(seconds * FPS)):
      self.fake.calls.clear()
      spinner._render(SCREEN)

  def test_horizon_light_is_still_the_real_progress(self):
    for season in ALL:
      with self.subTest(season=season.__name__):
        spinner = SunriseSpinner(season=season)
        spinner.set_text("40")
        self.run_for(spinner, 4)
        assert spinner._season is not None
        self.assertAlmostEqual(horizon_light(self.fake), 0.4, delta=0.01)

  def test_message_shows_on_every_one(self):
    for season in ALL:
      with self.subTest(season=season.__name__), \
           mock.patch.object(sunrise_spinner, "wrap_text", side_effect=lambda text, size, width: [text]), \
           mock.patch.object(sunrise_spinner, "measure_text_cached", return_value=rl.Vector2(100, 40)):
        spinner = SunriseSpinner(season=season)
        spinner.set_text("finishing update")
        self.run_for(spinner, 1)
        assert [args[1] for name, args in self.fake.calls if name == "draw_text_ex"][-1] == "finishing update"

  def test_plain_sunrise_if_a_season_breaks(self):
    for where in ("__init__", "draw"):
      with self.subTest(where=where), mock.patch.object(Fall, where, side_effect=RuntimeError), \
           mock.patch.object(sunrise_spinner.traceback, "print_exc") as report:
        spinner = SunriseSpinner(season=Fall)
        spinner.set_text("40")
        self.run_for(spinner, 4)
        assert spinner._season is None
        report.assert_called_once()
        self.assertAlmostEqual(horizon_light(self.fake), 0.4, delta=0.01)


class TestSeasonDrawing(SeasonCase):
  def test_every_shape_is_drawn_the_way_round_raylib_needs(self):
    for kind in ALL:
      scene = RoadScene(SCREEN.width, SCREEN.height)
      season = kind(scene)
      for t in (0.0, 0.37, 1.9, 6.3):
        self.fake.calls.clear()
        season.draw(t, t * 1.1, day=0.8)
        for name, args in self.fake.calls:
          if name == "draw_triangle_fan":
            points = args[0]
            assert sum(a.x * b.y - b.x * a.y for a, b in zip(points, points[1:] + points[:1], strict=True)) <= 1e-3, (kind.__name__, t)

  def test_fireworks_never_run_out(self):
    show = NewYear(RoadScene(SCREEN.width, SCREEN.height))
    for t in (1.0, 5.0, 60.0, 299.0):
      self.fake.calls.clear()
      show.draw(t, 0)
      assert sum(name == "draw_line_ex" for name, _ in self.fake.calls) > 200

  def test_starts_in_the_dark(self):
    for kind in ALL:
      assert kind(RoadScene(SCREEN.width, SCREEN.height)).look_at(0.0) == road_scene.NIGHT


class TestSeasonsOnTheScreensaver(SeasonCase):
  def open(self, season, on=True, clock=True) -> NightRoadScreenSaver:
    params = Params()
    params.put_bool(seasons.PARAM, on, block=True)
    with mock.patch.object(screen_saver, "season_now", return_value=season), mock.patch.object(screen_saver, "system_time_valid", return_value=clock):
      saver = NightRoadScreenSaver(params)
      saver.show_event()
      saver._update_state()
      saver._render(SCREEN)
    return saver

  def test_only_the_ones_that_are_right_at_night(self):
    for season, shown in ((NewYear, True), (Summer, True), (Halloween, True), (Spring, False), (Fall, False), (None, False)):
      saver = self.open(season)
      assert (saver._season is not None) == shown
      assert saver._phase is not None

  def test_same_as_before_when_off_or_without_a_clock(self):
    for on, clock in ((False, True), (True, False)):
      saver = self.open(NewYear, on, clock)
      assert saver._season is None and saver._phase is None


class TestMoon(OpenpilotTestCase):
  @staticmethod
  def width(phase: float) -> tuple[float, float]:
    """How far the lit part goes to the left and to the right of the middle, halfway up."""
    strip = RoadScene.lit_part(100, 50, 10, phase)
    right, left = strip[30], strip[31]
    return left.x - 100, right.x - 100

  def test_grows_on_the_right_and_shrinks_to_the_left(self):
    for phase, left, right in ((0.001, 10, 10), (0.25, 0, 10), (0.499, -10, 10), (0.501, -10, 10), (0.75, -10, 0), (0.999, -10, -10)):
      with self.subTest(phase=phase):
        at_left, at_right = self.width(phase)
        self.assertAlmostEqual(at_left, left, delta=0.1)
        self.assertAlmostEqual(at_right, right, delta=0.1)
