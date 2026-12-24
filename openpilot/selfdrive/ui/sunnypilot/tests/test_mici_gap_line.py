"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.cereal import messaging
from openpilot.common.constants import CV
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import gap_line
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.gap_line import AMBER, RED, GapLine, close_tint, tint
from openpilot.selfdrive.ui.ui_state import ui_state

ROAD, AREA = rl.Rectangle(0, 0, 536, 240), rl.Rectangle(0, 0, 536, 180)
SPEED = 60 * CV.MPH_TO_MS
WHITE = (255, 255, 255)


class TestGapLine(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.now, self.lines, self.words, self.clips = 100.0, [], [], []
    self.bar: Any = np.array([(250, 120), (248, 124), (292, 124), (290, 120)], dtype=np.float32)
    self.messages: dict[str, Any] = {name: getattr(messaging.new_message(name), name) for name in ("carState", "radarState")}
    self.messages["carState"].vEgo = SPEED
    fake_sm: Any = mock.MagicMock()
    fake_sm.__getitem__.side_effect = lambda name: self.messages[name]
    fake_sm.valid = {"radarState": True}
    self.sm = fake_sm
    for patcher in (
      mock.patch.object(ui_state, "sm", fake_sm),
      mock.patch.object(ui_state, "gap_meter", True),
      mock.patch.object(ui_state, "has_longitudinal_control", False),
      mock.patch.object(ui_state, "received_since_started", lambda service: True),
      mock.patch.object(gap_line.rl, "get_time", lambda: self.now),
      mock.patch.object(gap_line.gui_app, "font", lambda weight: None),
      mock.patch.object(gap_line, "measure_text_cached", lambda font, words, size: rl.Vector2(len(words) * size / 2, size)),
      mock.patch.object(gap_line, "draw_shadowed", lambda *args: self.clips.append(args[-1])),
      mock.patch.object(gap_line, "draw_polygon", lambda area, bar, shade: self.lines.append(shade)),
      mock.patch.object(gap_line.rl, "draw_text_ex", lambda font, words, place, *args: self.words.append((words, place.x, place.y, args[-1]))),
    ):
      patcher.start()
      self.addCleanup(patcher.stop)
    self.model = SimpleNamespace(lead_bar=lambda ahead, side: self.bar)
    self.line = GapLine()

  def frames(self, gap: float | None, has_room: bool = True, seconds: float = 2.0) -> None:
    """Drives for a while, and keeps what the last frame drew."""
    lead = self.messages["radarState"].leadOne
    lead.present = gap is not None
    lead.dRel = (gap or 0.0) * SPEED
    for _ in range(round(seconds * 30)):
      self.now += 1 / 30
      self.lines.clear()
      self.words.clear()
      self.line.draw(self.model, ROAD, AREA, has_room)

  def test_colors(self):
    assert tint(2.4) == tint(1.9) == WHITE and tint(1.5) == AMBER and tint(0.8) == RED
    assert close_tint(2.4) == AMBER

  def test_only_a_white_line_while_there_is_room(self):
    self.frames(2.4)
    assert len(self.lines) == 1 and not self.words
    assert (self.lines[0].r, self.lines[0].g, self.lines[0].b) == WHITE

  def test_the_seconds_when_close(self):
    self.frames(1.5)
    assert len(self.lines) == 1 and [words for words, *_ in self.words] == ["1.5 s"]
    shade = self.words[0][-1]
    assert (shade.r, shade.g, shade.b) == AMBER

  def test_the_rest_of_the_screen_is_not_cut_off(self):
    self.frames(1.5)
    assert self.clips and all(clip is ROAD for clip in self.clips)  # with anything else the strip loses its background for a frame

  def test_every_alert_takes_it_away_at_once(self):
    self.frames(1.5)
    self.frames(1.5, has_room=False, seconds=1 / 30)
    assert not self.lines and not self.words

  def test_nothing_without_a_car_or_with_the_switch_off(self):
    self.frames(None)
    assert not self.lines and not self.words
    with mock.patch.object(ui_state, "gap_meter", False):
      self.frames(1.5)
      assert not self.lines and not self.words

  def test_nothing_from_a_radar_that_is_not_valid(self):
    self.sm.valid["radarState"] = False
    self.frames(1.5)
    assert not self.lines and not self.words

  def test_only_the_color_where_there_is_a_stock_line(self):
    with mock.patch.object(ui_state, "has_longitudinal_control", True):
      self.frames(2.4)
      assert self.lines[0].a == 0
      self.frames(1.5)
      assert self.lines[0].a > 200 and len(self.words) == 1

  def test_the_number_stays_on_the_screen(self):
    self.bar = np.array([(480, 260), (470, 270), (560, 270), (550, 260)], dtype=np.float32)
    self.frames(1.0)
    words, x, y, _ = self.words[0]
    assert x + len(words) * gap_line.FONT / 2 <= AREA.width and y + gap_line.FONT <= AREA.height

  def test_no_road_to_draw_on(self):
    self.bar = None
    self.frames(1.5)
    assert not self.lines and not self.words
    self.bar = np.full((4, 2), np.nan, dtype=np.float32)
    self.frames(1.5)
    assert not self.lines and not self.words

  def test_it_starts_over_after_a_break(self):
    self.frames(1.5)
    self.now += 60  # the screen showed something else
    self.frames(3.0, seconds=1 / 30)
    assert not self.words
