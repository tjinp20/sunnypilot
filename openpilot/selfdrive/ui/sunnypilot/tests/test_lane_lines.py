"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import os
import sys
import time
from dataclasses import replace

import numpy as np
from msgq.visionipc import VisionIpcServer

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.lane_lines import LaneLines
from openpilot.sunnypilot.selfdrive.ui.lane_paint import AHEAD, KEEP, LINES, STEP, Kind, Look, Paint, PaintMemory, kind_of, measure, moved_over, shifted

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
while True:
  try:
    look = pickle.load(sys.stdin.buffer)
  except EOFError:
    break
  paint = None
  if look.frame:
    from openpilot.sunnypilot.selfdrive.ui.lane_paint import Kind, Paint
    paint = Paint(look.travel, look.sides[:, 0], (Kind.SOLID,) * 4, np.full(4, float(os.getpid())))
  pickle.dump(paint, sys.stdout.buffer)
  sys.stdout.buffer.flush()
"""


class TestLaneLines(OpenpilotTestCase):
  def lines(self, *command: str) -> LaneLines:
    lines = LaneLines(list(command)) if command else LaneLines()
    self.addCleanup(lines.run, False)
    return lines

  def wait(self, condition) -> None:
    until = time.monotonic() + 30
    while not condition():  # only once more than it has to, as asking is one of them
      assert time.monotonic() < until
      time.sleep(0.01)

  def test_it_only_runs_while_it_is_needed(self):
    lines = self.lines(sys.executable, "-c", ECHO)
    look = look_at(road(SOLID, SOLID, SOLID, SOLID), 3.0, frame=5)
    assert lines.paint is None and not lines.free and not lines.ask(look)
    for travel in (3.0, 4.0):
      lines.run(True)
      lines.run(True)
      assert lines.paint is None
      self.wait(lambda travel=travel: lines.ask(replace(look, travel=travel)))
      self.wait(lambda: lines.paint is not None and lines.free)
      assert lines.paint is not None and lines.paint.travel == travel and lines.paint.kinds == (Kind.SOLID,) * 4
      pid = int(lines.paint.tints[0])
      lines.run(False)
      assert lines.paint is None and not lines.free

      def gone(pid=pid) -> bool:
        try:
          os.kill(pid, 0)
        except ProcessLookupError:
          return True
        return False
      self.wait(gone)

  def test_one_look_at_a_time(self):
    lines = self.lines(sys.executable, "-c", "import sys, time; time.sleep(60)")
    lines.run(True)
    look = look_at(road(SOLID, SOLID, SOLID, SOLID), 3.0)
    self.wait(lambda: lines.ask(look))
    start = time.monotonic()
    assert not any(lines.ask(look) for _ in range(1000)) and not lines.free
    assert time.monotonic() - start < 0.5  # the screen does not wait
    assert lines._reader is not None and lines._reader._process is not None
    lines._reader._process.kill()

  def test_a_frame_that_is_gone_does_not_take_back_the_last_answer(self):
    lines = self.lines(sys.executable, "-c", ECHO)
    lines.run(True)
    look = look_at(road(SOLID, SOLID, SOLID, SOLID), 3.0, frame=1)
    self.wait(lambda: lines.ask(look))
    self.wait(lambda: lines.free)
    first = lines.paint
    assert first is not None and lines.ask(replace(look, frame=0))
    self.wait(lambda: lines.free)
    assert lines.paint is first

  def test_when_it_stops_by_itself(self):
    for command in ((sys.executable, "-c", "print('hello')"), (sys.executable, "-c", "import sys; sys.exit(1)"), ("/no/such/program",)):
      lines = self.lines(*command)
      lines.run(True)
      reader = lines._reader
      time.sleep(0.4)
      for _ in range(3):
        lines.run(True)
        lines.ask(look_at(road(SOLID, SOLID, SOLID, SOLID), 3.0))
      assert lines._reader is reader and lines.paint is None  # it is not started over and over

  def test_the_real_one(self):
    kinds = road(GAPS, SOLID, GAPS, SOLID, yellow=1)
    server = VisionIpcServer("camerad")
    server.create_buffers_with_sizes(VisionStreamType.VISION_STREAM_NARROW_ROAD, 4, WIDTH, HEIGHT, WIDTH * HEIGHT * 3 // 2, WIDTH, WIDTH * HEIGHT)
    server.start_listener()
    lines = self.lines()
    lines.run(True)
    travel, frame = 0.0, 0

    def drive() -> bool:
      """It looks at the frame before the last one, like the model."""
      nonlocal travel, frame
      if lines.free:
        travel, frame = travel + 5, frame + 1
        server.send(VisionStreamType.VISION_STREAM_NARROW_ROAD, picture(travel, kinds).tobytes(), frame_id=frame)
        server.send(VisionStreamType.VISION_STREAM_NARROW_ROAD, picture(travel + 1, kinds).tobytes(), frame_id=frame + 100000)
        time.sleep(0.1)
        lines.ask(look_at(kinds, travel, frame))
      return lines.paint is not None and lines.paint.kinds == (1, 2, 1, 2)
    self.wait(drive)
    assert lines.paint is not None and lines.paint.tints[1] > 8
    self.wait(lambda: lines.free)
    before = lines.paint
    self.wait(lambda: lines.ask(look_at(kinds, travel + 5, 77)))  # no such frame
    self.wait(lambda: lines.free)
    assert lines.paint is before
