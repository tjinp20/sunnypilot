"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import stat
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import drive_shot
from openpilot.sunnypilot.selfdrive.ui.drive_shot import HEIGHT, LOOK_PERIOD, MOST_SHOTS, WIDTH, WORTH_KEEPING
from openpilot.sunnypilot.selfdrive.ui.drive_shot import Album, Shot, ShotWatch, png, saved_shots, taken_at

FRAME_W, FRAME_H, STRIDE = 1344, 760, 1408
HORIZON = 330  # rows of sky
Color = tuple[float, float, float]


def camera_frame(top: Color, horizon: Color, road: Color = (0.2, 0.2, 0.2)) -> Any:
  """A made up road under a sky, the way the camera sends it: NV12, with some unused bytes at the end of each row."""
  picture = np.empty((FRAME_H, FRAME_W, 3), np.float32)
  picture[:] = road
  picture[HORIZON:, ::40] = 0.8  # something with edges
  t = np.linspace(0, 1, HORIZON)[:, None, None]
  picture[:HORIZON] = np.array(top) * (1 - t) + np.array(horizon) * t
  r, g, b = np.moveaxis(picture, -1, 0)
  y = 16 + 255 * (0.257 * r + 0.504 * g + 0.098 * b)
  u = 128 + 255 * (-0.148 * r - 0.291 * g + 0.439 * b)
  v = 128 + 255 * (0.439 * r - 0.368 * g - 0.071 * b)
  data = np.zeros((FRAME_H * 3 // 2, STRIDE), np.uint8)
  data[:FRAME_H, :FRAME_W] = np.round(y)
  data[FRAME_H:, 0:FRAME_W:2], data[FRAME_H:, 1:FRAME_W:2] = np.round(u[::2, ::2]), np.round(v[::2, ::2])
  return SimpleNamespace(width=FRAME_W, height=FRAME_H, stride=STRIDE, uv_offset=STRIDE * FRAME_H, data=memoryview(data.reshape(-1)))


SUNSET = camera_frame((0.25, 0.35, 0.6), (1.0, 0.55, 0.2))
BLUE = camera_frame((0.35, 0.55, 0.85), (0.7, 0.8, 0.9))
GREY = camera_frame((0.6, 0.6, 0.6), (0.65, 0.65, 0.65))
NIGHT = camera_frame((0.02, 0.02, 0.03), (0.03, 0.03, 0.03), (0.01, 0.01, 0.01))


def score_of(frame: Any, sun: float | None = None) -> float:
  shot = Shot.copy_of(frame, 0.0)
  shot.judge(sun)
  return shot.score


class TestDriveShot(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.folder = Path(folder.name) / "shots"
    self.now = datetime.datetime(2026, 7, 4, 2, 30, 15, tzinfo=datetime.UTC)
    self.clock = mock.Mock(wraps=datetime.datetime)
    self.clock.now = lambda tz: self.now
    for patcher in (mock.patch.object(drive_shot, "folder", lambda: self.folder),
                    mock.patch.object(drive_shot, "system_time_valid", lambda: True),
                    mock.patch.object(drive_shot, "datetime", SimpleNamespace(datetime=self.clock, UTC=datetime.UTC))):
      patcher.start()
      self.addCleanup(patcher.stop)

  def test_a_sunset_wins(self):
    assert score_of(SUNSET) > 2 * score_of(BLUE) > 0
    assert score_of(BLUE) > score_of(GREY)
    assert score_of(GREY) < WORTH_KEEPING and score_of(NIGHT) < WORTH_KEEPING < score_of(SUNSET)

  def test_a_low_sun_counts(self):
    assert score_of(SUNSET, -1) > 1.7 * score_of(SUNSET, 40)
    assert abs(score_of(SUNSET, 40) - score_of(SUNSET)) < 0.01

  def test_no_sky_no_shot(self):
    trees = camera_frame((0.9, 0.5, 0.2), (0.9, 0.5, 0.2))
    rows = np.frombuffer(trees.data, np.uint8).copy().reshape(-1, STRIDE)
    leaves = np.random.default_rng(1).integers(16, 235, (FRAME_H // 10, STRIDE // 10), dtype=np.uint8)
    rows[:FRAME_H, :STRIDE // 10 * 10] = np.kron(leaves, np.ones((10, 10), np.uint8))
    trees.data = memoryview(rows.reshape(-1))
    assert score_of(trees) == 0.0

  def test_colors_and_size_of_the_picture(self):
    pixels = Shot.copy_of(SUNSET, 0.0).pixels()
    assert pixels.shape == (HEIGHT, WIDTH, 3) and pixels.dtype == np.uint8
    np.testing.assert_allclose(pixels[2, 500], np.array([0.25, 0.35, 0.6]) * 255, atol=5)
    # the hood is left out: 602 of the 760 rows are in it
    np.testing.assert_allclose(pixels[round(HORIZON / 602 * HEIGHT) - 6, 500], np.array([1.0, 0.55, 0.2]) * 255, atol=8)

  def test_the_camera_can_reuse_its_frame(self):
    frame = camera_frame((0.25, 0.35, 0.6), (1.0, 0.55, 0.2))
    shot = Shot.copy_of(frame, 0.0)
    np.frombuffer(frame.data, np.uint8)[:] = 0
    shot.judge(None)
    assert shot.score > WORTH_KEEPING

  def look(self, watch: ShotWatch, now: float, frame: Any, sun: float | None = 0.0, distance: float = 0.0):
    watch.look(now, frame, sun, distance)
    if watch._looking is not None:
      watch._looking.join()

  def test_keeps_the_best_one(self):
    watch = ShotWatch()
    assert watch.best is None
    self.look(watch, 0.0, GREY)
    assert watch.best is None  # nothing worth keeping yet
    for i, frame in enumerate((BLUE, SUNSET, BLUE), start=1):
      self.look(watch, i * LOOK_PERIOD, frame, distance=1000.0 * i)
    assert watch.best is not None and watch.best.distance == 2000.0
    watch.start_drive()
    assert watch.best is None

  def test_only_looks_now_and_then(self):
    watch = ShotWatch()
    with mock.patch.object(Shot, "copy_of", side_effect=Shot.copy_of) as copied:
      for i in range(round(3 * LOOK_PERIOD * 20)):  # 20 frames a second
        self.look(watch, i / 20, BLUE)
      assert copied.call_count == 3
      self.look(watch, 100.0, SUNSET, sun=-20.0)
      assert copied.call_count == 3  # it is dark

  def test_never_waits_for_a_slow_look(self):
    watch, begin = ShotWatch(), time.monotonic()
    with mock.patch.object(Shot, "judge", lambda shot, sun: time.sleep(0.3)), mock.patch.object(Shot, "copy_of", side_effect=Shot.copy_of) as copied:
      for i in range(5):
        watch.look(i * LOOK_PERIOD, BLUE, None, 0.0)
      assert time.monotonic() - begin < 0.2 and copied.call_count == 1
      assert watch._looking is not None
      watch._looking.join()

  def test_what_an_earlier_drive_saw_does_not_count(self):
    watch = ShotWatch()
    earlier = watch._drive
    watch.start_drive()
    watch._judge(earlier, Shot.copy_of(SUNSET, 0.0), None)
    assert watch.best is None

  def test_a_frame_it_cannot_use(self):
    watch = ShotWatch()
    with mock.patch.object(drive_shot, "score", side_effect=RuntimeError), mock.patch.object(drive_shot.cloudlog, "exception") as report:
      self.look(watch, 0.0, SUNSET)
    assert watch.best is None
    report.assert_called_once()

  def test_a_broken_frame_does_not_reach_the_driving_screen(self):
    watch = ShotWatch()
    broken = SimpleNamespace(width=FRAME_W, height=FRAME_H, stride=STRIDE, uv_offset=STRIDE * FRAME_H, data=memoryview(b"too short"))
    with mock.patch.object(drive_shot.cloudlog, "exception") as report:
      for i in range(5):
        self.look(watch, i * LOOK_PERIOD, broken)
      report.assert_called_once()
      self.look(watch, 100.0, SUNSET)
      assert watch.best is None
      watch.start_drive()
      self.look(watch, 200.0, SUNSET)
    assert watch.best is not None

  def test_png(self):
    pixels = np.random.default_rng(1).integers(0, 256, (12, 17, 3), dtype=np.uint8)
    self.folder.mkdir()
    (self.folder / "a.png").write_bytes(png(pixels))
    image = rl.load_image(str(self.folder / "a.png"))
    assert (image.width, image.height) == (17, 12)
    assert (np.frombuffer(image.to_bytes(12 * 17 * 3), np.uint8).reshape(12, 17, 3) == pixels).all()

  def keep(self, album: Album, shot: Shot | None, again: bool = False):
    saving = album.keep(shot, again)
    if saving is not None:
      saving.join()

  def test_saves_the_shot_of_each_drive(self):
    album = Album()
    self.keep(album, None)
    assert saved_shots() == []
    self.keep(album, Shot.copy_of(SUNSET, 0.0))
    self.now += datetime.timedelta(hours=2)
    self.keep(album, Shot.copy_of(BLUE, 0.0))
    assert [path.name for path in saved_shots()] == ["20260704T043015Z.png", "20260704T023015Z.png"]
    assert taken_at(saved_shots()[1]) == self.now - datetime.timedelta(hours=2)
    assert len(list(self.folder.iterdir())) == 2 and stat.S_IMODE(self.folder.stat().st_mode) == 0o700

  def test_driving_on_after_park(self):
    album, shot = Album(), Shot.copy_of(BLUE, 0.0)
    self.keep(album, shot)
    first = saved_shots()
    self.now += datetime.timedelta(minutes=20)
    self.keep(album, shot, again=True)
    assert saved_shots() == first  # the same one again
    self.keep(album, Shot.copy_of(SUNSET, 0.0), again=True)
    second = saved_shots()
    assert len(second) == 1 and second != first  # a better one takes its place
    self.now += datetime.timedelta(hours=1)
    self.keep(album, None)  # a drive without one
    self.keep(album, Shot.copy_of(SUNSET, 0.0), again=True)  # until it went on
    assert len(saved_shots()) == 2 and second[0] in saved_shots()

  def test_never_more_than_that(self):
    self.folder.mkdir()
    for i in range(MOST_SHOTS):
      (self.folder / f"20260101T0000{i:02d}Z.png").touch()
    (self.folder / "mine.png").touch()
    self.keep(Album(), Shot.copy_of(SUNSET, 0.0))
    names = [path.name for path in saved_shots()]
    assert len(names) == MOST_SHOTS and names[0] == "20260704T023015Z.png" and "20260101T000000Z.png" not in names
    assert (self.folder / "mine.png").exists()

  def test_not_without_the_time(self):
    with mock.patch.object(drive_shot, "system_time_valid", lambda: False):
      self.keep(Album(), Shot.copy_of(SUNSET, 0.0))
    assert saved_shots() == []

  def test_no_room_left(self):
    with mock.patch.object(drive_shot, "atomic_write", side_effect=OSError), mock.patch.object(drive_shot.cloudlog, "exception") as report:
      self.keep(Album(), Shot.copy_of(SUNSET, 0.0))
    assert saved_shots() == []
    report.assert_called_once()
