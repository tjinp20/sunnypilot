"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import ast
import datetime
import sys
from unittest import mock

import raylib_nb as rl

from openpilot.common import time_helpers
from openpilot.common.test import OpenpilotTestCase
from openpilot.system.ui import spinner as spinner_module
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets import road_scene, seasons, sunrise_spinner
from openpilot.system.ui.sunnypilot.widgets.sunrise_spinner import DAWN_LEVEL, SunriseSpinner, smooth

WIDTH, HEIGHT = 536, 240
SCREEN = rl.Rectangle(0, 0, WIDTH, HEIGHT)
FPS = 60


class FakeRaylib:
  """The real library with the drawing calls recorded instead of drawn, so no window is needed."""

  def __init__(self):
    self.calls: list[tuple[str, tuple]] = []

  def __getattr__(self, name):
    if name.startswith("draw_"):
      return lambda *args: self.calls.append((name, args))
    if name == "get_frame_time":
      return lambda: 1 / FPS
    return getattr(rl, name)


def run(spinner: SunriseSpinner, seconds: float) -> FakeRaylib:
  """Draws for this long, and returns what the last frame drew."""
  fake = FakeRaylib()
  with mock.patch.object(sunrise_spinner, "rl", fake), mock.patch.object(road_scene, "rl", fake):
    for _ in range(round(seconds * FPS)):
      fake.calls.clear()
      spinner._render(SCREEN)
  return fake


def horizon_light(fake: FakeRaylib) -> float:
  """Width of the light on the horizon, as a share of the screen."""
  return sum(args[2] for name, args in fake.calls if name == "draw_rectangle_gradient_h") / WIDTH


def imports(module) -> set[str]:
  with open(module.__file__) as f:
    tree = ast.parse(f.read())
  names = set()
  for node in tree.body:
    if isinstance(node, ast.Import):
      names |= {alias.name for alias in node.names}
    elif isinstance(node, ast.ImportFrom):
      names.add(node.module or "")
  return names


class TestSunriseSpinner(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    patch = mock.patch.object(sunrise_spinner, "season_now", return_value=None)  # whatever day it is. test_seasons has those
    patch.start()
    self.addCleanup(patch.stop)

  def test_horizon_light_is_the_real_progress(self):
    for progress in (0, 25, 50, 100):
      with self.subTest(progress=progress):
        spinner = SunriseSpinner()
        spinner.set_text(str(progress))
        self.assertAlmostEqual(horizon_light(run(spinner, 4)), progress / 100, delta=0.01)

  def test_time_alone_does_not_move_the_progress(self):
    assert horizon_light(run(SunriseSpinner(), 60)) < 0.01

  def test_dawn_breaks_on_a_normal_start(self):
    # the progress sits at 0 for most of a normal start, which takes about 8 seconds
    spinner = SunriseSpinner()
    assert spinner.daylight == 0
    run(spinner, 8)
    assert 0.5 < spinner.daylight < 0.8

  def test_the_sun_is_only_up_when_loading_is_done(self):
    spinner = SunriseSpinner()
    run(spinner, 120)
    waiting = spinner.daylight
    self.assertAlmostEqual(waiting, smooth(DAWN_LEVEL), delta=0.001)
    spinner.set_text("50")
    run(spinner, 4)
    halfway = spinner.daylight
    assert waiting < halfway < 0.99
    spinner.set_text("100")
    run(spinner, 4)
    assert spinner.daylight > 0.999

  def test_jumps_in_the_progress_are_eased(self):
    spinner = SunriseSpinner()
    spinner.set_text("100")
    assert 0 < horizon_light(run(spinner, 1 / FPS)) < 0.2

  def test_progress_out_of_range(self):
    spinner = SunriseSpinner()
    spinner.set_text("250")
    self.assertAlmostEqual(horizon_light(run(spinner, 4)), 1.0, delta=0.01)

  def test_message_comes_and_goes(self):
    spinner = SunriseSpinner()
    spinner.set_text("40")
    with mock.patch.object(sunrise_spinner, "wrap_text", side_effect=lambda text, size, width: [text]), \
         mock.patch.object(sunrise_spinner, "measure_text_cached", return_value=rl.Vector2(100, 40)), \
         mock.patch.object(gui_app, "font"):
      spinner.set_text("finishing update")
      fake = run(spinner, 4)
      assert [args[1] for name, args in fake.calls if name == "draw_text_ex"] == ["finishing update"]
      self.assertAlmostEqual(horizon_light(fake), 0.40, delta=0.01)  # the progress is kept
      spinner.set_text("41")
      assert not [name for name, _ in run(spinner, 1).calls if name == "draw_text_ex"]

  def test_long_message_gets_smaller(self):
    spinner = SunriseSpinner()
    lines_at = {40: 5, 32: 5, 26: 4}
    with mock.patch.object(sunrise_spinner, "wrap_text", side_effect=lambda text, size, width: ["x"] * lines_at[size]):
      spinner.set_text("x" * 200)
      size, lines = spinner._fit_message(WIDTH, HEIGHT)
    assert size == 32 and len(lines) == 5

  def test_every_shape_is_drawn_the_way_round_raylib_needs(self):
    spinner = SunriseSpinner()
    spinner.set_text("60")
    for name, args in run(spinner, 3.21).calls:
      if name == "draw_triangle_fan":
        points = args[0]
        assert sum(a.x * b.y - b.x * a.y for a, b in zip(points, points[1:] + points[:1], strict=True)) <= 0

  def test_imports_nothing_the_stock_spinner_does_not(self):
    # this is up while openpilot compiles, so anything that needs a compiled module is not there yet
    allowed = imports(spinner_module)
    own = {road_scene.__name__, seasons.__name__, time_helpers.__name__}  # and what these import counts too
    for module in (sunrise_spinner, road_scene, seasons, time_helpers):
      with self.subTest(module=module.__name__):
        extra = {name for name in imports(module) - allowed - own if name.split(".")[0] not in sys.stdlib_module_names}
        assert not extra, extra

  def test_snow_in_december_only(self):
    for month, day, clock_set, snow in ((12, 1, True, True), (12, 31, True, True), (12, 23, False, False), (11, 30, True, False), (1, 1, True, False)):
      with self.subTest(month=month, day=day, clock_set=clock_set):
        now = mock.Mock(wraps=datetime.datetime, now=lambda month=month, day=day: datetime.datetime(2026, month, day, 12))
        with mock.patch.object(sunrise_spinner, "system_time_valid", return_value=clock_set), \
             mock.patch.object(sunrise_spinner, "datetime", mock.Mock(datetime=now)):
          assert SunriseSpinner()._snowy == snow

  def test_snow_does_not_change_the_progress(self):
    for snowy in (False, True):
      spinner = SunriseSpinner(snowy=snowy)
      spinner.set_text("40")
      fake = run(spinner, 4)
      self.assertAlmostEqual(horizon_light(fake), 0.4, delta=0.01)
      flakes = [args for name, args in fake.calls if name == "draw_circle_v" and args[1] < sunrise_spinner.SUN_RADIUS]
      assert (len(flakes) >= road_scene.Snow.FLAKES) == snowy


class TestSpinnerFallback(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    patch = mock.patch.object(gui_app, "texture")  # the stock spinner loads pictures, which needs a window
    patch.start()
    self.addCleanup(patch.stop)

  def test_comma_four_gets_the_sunrise(self):
    with mock.patch.object(gui_app, "big_ui", return_value=False):
      assert isinstance(spinner_module.make_spinner(), SunriseSpinner)

  def test_big_devices_keep_the_stock_one(self):
    with mock.patch.object(gui_app, "big_ui", return_value=True):
      assert isinstance(spinner_module.make_spinner(), spinner_module.Spinner)

  def test_stock_one_if_the_sunrise_cannot_load(self):
    with mock.patch.object(gui_app, "big_ui", return_value=False), mock.patch.object(spinner_module.traceback, "print_exc") as report, \
         mock.patch.dict(sys.modules, {sunrise_spinner.__name__: None}):
      assert isinstance(spinner_module.make_spinner(), spinner_module.Spinner)
    report.assert_called_once()

  def _main(self, sunrise_error, stock_error=None):
    drawn = []

    def draw_stock(spinner, rect):
      if stock_error:
        raise stock_error
      drawn.append(spinner._progress)

    with mock.patch.object(gui_app, "big_ui", return_value=False), mock.patch.object(gui_app, "init_window"), \
         mock.patch.object(gui_app, "render", return_value=iter(range(4))), \
         mock.patch.object(spinner_module, "_read_stdin", side_effect=[["10", "37"], [], [], ["52"]]), \
         mock.patch.object(spinner_module.traceback, "print_exc"), \
         mock.patch.object(SunriseSpinner, "render", side_effect=sunrise_error), \
         mock.patch.object(spinner_module.Spinner, "render", autospec=True, side_effect=draw_stock):
      spinner_module.main()
    return drawn

  def test_stock_one_takes_over_if_the_sunrise_breaks(self):
    assert self._main(RuntimeError("broken")) == [37, 37, 52]  # with the progress so far

  def test_a_broken_stock_spinner_still_fails_as_before(self):
    with self.assertRaises(ValueError):
      self._main(RuntimeError("broken"), ValueError("also broken"))
