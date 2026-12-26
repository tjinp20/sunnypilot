"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from itertools import pairwise

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car import WORLD_CHOICES, WORLD_TEXT
from openpilot.sunnypilot.selfdrive.ui import road_worlds, sky
from openpilot.sunnypilot.selfdrive.ui.road_worlds import DEFAULT_WORLD, HIGH, LIGHTS_HIGH, ROUND, SHUFFLE, SPRITE_HEIGHTS, WORLDS, Light
from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY


def luminance(rgb) -> float:
  return float(np.dot(rgb, (0.299, 0.587, 0.114)))


class TestRoadWorlds(OpenpilotTestCase):
  def test_the_page_offers_all_of_them(self):
    assert list(WORLD_TEXT) == list(WORLDS) == ["mountains", "coast", "desert", "fall", "city", "winter", "moon"]
    assert DEFAULT_WORLD in WORLDS
    assert list(WORLD_CHOICES) == [SHUFFLE, *WORLDS]
    for title, hint in WORLD_CHOICES.values():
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
        assert road_worlds.look_of(world, Light()) == world.look
        day, night = world.look, road_worlds.look_of(world, Light(1.0))
        for part in ("top", "low", "ground", "road"):
          assert luminance(getattr(night, part)) < 62, part  # nothing that lights up the car
          assert luminance(getattr(night, part)) <= luminance(getattr(day, part)) + 12, part
        assert night.stars >= 0.7
        for lit, dark in zip(road_worlds.light_on(world, Light()), road_worlds.light_on(world, Light(1.0)), strict=True):
          assert luminance(dark) < luminance(lit)
        between = luminance(road_worlds.look_of(world, Light(0.5)).ground)
        assert min(luminance(day.ground), luminance(night.ground)) - 1 <= between <= max(luminance(day.ground), luminance(night.ground)) + 1
    assert luminance(DAY.ground) > 62  # the limit above means something

  def test_only_a_low_sun_changes_the_sky(self):
    for name, world in WORLDS.items():
      for climbing in (False, True):
        with self.subTest(world=name, climbing=climbing):
          for sun, darkness in ((60.0, 0.0), (10.0, 0.0), (-9.0, 1.0), (-40.0, 1.0)):
            plain, now = road_worlds.look_of(world, Light(darkness)), road_worlds.look_of(world, Light(darkness, sun, climbing))
            assert now == plain and road_worlds.light_on(world, Light(darkness, sun, climbing)) == road_worlds.light_on(world, Light(darkness))
          red = road_worlds.look_of(world, Light(0.0, 0.0, climbing)).low
          assert (red == world.look.low) if name == "moon" else (red[0] > red[1] + 40 and red[0] > red[2] + 40)  # no air, no red

  def test_the_sun_sets_when_it_really_does(self):
    look = [road_worlds.look_of(WORLDS["mountains"], Light(sky.darkness_at(sun), sun)) for sun in np.linspace(12, -12, 97)]
    heights = [one.height for one in look]
    assert all(a >= b for a, b in pairwise(heights)) and heights[0] > 3 and heights[-1] <= -0.45
    for a, b in pairwise(look):  # a quarter of a degree is more than a minute, and nothing jumps in it
      for part in ("top", "low", "ground", "road"):
        assert max(abs(x - y) for x, y in zip(getattr(a, part), getattr(b, part), strict=True)) < 16, part
    assert luminance(look[-1].low) < 62

  def test_rain_is_gray(self):
    for name, world in WORLDS.items():
      with self.subTest(world=name):
        dry, wet = road_worlds.look_of(world, Light()), road_worlds.look_of(world, Light(rain=1.0))
        if name == "moon":
          assert wet == dry
          continue
        for part in ("top", "low"):
          assert np.ptp(getattr(wet, part)) <= max(30, 0.3 * np.ptp(getattr(dry, part)))
        assert luminance(wet.road) < luminance(dry.road) and wet.shine < 0.02 and wet.stars <= dry.stars

  def test_shuffle_gives_every_world_its_turn(self):
    seen: str | None = None
    drives = []
    for _ in range(70):
      name, seen = road_worlds.next_world(seen)
      drives.append(name)
    assert all(a != b for a, b in pairwise(drives)) and set(drives[:7]) == set(WORLDS)
    for name in WORLDS:
      gaps = np.diff([i for i, one in enumerate(drives) if one == name])
      assert len(gaps) >= 6 and gaps.max() <= 13
    for broken in ("", None, "atlantis,,city", "city,city"):
      name, after = road_worlds.next_world(broken)
      assert name in WORLDS and after.split(",")[-1] == name and "atlantis" not in after
