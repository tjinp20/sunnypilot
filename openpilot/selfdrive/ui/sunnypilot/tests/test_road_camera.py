"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import itertools
import os
import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np
from msgq.visionipc import VisionIpcServer

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import car_colors, other_cars, real_sky
from openpilot.sunnypilot.selfdrive.ui.car_colors import Cars
from openpilot.sunnypilot.selfdrive.ui.lane_paint import AHEAD, KEEP, LINES, STEP, Kind, Look, Paint, PaintMemory, kind_of, measure, moved_over, shifted
from openpilot.sunnypilot.selfdrive.ui.road_camera import Answer, Ask, RoadCamera
from openpilot.sunnypilot.selfdrive.ui.road_camera_reader import Reader

WIDTH, HEIGHT, FOCAL = 1344, 760, 1141.5
CAMERA_HEIGHT = 1.2
PICTURE_FROM_ROAD = np.array([[FOCAL, 0, WIDTH / 2], [0, FOCAL, HEIGHT / 2], [0, 0, 1]]) @ np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float)
LANE = 3.6
GAPS, SOLID, WORN = "gaps", "solid", "worn"
Line = tuple[float, str, bool]  # m to the right, how it is painted, yellow


def picture(travel: float, lines: list[Line], road: int = 60, paint: int = 190, seed: int = 0) -> np.ndarray:
  """A flat and straight road, as the camera sees it, with the brightness first and then the colors."""
  v, u = np.mgrid[0:HEIGHT, 0:WIDTH]
  x = np.where(v > HEIGHT / 2 + 5, FOCAL * CAMERA_HEIGHT / np.maximum(v - HEIGHT / 2, 1), np.inf)
  with np.errstate(invalid="ignore"):
    y = (u - WIDTH / 2) * x / FOCAL
  light = np.random.default_rng(seed).normal(road, 3, (HEIGHT, WIDTH))
  colors = np.full((HEIGHT // 2, WIDTH), 128, np.uint8)
  for side, kind, yellow in lines:
    on = np.abs(y - side) < 0.08
    if kind == GAPS:
      on &= np.where(np.isfinite(x), x + travel, 0) % 12.19 < 3.05
    elif kind == WORN:
      on[:] = False
    light[on] = paint
    if yellow:
      colors[:, ::2][on[::2, ::2]] = 100
  return np.concatenate([np.clip(light, 0, 255).astype(np.uint8).ravel(), colors.ravel()])


def tinted(scene: np.ndarray, light: tuple[float, float, float]) -> np.ndarray:
  """A gray scene in light of some color."""
  out = scene.copy()
  red, green, blue = light
  bright = 0.299 * red + 0.587 * green + 0.114 * blue
  gray = out[:WIDTH * HEIGHT].astype(float)
  out[:WIDTH * HEIGHT] = np.clip(gray * bright, 0, 255)
  half = gray.reshape(HEIGHT, WIDTH)[::2, ::2]
  colors = out[WIDTH * HEIGHT:].reshape(HEIGHT // 2, WIDTH // 2, 2)
  colors[..., 0], colors[..., 1] = 128 + half * (blue - bright) / 1.772, 128 + half * (red - bright) / 1.402
  return out


def add_car(scene: np.ndarray, place: np.ndarray, tint: tuple[int, ...]) -> np.ndarray:
  """The rear of a car: paint, with a dark window above and a dark bumper below."""
  out = scene.copy()
  ahead, side, down, _ = place.tolist()
  (left, top), (right, low) = ((WIDTH / 2 + FOCAL * (side + y) / ahead, HEIGHT / 2 + FOCAL * (down - up) / ahead) for y, up in ((-0.9, 1.45), (0.9, 0.0)))
  light, colors = out[:WIDTH * HEIGHT].reshape(HEIGHT, WIDTH), out[WIDTH * HEIGHT:].reshape(HEIGHT // 2, WIDTH // 2, 2)
  red, green, blue = tint
  bright = 0.299 * red + 0.587 * green + 0.114 * blue
  rows = [round(top + (low - top) * share) for share in (0.0, 0.25, 0.75, 1.0)]
  for start, stop, strength in zip(rows, rows[1:], (0.15, 1.0, 0.15), strict=False):
    light[start:stop, round(left):round(right)] = bright * strength
    colors[start // 2:stop // 2, round(left) // 2:round(right) // 2] = (128 + (blue - bright) * strength / 1.772, 128 + (red - bright) * strength / 1.402)
  return out


def add_sky(scene: np.ndarray) -> np.ndarray:
  """A clear one, over a dark edge at the horizon."""
  out = scene.copy()
  light, colors = out[:WIDTH * HEIGHT].reshape(HEIGHT, WIDTH), out[WIDTH * HEIGHT:].reshape(HEIGHT // 2, WIDTH // 2, 2)
  light[:340], light[340:380] = np.linspace(105, 150, 340)[:, None], 20
  colors[:170] = np.linspace((168, 100), (145, 118), 170)[:, None]
  return out


def look_at(lines: list[Line], travel: float, frame: int = 0, seen: tuple[bool, ...] = (True,) * 4) -> Look:
  sides = np.array([[line[0]] * len(AHEAD) for line in lines])
  return Look(frame, travel, sides, np.full_like(sides, CAMERA_HEIGHT), np.array(seen), PICTURE_FROM_ROAD)


def road(*kinds: str, yellow: int | None = None, over: float = 0.0) -> list[Line]:
  return [((i - 1.5) * LANE - over, kind, i == yellow) for i, kind in enumerate(kinds)]


class TestLanePaint(OpenpilotTestCase):
  def see(self, memory: PaintMemory, lines: list[Line], start: float, looks: int, step: float = 5.0, **values) -> Paint:
    out = None
    for i in range(looks):
      look = look_at(lines, start + i * step)
      out = memory.add(look, *measure(picture(look.travel, lines, seed=i, **values), WIDTH, HEIGHT, WIDTH, WIDTH * HEIGHT, look))
    assert out is not None
    return out

  def test_solid_and_with_gaps(self):
    for name, values in (("day", {}), ("bright road", {"road": 150, "paint": 215}), ("night", {"road": 14, "paint": 60})):
      with self.subTest(name):
        paint = self.see(PaintMemory(), road(GAPS, SOLID, GAPS, SOLID, yellow=1), 1000.0, 9, **values)
        assert paint.kinds == (Kind.DASHED, Kind.SOLID, Kind.DASHED, Kind.SOLID)
        np.testing.assert_allclose(paint.sides, [-5.4, -1.8, 1.8, 5.4])
        assert paint.tints[1] > 8 and (np.abs(np.delete(paint.tints, 1)) < 2).all()

  def test_at_any_speed(self):
    for step in (0.5, 2.0, 7.0):
      with self.subTest(step):
        assert self.see(PaintMemory(), road(GAPS, SOLID, GAPS, SOLID), 50.0, round(45 / step), step).kinds == (1, 2, 1, 2)

  def test_no_guess_without_paint_or_before_it_has_seen_enough(self):
    assert self.see(PaintMemory(), road(WORN, WORN, WORN, WORN), 0.0, 12).kinds == (0, 0, 0, 0)
    assert self.see(PaintMemory(), road(GAPS, SOLID, GAPS, SOLID), 0.0, 3).kinds == (0, 0, 0, 0)

  def test_a_change_of_the_paint(self):
    memory = PaintMemory()
    assert self.see(memory, road(GAPS, GAPS, SOLID, SOLID), 0.0, 9).kinds == (1, 1, 2, 2)
    assert self.see(memory, road(GAPS, SOLID, GAPS, SOLID), 45.0, 10).kinds == (1, 2, 1, 2)
    assert self.see(memory, road(WORN, SOLID, WORN, SOLID), 95.0, 8).kinds == (1, 2, 1, 2)  # what it was, for a while
    assert self.see(memory, road(WORN, SOLID, WORN, SOLID), 135.0, 20).kinds == (0, 2, 0, 2)

  def test_a_lane_change_gives_them_other_numbers(self):
    memory = PaintMemory()
    lines = [(-5.4, SOLID, False), (-1.8, GAPS, False), (1.8, GAPS, False), (5.4, SOLID, False), (9.0, GAPS, False)]
    self.see(memory, lines[:4], 0.0, 9)
    for i in range(1, 11):  # to the right, and halfway there the model counts from the next lane
      over = i * LANE / 10
      four = lines[:4] if over < LANE / 2 else lines[1:]
      paint = self.see(memory, [(side - over, kind, yellow) for side, kind, yellow in four], 45.0 + i * 3, 1)
      assert paint.kinds[1 if over < LANE / 2 else 0] == Kind.DASHED and paint.kinds[3 if over < LANE / 2 else 2] == Kind.SOLID
    assert paint.kinds == (Kind.DASHED, Kind.DASHED, Kind.SOLID, Kind.UNKNOWN)  # the last one is new

  def test_it_starts_over(self):
    memory = PaintMemory()
    self.see(memory, road(GAPS, SOLID, GAPS, SOLID), 500.0, 9)
    assert self.see(memory, road(SOLID, GAPS, SOLID, GAPS), 2000.0, 1).kinds == (0, 0, 0, 0)  # nobody asked for a while
    self.see(memory, road(GAPS, SOLID, GAPS, SOLID), 2005.0, 9)
    assert self.see(memory, road(SOLID, GAPS, SOLID, GAPS), 3.0, 1).kinds == (0, 0, 0, 0)  # the next drive

  def test_outside_of_the_picture(self):
    lines = road(SOLID, SOLID, SOLID, SOLID)
    for look in (look_at([(side * 20, kind, yellow) for side, kind, yellow in lines], 0.0), look_at(lines, 0.0, seen=(False,) * 4),
                 replace(look_at(lines, 0.0), sides=np.full((LINES, len(AHEAD)), np.nan)),
                 replace(look_at(lines, 0.0), picture_from_road=-PICTURE_FROM_ROAD)):
      paint, tint = measure(picture(0.0, lines), WIDTH, HEIGHT, WIDTH, WIDTH * HEIGHT, look)
      assert np.isnan(paint).all() and np.isnan(tint).all()
      assert PaintMemory().add(look, paint, tint).kinds == (0, 0, 0, 0)

  def test_light_and_dark_of_another_rhythm_is_neither(self):
    at = np.arange(KEEP) * STEP
    assert kind_of((at % 12.19 < 3.05) * 1.0)[0] == Kind.DASHED
    for every, on in ((5.0, 2.5), (30.0, 15.0)):
      assert kind_of((at % every < on) * 1.0)[0] == Kind.UNKNOWN
    random = np.random.default_rng(1)
    assert not any(kind_of(random.uniform(0, 1, KEEP) * (random.uniform(0, 1, KEEP) < 0.5))[0] for _ in range(200))

  def test_which_line_is_which(self):
    none = np.nan
    lines = np.array([-5.4, -1.8, 1.8, 5.4])
    for after, by in ((lines + 0.5, 0), (np.array([-1.7, 1.9, 5.5, 9.1]), 1), (np.array([-9.1, -5.5, -1.9, 1.7]), -1), (np.full(4, none), 0),
                      (np.array([none, 1.9, 5.5, none]), 1), (np.array([none, -3.6, none, none]), None)):
      assert moved_over(lines, after) == by
    np.testing.assert_array_equal(shifted(np.array([1, 2, 3, 4]), 1, 0), [2, 3, 4, 0])
    np.testing.assert_array_equal(shifted(np.array([1, 2, 3, 4]), -1, 0), [0, 1, 2, 3])


ECHO = """
import os, pickle, sys
import numpy as np
from openpilot.sunnypilot.selfdrive.ui.lane_paint import Kind, Paint
from openpilot.sunnypilot.selfdrive.ui.road_camera import Answer
while True:
  try:
    ask = pickle.load(sys.stdin.buffer)
  except EOFError:
    break
  answer = None
  if ask.frame:
    look = ask.lines
    paint = Paint(look.travel, look.sides[:, 0], (Kind.SOLID,) * 4, np.full(4, float(os.getpid()))) if look is not None else None
    answer = Answer(paint, ("red", None) if ask.cars is not None else None, 0.5 if ask.sky else None)
  pickle.dump(answer, sys.stdout.buffer)
  sys.stdout.buffer.flush()
"""
FOUR = road(SOLID, SOLID, SOLID, SOLID)


def ask_for(look: Look | None = None, frame: int = 1, cars: Cars | None = None, sky: bool = False, sun: float | None = None) -> Ask:
  return Ask(look.frame if look is not None else frame, PICTURE_FROM_ROAD, look, cars, sky, sun)


class TestRoadCamera(OpenpilotTestCase):
  def camera(self, *command: str) -> RoadCamera:
    camera = RoadCamera(list(command)) if command else RoadCamera()
    self.addCleanup(camera.run, False)
    return camera

  def wait(self, condition) -> None:
    until = time.monotonic() + 30
    while not condition():  # only once more than it has to, as asking is one of them
      assert time.monotonic() < until
      time.sleep(0.01)

  def answer(self, camera: RoadCamera, ask: Ask) -> None:
    self.wait(lambda: camera.ask(ask))
    self.wait(lambda: camera.free)

  def test_it_only_runs_while_it_is_needed(self):
    camera = self.camera(sys.executable, "-c", ECHO)
    ask = ask_for(look_at(FOUR, 3.0, frame=5))
    assert camera.paint is None and not camera.free and not camera.ask(ask)
    for travel in (3.0, 4.0):
      camera.run(True)
      camera.run(True)
      assert camera.paint is None
      self.answer(camera, ask_for(look_at(FOUR, travel, frame=5)))
      assert camera.paint is not None and camera.paint.travel == travel and camera.paint.kinds == (Kind.SOLID,) * 4
      pid = int(camera.paint.tints[0])
      camera.run(False)
      assert camera.paint is None and not camera.free

      def gone(pid=pid) -> bool:
        try:
          os.kill(pid, 0)
        except ProcessLookupError:
          return True
        return False
      self.wait(gone)

  def test_one_ask_at_a_time(self):
    camera = self.camera(sys.executable, "-c", "import sys, time; time.sleep(60)")
    camera.run(True)
    ask = ask_for(look_at(FOUR, 3.0))
    self.wait(lambda: camera.ask(ask))
    start = time.monotonic()
    assert not any(camera.ask(ask) for _ in range(1000)) and not camera.free
    assert time.monotonic() - start < 0.5  # the screen does not wait
    assert camera._reader is not None and camera._reader._process is not None
    camera._reader._process.kill()

  def test_what_was_not_asked_stays_as_it_was(self):
    camera = self.camera(sys.executable, "-c", ECHO)
    camera.run(True)
    two = Cars(1.0, np.zeros((2, 4)))
    self.answer(camera, ask_for(look_at(FOUR, 3.0, frame=1), cars=two, sky=True))
    first = camera.paint
    assert first is not None and camera.colors == ("red", None) and camera.clouds == 0.5
    self.answer(camera, ask_for(frame=0, sky=True, cars=two))  # that frame is gone
    assert camera.paint is first and camera.colors is None and camera.clouds == 0.5
    self.answer(camera, ask_for(cars=two))
    assert camera.paint is first and camera.colors == ("red", None) and camera.clouds == 0.5
    self.answer(camera, ask_for(look_at(FOUR, 9.0, frame=1)))
    assert camera.paint is not None and camera.paint.travel == 9.0 and camera.colors is None  # the colors are of the cars in the last ask

  def test_when_it_stops_by_itself(self):
    for command in ((sys.executable, "-c", "print('hello')"), (sys.executable, "-c", "import sys; sys.exit(1)"), ("/no/such/program",)):
      camera = self.camera(*command)
      camera.run(True)
      reader = camera._reader
      time.sleep(0.4)
      for _ in range(3):
        camera.run(True)
        camera.ask(ask_for(look_at(FOUR, 3.0), sky=True))
      assert camera._reader is reader and camera.paint is None and camera.clouds is None  # it is not started over and over

  def test_the_real_one(self):
    kinds = road(GAPS, SOLID, GAPS, SOLID, yellow=1)
    server = VisionIpcServer("camerad")
    server.create_buffers_with_sizes(VisionStreamType.VISION_STREAM_NARROW_ROAD, 4, WIDTH, HEIGHT, WIDTH * HEIGHT * 3 // 2, WIDTH, WIDTH * HEIGHT)
    server.start_listener()
    camera = self.camera()
    camera.run(True)
    travel, frame = 0.0, 0
    places = np.array([[22.0, 0.0, CAMERA_HEIGHT, 0.0], [30.0, -LANE, CAMERA_HEIGHT, 0.0]])
    colors: list = []

    def drive() -> bool:
      """It looks at the frame before the last one, like the model."""
      nonlocal travel, frame
      if camera.free:
        colors.append(camera.colors)
        travel, frame = travel + 5, frame + 1
        for more, number in ((0, frame), (1, frame + 100000)):
          scene = add_sky(add_car(add_car(picture(travel + more, kinds), places[1], (200, 200, 205)), places[0], (150, 22, 26)))
          server.send(VisionStreamType.VISION_STREAM_NARROW_ROAD, scene.tobytes(), frame_id=number)
        time.sleep(0.1)
        camera.ask(ask_for(look_at(kinds, travel, frame), cars=Cars(frame * 0.3, places), sky=True, sun=40.0))
      return camera.paint is not None and camera.paint.kinds == (1, 2, 1, 2) and camera.clouds is not None and ("red", "white") in colors
    self.wait(drive)
    assert camera.paint is not None and camera.paint.tints[1] > 8
    assert camera.clouds is not None and camera.clouds < 0.05
    self.wait(lambda: camera.free)
    before = camera.paint
    self.answer(camera, ask_for(look_at(kinds, travel + 5, 77)))  # no such frame
    assert camera.paint is before

  def test_an_answer_from_a_frame_that_was_written_over(self):
    data = np.array(picture(0.0, FOUR))
    frame: Any = SimpleNamespace(data=data, width=WIDTH, height=HEIGHT, stride=WIDTH, uv_offset=WIDTH * HEIGHT, frame_id=5)
    reader = Reader()
    assert reader.answer(None, ask_for(look_at(FOUR, 3.0))) is None
    assert isinstance(reader.answer(frame, ask_for(look_at(FOUR, 3.0, frame=5))), Answer)
    assert reader.answer(frame, ask_for(look_at(FOUR, 3.0, frame=4))) is None


class TestCarColors(OpenpilotTestCase):
  PLACE = np.array([20.0, 0.3, CAMERA_HEIGHT, 0.0])

  def look(self, tint: tuple[int, int, int], place: np.ndarray = PLACE, road_light: int = 90, light: tuple[float, float, float] = (1.0, 1.0, 1.0)):
    """light is what a shade or a low sun makes of every color."""
    plain = picture(0.0, [], road=road_light)
    scene = add_car(tinted(plain, light), place, tuple(min(255, round(part * by)) for part, by in zip(tint, light, strict=True)))
    return car_colors.look_at(scene, WIDTH, HEIGHT, WIDTH, WIDTH * HEIGHT, PICTURE_FROM_ROAD, place)

  PAINT = {"white": (215, 216, 220), "silver": (108, 109, 113), "gray": (84, 85, 88), "black": (28, 29, 32), "red": (140, 24, 30), "orange": (190, 96, 30),
           "yellow": (190, 165, 50), "green": (40, 92, 62), "blue": (30, 62, 130)}

  def test_every_color(self):
    assert set(self.PAINT) == set(car_colors.PAINTS) == set(other_cars.BODIES)
    for name, tint in self.PAINT.items():
      for ahead in (8.0, 20.0, 60.0):
        with self.subTest(color=name, ahead=ahead):
          look = self.look(tint, np.array([ahead, 0.0, CAMERA_HEIGHT, 0.0]))
          assert look is not None and car_colors.paint_of(*look, sun=40.0) == name

  def test_the_color_of_the_light_does_not_count(self):
    for light in ((0.80, 0.95, 1.15), (1.15, 0.95, 0.75)):  # in the shade, and late in the afternoon
      for name in ("white", "gray", "black", "red"):
        with self.subTest(light=light, color=name):
          look = self.look(self.PAINT[name], light=light)
          assert look is not None and car_colors.paint_of(*look, sun=40.0) == name

  def test_no_yellow_cars_in_the_low_sun(self):
    look = self.look(self.PAINT["yellow"])
    assert look is not None and car_colors.paint_of(*look, sun=4.0) in ("white", "silver", "gray")

  def test_cars_it_can_not_see(self):
    for place in ((2.0, 0.0), (95.0, 0.0), (8.0, 6.0), (-10.0, 0.0)):
      plain = picture(0.0, [])
      assert car_colors.look_at(plain, WIDTH, HEIGHT, WIDTH, WIDTH * HEIGHT, PICTURE_FROM_ROAD, np.array([*place, CAMERA_HEIGHT, 0.0])) is None
    places = np.array([[10.0, 0.0, 1.2, 0.0], [30.0, 0.2, 1.2, 0.0], [30.0, 7.2, 1.2, 0.0], [40.0, 0.0, 1.2, 0.0]])
    assert car_colors.hidden(places) == [False, True, False, True]

  def test_it_takes_three_looks_and_a_car_keeps_its_color(self):
    book = car_colors.ColorBook()
    white, red = (1.0, 0.0, 0.0), (0.0, 1.4, 0.1)
    for i, known in enumerate((None, None, "red", "red")):
      assert book.add(Cars(i * 0.35, np.array([[30.0 - i, 0.0, 1.2, -3.0]])), [red], 30.0) == (known,)
    assert book.add(Cars(1.4, np.array([[20.0, 3.5, 1.2, 0.0], [26.0, 0.5, 1.2, -3.0]])), [white, None], 30.0) == (None, "red")  # one more beside it
    for i in range(5):
      assert book.add(Cars(1.7 + i * 0.3, np.array([[25.0, 1.0, 1.2, 0.0]])), [white if i == 2 else red], 30.0) == ("red",)  # a wrong one does not count
    assert book.add(Cars(9.0, np.array([[25.0, 1.0, 1.2, 0.0]])), [white], 30.0) == (None,)  # much later it is another car
    assert book.add(Cars(1.0, np.array([[25.0, 1.0, 1.2, 0.0]])), [white], 30.0) == (None,)  # the next drive

  def test_a_car_near_a_border_does_not_change_all_the_time(self):
    book, seen = car_colors.ColorBook(), []
    random = np.random.default_rng(5)
    for i in range(200):
      look = (car_colors.GRAYISH + float(random.normal(0, 0.09)), 0.0, 0.0)
      seen.append(book.add(Cars(i * 0.35, np.array([[30.0, 0.0, 1.2, 0.0]])), [look], 30.0)[0])
    assert sum(one != other for one, other in itertools.pairwise(seen[2:])) <= 1


class TestRealSky(OpenpilotTestCase):
  def sky(self, top: tuple[float, float, float], low: tuple[float, float, float], clouds: float = 0.0) -> np.ndarray:
    """A small picture: the sky from its top to the horizon, and trees below it."""
    down = np.linspace(0, 1, 34)[:, None, None]
    out = np.zeros((60, 134, 3), np.float32) + 0.15
    out[:34] = np.array(top) * (1 - down) + np.array(low) * down
    y, x = np.mgrid[:34, :134]
    lump = np.clip(np.sin(x / 9 + 1.3 * np.sin(y / 7)) + 0.6 * np.sin(y / 4 + x / 23), 0, 1)[..., None]
    out[:34] += clouds * lump * (0.80 - out[:34])
    return out + np.random.default_rng(2).normal(0, 0.002, out.shape).astype(np.float32)

  def test_clear_cloudy_and_gray(self):
    blue = (0.20, 0.38, 0.66), (0.50, 0.62, 0.76)
    clear, some, more = (real_sky.clouds_in(self.sky(*blue, clouds), 30.0) for clouds in (0.0, 0.25, 0.6))
    assert clear is not None and some is not None and more is not None
    assert clear < 0.05 and clear < some <= more and more > 0.4
    for light in (0.35, 0.5, 0.65):
      gray = real_sky.clouds_in(self.sky((light, light, light * 1.03), (light * 1.05, light * 1.05, light * 1.05)), 30.0)
      assert gray is not None and gray > 0.6

  def test_the_colors_of_the_evening_are_no_clouds(self):
    evening = self.sky((0.42, 0.45, 0.55), (0.75, 0.58, 0.45))
    clear = real_sky.clouds_in(evening, 1.0)
    assert clear is not None and clear < 0.1

  def test_not_enough_sky(self):
    assert real_sky.clouds_in(np.random.default_rng(1).random((60, 134, 3)).astype(np.float32), 30.0) is None

  def test_it_takes_three_looks_and_one_wrong_one_does_not_count(self):
    memory, seen = real_sky.SkyMemory(), []
    with mock.patch.object(real_sky, "small_picture"), mock.patch.object(real_sky, "clouds_in", side_effect=[0.1, None, 0.1, 0.1, 1.0, 0.1]):
      nothing = np.zeros(0)
      for _ in range(6):
        seen.append(memory.add(nothing, nothing, 30.0))
    assert seen == [None, None, None, 0.1, 0.1, 0.1]
