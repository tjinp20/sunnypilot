"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car import WORLD_TEXT
from openpilot.sunnypilot.selfdrive.ui import road_worlds
from openpilot.sunnypilot.selfdrive.ui.road_worlds import DEFAULT_WORLD, HIGH, LIGHTS_HIGH, ROUND, SPRITE_HEIGHTS, WORLDS
from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY


def luminance(rgb) -> float:
  return float(np.dot(rgb, (0.299, 0.587, 0.114)))


class TestRoadWorlds(OpenpilotTestCase):
  def test_the_page_offers_all_of_them(self):
    assert list(WORLD_TEXT) == list(WORLDS) == ["mountains", "coast", "desert", "fall", "city", "winter", "moon"]
    assert DEFAULT_WORLD in WORLDS
    for title, hint in WORLD_TEXT.values():
      assert len(title) <= 11 and len(hint) <= 17  # what fits on a card

  def test_backdrops(self):
    for name, world in WORLDS.items():
      with self.subTest(world=name):
        picture = road_worlds.paint_backdrop(world, 1)
        assert picture.shape == (HIGH, ROUND, 4) and picture.dtype == np.uint8 and picture.flags["C_CONTIGUOUS"]
        np.testing.assert_array_equal(picture, road_worlds.paint_backdrop(world, 1))  # the same every time
        there = picture[..., 3] / 255.0
        assert 0.03 < there.mean() < 0.9
        # it goes all the way around: the seam is no rougher than the rest
        steps = np.abs(np.diff(np.concatenate([there, there[:, :1]], axis=1), axis=1)).sum(axis=0)
        assert steps[-1] <= np.percentile(steps, 99.9) + 1

  def test_things_beside_the_road(self):
    for name, world in WORLDS.items():
      for row in world.rows:
        assert row.every >= 14  # the closer they stand, the longer it takes to draw them
        for thing in {id(thing): thing for thing in (*row.left, *row.right)}.values():
          with self.subTest(world=name, thing=thing.paint):
            pictures = thing.pictures(1)
            assert [picture.shape[0] for picture in pictures] == list(SPRITE_HEIGHTS)
            for picture in pictures:
              assert abs(picture.shape[1] / picture.shape[0] - thing.wide / thing.tall) < 0.2
              assert picture[-1, :, 3].max() > 40  # it stands on the ground
            assert pictures[-1][..., 3].max() > 250
            assert thing.away[0] - thing.size[1] * 0.35 > 0  # beside the road, not on it

  def test_extras(self):
    for scale in (1, 2):
      green, violet = road_worlds.northern_lights(scale)
      assert green.shape == violet.shape == (LIGHTS_HIGH * scale, ROUND * scale, 4)
      assert green[..., 3].max() > 100 and green[-1, :, 3].max() < 40 and green[0, :, 3].max() < 40  # no hard edges
      earth = road_worlds.paint_earth(scale)
      assert earth.shape == (30 * scale, 30 * scale, 4) and earth[0, 0, 3] == 0 and earth[15 * scale, 15 * scale, 3] == 255

  def test_dark_after_sunset(self):
    for name, world in WORLDS.items():
      with self.subTest(world=name):
        assert road_worlds.look_of(world, 0.0) == world.look
        day, night = world.look, road_worlds.look_of(world, 1.0)
        for part in ("top", "low", "ground", "road"):
          assert luminance(getattr(night, part)) < 62, part  # nothing that lights up the car
          assert luminance(getattr(night, part)) <= luminance(getattr(day, part)) + 12, part
        assert night.stars >= 0.7
        for lit, dark in zip(road_worlds.light_on(world, 0.0), road_worlds.light_on(world, 1.0), strict=True):
          assert luminance(dark) < luminance(lit)
        between = luminance(road_worlds.look_of(world, 0.5).ground)
        assert min(luminance(day.ground), luminance(night.ground)) - 1 <= between <= max(luminance(day.ground), luminance(night.ground)) + 1
    assert luminance(DAY.ground) > 62  # the limit above means something
