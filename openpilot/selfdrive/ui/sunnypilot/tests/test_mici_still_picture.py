"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

from types import SimpleNamespace
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import still_picture
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.still_picture import StillPicture, in_place
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY, NIGHT, RoadScene

WIDTH, HEIGHT = 536, 240
STARS = [(rl.Vector2(10.5, 20.5), 1.0, 0.0), (rl.Vector2(30.5, 40.5), 1.0, 2.0)]
SHADED = 2  # a shade that takes half the light lies over the second star


class TestStillPicture(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.screen = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
    self.painted: list[tuple[int, float]] = []
    self.still = StillPicture()
    self.app = SimpleNamespace(width=WIDTH, height=HEIGHT, frame=0)
    for patch in (mock.patch.object(still_picture, "gui_app", self.app),
                  mock.patch.object(still_picture.rl, "cpu", SimpleNamespace(target_raylib=lambda: None, screen=lambda: self.screen))):
      patch.start()
      self.addCleanup(patch.stop)

  def show(self, sky: int, strengths=(0.0, 0.0), frames: int = 1) -> list[int]:
    """Draws one frame, with a sky of this brightness. Gives the sky and the two stars as they are on the screen."""
    def paint(steady: float) -> None:
      self.painted.append((sky, steady))
      self.screen[:] = sky
      for i, (position, *_) in enumerate(STARS):
        self.screen[HEIGHT - 1 - int(position.y), int(position.x), :3] = sky + (255 - sky) * steady / (1, SHADED)[i]

    self.app.frame += frames
    self.screen[:] = 77  # what the last frame left
    self.still.draw(sky, paint, STARS, list(strengths))
    return [int(self.screen[row, column, 0]) for row, column in ((0, 0), (HEIGHT - 21, 10), (HEIGHT - 41, 30))]

  def test_painted_once(self):
    for _ in range(50):
      assert self.show(100) == [100, 100, 100]
    assert self.painted == [(100, 0.0)]

  def test_stars_twinkle_on_the_same_picture(self):
    assert self.show(55, (1.0, 1.0)) == [55, 255, 155]
    assert self.show(55, (0.2, 0.6)) == [55, 95, 115]
    assert self.show(55, (0.0, 0.0)) == [55, 55, 55]
    assert self.painted == [(55, 0.0), (55, 1.0)]

  def test_no_frame_paints_two_when_the_sky_moves_on(self):
    self.show(55, (1.0, 1.0))
    self.painted.clear()
    assert self.show(65, (1.0, 1.0))[0] == 55 and len(self.painted) == 1  # the old one, for one more frame
    assert self.show(65, (1.0, 1.0)) == [65, 255, 160] and len(self.painted) == 2
    assert self.show(65, (1.0, 1.0)) == [65, 255, 160] and len(self.painted) == 2

  def test_a_day_sky_is_there_at_once(self):
    self.show(100)
    assert self.show(110) == [110, 110, 110]

  def test_an_old_picture_never_comes_back(self):
    self.show(55, (1.0, 1.0))
    assert self.show(200, (1.0, 1.0), frames=1000)[0] == 200  # home was away meanwhile

  def test_stars_go_out(self):
    self.show(55, (1.0, 1.0))
    self.show(90)
    assert self.show(90) == [90, 90, 90]

  def test_only_in_place(self):
    width, height = gui_app.width, gui_app.height
    with mock.patch.object(still_picture, "gui_app", gui_app):
      assert in_place(rl.Rectangle(0, 0, width, height))
      for rect in ((-1, 0, width, height), (0, 0.5, width, height), (0, 0, width - 1, height)):
        assert not in_place(rl.Rectangle(*rect))
      with mock.patch.object(still_picture, "DO_ZOOM", True):
        assert not in_place(rl.Rectangle(0, 0, width, height))

  def test_the_stars_of_the_scene(self):
    scene = RoadScene(WIDTH, HEIGHT)
    assert not any(scene.star_strengths(DAY, 3.0))
    now, later = scene.star_strengths(NIGHT, 3.0), scene.star_strengths(NIGHT, 3.5)
    assert len(now) == len(scene.stars) and all(0 < s <= 1 for s in now) and now != later
