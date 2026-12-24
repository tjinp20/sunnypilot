"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from unittest import mock

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import drive_goodbye
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.drive_goodbye import DriveGoodbye, alerts_text, show_if_drive_ended, stats, worth_showing
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive

# a sample drive: 2.5 miles in 9 minutes, up to 37 mph
FIRST = Drive(duration=540, distance=4023, top_speed=16.54, moving=400, steered=348, alerts=2)


class TestDriveGoodbye(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.main, self.stack = mock.Mock(), []
    self.stack.append(self.main)
    self.clock = 100.0
    patchers = (
      mock.patch.object(drive_goodbye.gui_app, "get_active_widget", lambda: self.stack[-1]),
      mock.patch.object(drive_goodbye.gui_app, "push_widget", self.stack.append),
      mock.patch.object(drive_goodbye.gui_app, "pop_widget", lambda: self.stack.pop()),
      mock.patch.object(drive_goodbye.rl, "get_time", lambda: self.clock),
      mock.patch.object(ui_state, "drive_recap", True),
      mock.patch.object(ui_state, "is_body", False),
      mock.patch.object(ui_state, "ignition", False),
      mock.patch.object(ui_state, "CP", SimpleNamespace(carFingerprint="HONDA_CRV_6G", brand="honda", notCar=False)),
      mock.patch.object(ui_state, "params", mock.Mock(get=lambda key: None)),
    )
    for patcher in patchers:
      patcher.start()
      self.addCleanup(patcher.stop)

  def end_drive(self, drive: Drive | None = FIRST):
    with mock.patch.object(ui_state, "drive_tracker", mock.Mock(take_finished=lambda: drive)):
      show_if_drive_ended(self.main)

  def test_numbers(self):
    assert stats(FIRST, is_metric=False) == [("2.5", "miles"), ("9", "minutes"), ("37", "top mph")]
    assert stats(FIRST, is_metric=True) == [("4.0", "km"), ("9", "minutes"), ("60", "top km/h")]
    assert [value for value, _ in stats(FIRST, False, count=0.0)] == ["0.0", "0", "0"]

  def test_numbers_of_a_long_drive(self):
    long = Drive(duration=3 * 3600 + 5 * 60, distance=322_000, top_speed=33.5)
    assert stats(long, is_metric=False) == [("200", "miles"), ("3:05", "hours"), ("75", "top mph")]

  def test_numbers_of_a_short_drive(self):
    assert stats(Drive(duration=62, distance=500, top_speed=8), False)[1] == ("1", "minute")
    assert stats(Drive(duration=10, distance=500, top_speed=8), False)[1] == ("1", "minute")

  def test_alerts(self):
    assert [alerts_text(n) for n in (0, 1, 2)] == ["no alerts", "1 alert", "2 alerts"]

  def test_comes_up_after_a_drive(self):
    self.end_drive()
    assert isinstance(self.stack[-1], DriveGoodbye)
    assert self.stack[-1]._car == "Honda CR-V"

  def test_not_without_a_real_drive(self):
    assert not worth_showing(Drive(duration=60, distance=50))
    for drive in (None, Drive(duration=60, distance=50)):
      self.end_drive(drive)
      assert self.stack == [self.main]

  def test_not_when_turned_off(self):
    with mock.patch.object(ui_state, "drive_recap", False):
      self.end_drive()
    assert self.stack == [self.main]

  def test_not_over_anything_else_that_is_open(self):
    settings = object()
    self.stack.append(settings)
    self.end_drive()
    assert self.stack == [self.main, settings]

  def test_unknown_car_has_no_name(self):
    with mock.patch.object(ui_state, "CP", None):
      self.end_drive()
    assert self.stack[-1]._car == ""

  def test_starting_the_car_takes_it_away(self):
    self.end_drive()
    self.stack[-1]._update_state()
    assert len(self.stack) == 2
    with mock.patch.object(ui_state, "ignition", True):
      self.stack[-1]._update_state()
    assert self.stack == [self.main]

  def test_tap_skips_to_the_recap_and_another_one_closes(self):
    self.end_drive()
    screen = self.stack[-1]
    self.clock += 1
    screen._handle_mouse_release(None)
    assert self.stack[-1] is screen
    self.assertAlmostEqual(screen._elapsed, drive_goodbye.SUNSET_SECONDS)
    self.clock += 1
    screen._handle_mouse_release(None)
    assert self.stack == [self.main]

  def test_home_slides_into_place_underneath_first(self):
    self.end_drive()
    screen = self.stack[-1]
    assert not screen.covers_screen
    self.clock += drive_goodbye.COVER_SECONDS + 0.1
    assert screen.covers_screen
