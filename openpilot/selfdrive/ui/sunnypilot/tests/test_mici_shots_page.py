"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.shots_page import ShotsPage, count_text, read_shot
from openpilot.sunnypilot.selfdrive.ui.drive_shot import png
from openpilot.system.ui.lib.application import MousePos


class TestShotsPage(OpenpilotTestCase):
  def open(self, count: int, longitude: float | None = -104.99) -> Any:
    page = object.__new__(ShotsPage)
    page._paths = [Path(f"202607{day:02d}T023015Z.png") for day in range(count, 0, -1)]
    page._at, page._showing, page._loading, page._pressed_at, page._longitude = 0, None, None, None, longitude
    page._click_delay = page._click_callback = None
    patcher = mock.patch.object(ShotsPage, "_load")
    self.load = patcher.start()
    self.addCleanup(patcher.stop)
    return page

  def touch(self, page: Any, dx: float = 0.0, dy: float = 0.0):
    page._handle_mouse_press(MousePos(200, 100))
    page._handle_mouse_release(MousePos(200 + dx, 100 + dy))

  def test_going_through_them(self):
    page = self.open(3)
    seen = []
    for dx in (0, -120, 0, 120, 120):
      self.touch(page, dx)
      seen.append(page._at)
    assert seen == [1, 2, 0, 2, 1]

  def test_swiping_down_closes_it_and_nothing_else(self):
    page = self.open(3)
    self.touch(page, dy=120)
    assert page._at == 0
    self.load.assert_not_called()

  def test_only_one(self):
    page = self.open(1)
    self.touch(page)
    assert page._at == 0

  def test_day_where_you_are(self):
    assert self.open(4)._day().startswith("Jul 3")  # still the evening before in Denver
    assert self.open(4, longitude=None)._day().startswith("Jul 4")

  def test_count(self):
    assert [count_text(n) for n in (0, 1, 2)] == ["none yet", "1 picture", "2 pictures"]

  def test_reading_one(self):
    with tempfile.TemporaryDirectory() as folder:
      path = Path(folder) / "a.png"
      path.write_bytes(png(np.full((4, 6, 3), 90, np.uint8)))
      pixels = read_shot(path)
      assert pixels.shape == (4, 6, 4) and (pixels == pixels[0, 0]).all()
      assert pixels[0, 0, 3] == 255 and 105 < pixels[0, 0, 0] < 120  # a little brighter, like the road on the driving screen
      path.write_bytes(b"not a picture")
      assert (read_shot(path)[..., :3] == 0).all()
      assert read_shot(Path(folder) / "gone.png").shape == (2, 2, 4)
