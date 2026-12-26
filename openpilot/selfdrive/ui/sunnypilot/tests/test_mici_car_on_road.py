"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import itertools
from typing import Any
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import car_on_road
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.car_on_road import ARRIVE_SECONDS, CarOnRoad
from openpilot.selfdrive.ui.sunnypilot.tests.test_sunrise_spinner import FakeRaylib
from openpilot.sunnypilot.selfdrive.ui.car_looks import CAR_LOOKS
from openpilot.sunnypilot.selfdrive.ui.car_pictures import BELOW, CAR_PICTURES, TALL, WIDE, paint
from openpilot.system.ui.sunnypilot.widgets import road_scene
from openpilot.system.ui.sunnypilot.widgets.road_scene import DAY, NIGHT, RoadScene


class TestCarPictures(OpenpilotTestCase):
  def test_the_same_cars_that_have_a_look(self):
    assert set(CAR_PICTURES) == set(CAR_LOOKS)

  def test_pictures(self):
    for name, picture in CAR_PICTURES.items():
      with self.subTest(car=name):
        small, large = paint(picture, 40)
        for painted, scale in ((small, 40), (large, 120)):
          assert painted.body.shape == painted.lights.shape == (round(TALL * scale), round(WIDE * scale), 4)
          assert painted.body.flags["C_CONTIGUOUS"] and painted.body.dtype == np.uint8
          for layer in (painted.body, painted.lights):
            difference = np.abs(layer.astype(int) - layer[:, ::-1].astype(int))
            assert (difference[..., 3] > 40).mean() < 0.005  # the same on both sides
        assert (large.body[..., 3] > 250).mean() > 0.3

  def test_both_are_white(self):
    for name, picture in CAR_PICTURES.items():
      with self.subTest(car=name):
        body = paint(picture, 40)[1].body
        solid = body[body[..., 3] > 250][:, :3].astype(int)
        white = (solid.min(axis=1) > 180) & (np.ptp(solid, axis=1) < 16)
        assert white.mean() > 0.35

  def test_no_dark_edge_around_the_white(self):
    body = paint(CAR_PICTURES["HONDA_CRV_6G"], 40)[0].body
    roof = body[:body.shape[0] // 5, 2 * body.shape[1] // 5:3 * body.shape[1] // 5]
    edge = roof[(roof[..., 3] > 20) & (roof[..., 3] < 235)]
    assert len(edge) and edge[:, :3].min() > 215  # the antenna is white too, in the shade

  def test_lights_are_red(self):
    for picture in CAR_PICTURES.values():
      lights = paint(picture, 40)[1].lights
      r, g, b = lights[lights[..., 3] > 250][:, :3].astype(int).T
      assert len(r) and (r > 4 * np.maximum(g, b)).all()

  def test_the_corolla_is_a_nightshade(self):
    """What is black on it: the lip on the trunk, the antenna and the bumper. And both exhausts are on the right."""
    body = paint(CAR_PICTURES["TOYOTA_COROLLA_TSS2"], 40)[1].body

    def at(x: float, y: float) -> np.ndarray:
      return body[round((TALL - BELOW - y) * 120), round((WIDE / 2 + x) * 120)].astype(int)
    for x, y in ((0.0, 0.985), (0.0, 1.46), (0.0, 0.23), (0.3, 0.23)):
      assert at(x, y)[:3].max() < 75 and at(x, y)[3] > 200, (x, y)
    assert at(0.35, 1.02)[:3].min() > 215 and at(0.3, 0.47)[:3].min() > 200
    ring = [at(side * 0.553, 0.186 + 0.033)[:3].min() for side in (-1, 1)]
    assert ring[0] < 90 < ring[1]

  def test_every_light_is_on_the_car(self):
    for name, picture in CAR_PICTURES.items():
      body = paint(picture, 40)[1].body
      for x, y in (picture.lamp, picture.signal, picture.third):
        assert body[round((TALL - BELOW - y) * 120), round((WIDE / 2 + x) * 120), 3] > 200, name


class Texture:
  def __init__(self, image):
    self.width, self.height = image.width, image.height


class TestCarOnRoad(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.fake: Any = FakeRaylib()
    self.loaded: list[Texture] = []
    self.unloaded: list[Texture] = []
    self.fake.load_texture_from_image = lambda image: self.loaded.append(Texture(image)) or self.loaded[-1]
    self.fake.unload_texture = self.unloaded.append
    self.fake.update_texture = self.fake.set_texture_filter = lambda *args: None
    self.fake.cpu = mock.Mock(screen=lambda: np.zeros((240, 536, 4), np.uint8))

    class Now:
      """Paints right away instead of on the side."""
      def __init__(self, target, args, daemon):
        self.start = lambda: target(*args)
    for patcher in (mock.patch.object(car_on_road, "rl", self.fake), mock.patch.object(road_scene, "rl", self.fake),
                    mock.patch.object(car_on_road.threading, "Thread", Now), mock.patch.object(car_on_road.gui_app, "_width", 536, create=True)):
      patcher.start()
      self.addCleanup(patcher.stop)
    self.scene = RoadScene(536, 240, car_on_road.ROAD_CENTER, car_on_road.ROAD_HALF_WIDTH)
    self.car = CarOnRoad()

  def draw(self, now: float, look=DAY) -> list[rl.Rectangle]:
    """Where the car is drawn, body and lights."""
    self.fake.calls.clear()
    self.car.draw(self.scene, look, now)
    return [args[2] for name, args in self.fake.calls if name == "draw_texture_pro"]

  def test_a_car_without_a_picture_stays_off_the_road(self):
    for name in ("", "HYUNDAI_SONATA"):
      self.car.set_car(name)
      assert not self.car.shown and self.draw(10) == [] and not self.fake.calls

  def test_pulls_up_and_stays(self):
    self.car.set_car("HONDA_CRV_6G")
    assert self.car.shown
    assert not self.draw(10)  # it does not pop up out of nowhere
    widths = [self.draw(10 + ARRIVE_SECONDS * i / 60)[0].width for i in range(20, 61)]
    assert all(b <= a for a, b in itertools.pairwise(widths))  # from close by to further away
    parked = self.draw(10.1 + ARRIVE_SECONDS)[0]
    assert 536 * 0.6 < parked.x and parked.x + parked.width < 536 + 4 and parked.y > 80
    later = self.draw(500)[0]
    assert (later.x, later.y, later.width) == (parked.x, parked.y, parked.width)

  def test_settled_once_nothing_moves(self):
    assert self.car.settled(5)  # an empty road
    self.car.set_car("HONDA_CRV_6G")
    assert not self.car.settled(10)  # not painted yet
    self.draw(10)
    assert not self.car.settled(10 + ARRIVE_SECONDS + 1.0)  # still on the brakes
    assert self.car.settled(10 + ARRIVE_SECONDS + 1.2)
    self.car.arrive()
    assert not self.car.settled(20)

  def test_pulls_up_again(self):
    self.car.set_car("HONDA_CRV_6G")
    self.draw(10)
    assert self.draw(20)
    self.car.arrive()
    assert not self.draw(30)  # still behind you
    assert self.draw(40)

  def test_painted_once(self):
    for _ in range(3):
      self.car.set_car("HONDA_CRV_6G")
      self.draw(10)
    assert len(self.loaded) == 4 and not self.unloaded

  def test_the_other_car(self):
    self.car.set_car("HONDA_CRV_6G")
    self.draw(10)
    self.car.set_car("TOYOTA_COROLLA_TSS2")
    assert self.unloaded == self.loaded[:4]
    self.draw(20)
    assert len(self.loaded) == 8 and self.draw(30)

  def test_lights_after_dark(self):
    self.car.set_car("HONDA_CRV_6G")
    self.draw(10)
    lit = {}
    for look in (DAY, NIGHT):
      self.draw(100, look)
      glow = [args for name, args in self.fake.calls if name == "draw_circle_gradient"]
      body, lights = (args[5] for name, args in self.fake.calls if name == "draw_texture_pro")
      lit[look] = len(glow), body.r, lights.r
    assert lit[DAY] == (0, 255, 255)
    assert lit[NIGHT][0] == 3 and lit[NIGHT][1] < 200 and lit[NIGHT][2] == 255  # the car goes dark, its lights do not

  def test_empty_road_if_it_cannot_be_painted(self):
    with mock.patch.object(car_on_road, "paint", side_effect=RuntimeError), mock.patch.object(car_on_road.cloudlog, "exception") as report:
      self.car.set_car("HONDA_CRV_6G")
      assert self.draw(10) == [] and self.draw(20) == []
      report.assert_called_once()
