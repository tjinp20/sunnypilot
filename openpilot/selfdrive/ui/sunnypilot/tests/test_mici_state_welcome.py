"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from unittest import mock

import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import state_welcome
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.state_welcome import StateWelcome
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.states import StateWatch

ROAD = rl.Rectangle(0, 0, 536, 240)


class TestStateWelcome(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.now, self.drawn = 100.0, []
    self.watch = StateWatch(dict)
    self.watch._waiting, self.watch._waiting_since = "WY", self.now
    for patcher in (
      mock.patch.object(ui_state, "state_watch", self.watch),
      mock.patch.object(ui_state, "state_lines", True),
      mock.patch.object(state_welcome, "time", SimpleNamespace(monotonic=lambda: self.now)),
      mock.patch.object(state_welcome.gui_app, "font", lambda weight: None),
      mock.patch.object(state_welcome, "measure_text_cached", lambda font, words, size: rl.Vector2(len(words) * size / 2, size)),
      mock.patch.object(state_welcome.PaintedPictures, "textures", lambda pictures: []),
      mock.patch.object(state_welcome.rl, "draw_rectangle_rounded", lambda *args: None),
      mock.patch.object(state_welcome.rl, "draw_rectangle_rounded_lines_ex", lambda *args: None),
      mock.patch.object(state_welcome.rl, "draw_text_ex", lambda font, words, *args: self.drawn.append(words)),
    ):
      patcher.start()
      self.addCleanup(patcher.stop)
    self.card = StateWelcome()

  def frame(self, has_room: bool, step: float = 0.5) -> list[str]:
    self.now += step
    self.drawn.clear()
    self.watch.update(self.now)
    self.card.draw(ROAD, has_room)
    return list(self.drawn)

  def test_comes_and_goes(self):
    seen = [bool(self.frame(True)) for _ in range(14)]
    assert not seen[0] and all(seen[1:9]) and not any(seen[10:])

  def test_never_over_an_alert(self):
    assert self.frame(False) == []  # it waits
    self.frame(True)
    assert self.frame(True) == ["Welcome to", "Wyoming"]
    assert self.frame(False) == []  # an alert takes it away at once

  def test_switched_off(self):
    with mock.patch.object(ui_state, "state_lines", False):
      assert [self.frame(True) for _ in range(4)] == [[]] * 4
