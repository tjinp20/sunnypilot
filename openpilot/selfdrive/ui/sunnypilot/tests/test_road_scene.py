"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import itertools
import time
from unittest import mock

import raylib_nb as rl

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.tests.test_sunrise_spinner import FPS, SCREEN, FakeRaylib
from openpilot.system.ui.sunnypilot.widgets import road_scene, screen_saver
from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY, NIGHT, look_at
from openpilot.system.ui.sunnypilot.widgets.screen_saver import NightRoadScreenSaver, ScreenSaverSP, make_screen_saver


class TestRoadScene(OpenpilotTestCase):
  def test_night_and_day(self):
    assert look_at(0) == look_at(3) == look_at(23) == look_at(24) == NIGHT
    assert look_at(12.5) == DAY

  def test_no_jumps_during_the_day(self):
    looks = [look_at(i / 60) for i in range(24 * 60 + 1)]
    for a, b in itertools.pairwise(looks):
      assert abs(a.height - b.height) < 0.08 and max(abs(x - y) for x, y in zip(a.low, b.low, strict=True)) < 5


class TestNightRoad(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    patch = mock.patch.object(screen_saver, "season_now", return_value=None)  # whatever day it is. test_seasons has those
    patch.start()
    self.addCleanup(patch.stop)

  def run_for(self, saver: NightRoadScreenSaver, seconds: float) -> list[FakeRaylib]:
    frames = []
    for _ in range(round(seconds * FPS)):
      frames.append(FakeRaylib())
      with mock.patch.object(road_scene, "rl", frames[-1]), mock.patch.object(screen_saver, "rl", frames[-1]):
        saver._update_state()
        saver._render(SCREEN)
    return frames

  def test_only_the_comma_four_gets_it(self):
    for big, kind in ((False, NightRoadScreenSaver), (True, ScreenSaverSP)):
      with mock.patch.object(screen_saver.gui_app, "big_ui", return_value=big):
        assert type(make_screen_saver(Params())) is kind

  def test_shooting_star_now_and_then(self):
    saver = NightRoadScreenSaver(Params())
    saver.show_event()
    lit = [any(name == "draw_line_ex" for name, _ in frame.calls) for frame in self.run_for(saver, 30)]
    starts = [i / FPS for i in range(1, len(lit)) if lit[i] and not lit[i - 1]]
    assert len(starts) == 3 and 0.03 < sum(lit) / len(lit) < 0.12

  def test_everything_lands_on_the_screen(self):
    saver = NightRoadScreenSaver(Params())
    for frame in self.run_for(saver, 15):
      for name, args in frame.calls:
        if name == "draw_line_ex":
          assert -80 < args[0].x < SCREEN.width and -1 < args[0].y < SCREEN.height

  def test_ends_by_itself_like_the_stock_one(self):
    params = Params()
    params.put("ScreenSaverTimeout", 60, block=True)
    saver = NightRoadScreenSaver(params)
    saver.initialize()
    assert saver.is_active and not saver.was_dismissed
    self.run_for(saver, 0.1)
    assert saver.is_active
    later = time.monotonic() + 61
    with mock.patch.object(screen_saver.time, "monotonic", return_value=later):
      self.run_for(saver, 0.1)
    assert saver.was_dismissed and not saver.is_active

  def test_a_tap_ends_it(self):
    saver = NightRoadScreenSaver(Params())
    saver.initialize()
    with mock.patch.object(screen_saver.gui_app, "pop_widget") as pop:
      saver._handle_mouse_release(rl.Vector2(10, 10))
    pop.assert_called_once()
    assert not saver.is_active
