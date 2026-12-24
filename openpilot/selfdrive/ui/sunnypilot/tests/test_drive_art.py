"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import drive_art
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.drive_art import AREA, POINTS, DriveArt, on_screen, paint_line

PLACES = [(39.74 + 0.004 * math.sin(i / 9), -104.99 + 0.001 * i) for i in range(80)]
W, H = 536, 240


class TestDriveArt(OpenpilotTestCase):
  def test_fills_the_screen_and_stays_on_it(self):
    left, top, width, height = AREA
    for places in (PLACES, [(b, a) for a, b in PLACES], [(39.74 + 0.01 * math.sin(i / 10), -104.99 + 0.01 * math.cos(i / 10)) for i in range(60)]):
      line = on_screen(places)
      assert line is not None and len(line) == POINTS
      assert (line >= (left - 0.01, top - 0.01)).all() and (line <= (left + width + 0.01, top + height + 0.01)).all()
      assert np.ptp(line[:, 0]) > width - 1 or np.ptp(line[:, 1]) > height - 1

  def test_nothing_to_paint(self):
    assert not DriveArt([]).ready_to_show and not DriveArt(PLACES[:5]).ready_to_show and DriveArt(PLACES).ready_to_show

  def test_picture(self):
    line = on_screen(PLACES)
    assert line is not None
    for scale in (1, 2):
      picture, first = paint_line(line, W, H, scale)
      assert picture.shape == (H * scale, W * scale, 4) and first.shape == (H * scale, W * scale)
      for i in (0, POINTS // 2, POINTS - 1):
        x, y = (line[i] * scale).astype(int)
        np.testing.assert_allclose(picture[y, x, :3], drive_art.color_at(i / (POINTS - 1)), atol=14)
        assert picture[y, x, 3] > 235 and abs(first[y, x] - i) < 8
      assert picture[0, 0, 3] < 12  # dark where there is no line

  def test_draws_itself_from_the_start(self):
    art = DriveArt(PLACES)
    empty, = art._paint(1)
    assert not empty.any()
    seen: list[np.ndarray] = []
    with mock.patch.object(rl, "update_texture", lambda texture, pixels: seen.append(pixels[..., 3].copy())):
      for shown in (0, 0, 100, 250, POINTS - 1):
        art._reveal(mock.Mock(), shown)
    lit = [int((alpha > 100).sum()) for alpha in seen]
    assert len(seen) == 4 and lit == sorted(lit) and lit[0] < 0.1 * lit[-1]
    assert art._whole is not None and (seen[-1] == art._whole[0][..., 3]).all()

  def test_gone_for_good(self):
    art = DriveArt(PLACES)
    art._paint(1)
    art.clear()
    assert art._line is None and art._whole is None and not art.ready_to_show
    assert PLACES[0] not in vars(art).values()
