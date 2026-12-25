"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Shot of the day: the best looking picture the road camera saw on a drive, like a sunset or a skyline.

While you drive it looks at one picture every few seconds and keeps only the best one so far, in memory. What counts is the
sky: how much of it there is, its colors, and how low the sun is. A dull or dark drive has no shot. When you park, the best
one is saved.

The road camera sees license plates and the places you go. So the pictures are in a folder of their own on the device, folder(),
which is outside of the software and outside of everything that is uploaded, and there are never more than MOST_SHOTS of them.
"""
import datetime
import math
import os
import re
import struct
import threading
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from openpilot.common.hardware import PC
from openpilot.common.hardware.hw import Paths
from openpilot.common.swaglog import cloudlog
from openpilot.common.time_helpers import system_time_valid
from openpilot.common.utils import atomic_write

LOOK_PERIOD = 7.0  # seconds between two pictures
DARK_BELOW = -12.0  # degrees. With the sun this far down there is nothing to see
WORTH_KEEPING = 0.3  # a plain day is a little above this, a good sunset is more than twice that

SCREEN_WIDTH, SCREEN_HEIGHT = 536, 240  # what is left out is at the bottom, where the hood is
WIDTH, HEIGHT = 2 * SCREEN_WIDTH, 2 * SCREEN_HEIGHT  # of the saved picture
COLUMNS, ROWS = 134, 60  # of the small one the score is made from
SKY_ROWS = 40  # it ends here at the latest
MOST_SHOTS = 60
NAME = re.compile(r"\d{8}T\d{6}Z\.png")
NAME_FORMAT = "%Y%m%dT%H%M%SZ.png"


def folder() -> Path:
  return Path(Paths.comma_home()) / "drive_shots" if PC else Path("/data/drive_shots")


def to_rgb(y: np.ndarray, uv: np.ndarray) -> np.ndarray:
  """From the camera's colors, one u and v for each y here, to 0..1."""
  y, u, v = (y.astype(np.float32) - 16) * (1.164 / 255), (uv[..., 0].astype(np.float32) - 128) / 255, (uv[..., 1].astype(np.float32) - 128) / 255
  return np.clip(np.stack([y + 1.596 * v, y - 0.392 * u - 0.813 * v, y + 2.017 * u], axis=-1), 0, 1)


def small_picture(y: np.ndarray, uv: np.ndarray) -> np.ndarray:
  """COLUMNS x ROWS, each pixel the average of what it stands for. Every other pixel of y is plenty for that, and uv has no more."""
  h, w = uv.shape[0] // ROWS, uv.shape[1] // COLUMNS
  every = np.concatenate([y[:ROWS * h * 2:2, :COLUMNS * w * 2:2, None], uv[:ROWS * h, :COLUMNS * w]], axis=2)
  down = every.reshape(ROWS, h, COLUMNS * w * 3).sum(axis=1, dtype=np.uint16)
  small = down.reshape(ROWS, COLUMNS, w, 3).sum(axis=2, dtype=np.uint32).astype(np.float32) / (h * w)
  return to_rgb(small[..., 0], small[..., 1:])


def find_sky(picture: np.ndarray) -> np.ndarray:
  """Which pixels are sky: everything without an edge in it, from the top down to the first thing in the way."""
  edges = np.zeros(picture.shape[:2], np.float32)
  edges[1:-1, 1:-1] = (np.abs(picture[1:-1, 2:] - picture[1:-1, :-2]).max(axis=2) + np.abs(picture[2:, 1:-1] - picture[:-2, 1:-1]).max(axis=2))
  even = edges < 0.07
  sky = np.zeros_like(even)
  still, missed = np.ones(picture.shape[1], bool), np.zeros(picture.shape[1], int)
  for row in range(SKY_ROWS):
    missed = np.where(even[row], 0, missed + 1)
    still &= missed < 2  # a wire does not end it
    sky[row] = still & even[row]
  # the side of a truck has no edges either, but it is not lit like the sky
  light = picture.mean(axis=2)
  return sky & (light > 0.45 * np.percentile(light[:34], 90))


def score(picture: np.ndarray, sun: float | None) -> float:
  """How good a small picture looks. sun is its height in degrees, None when that is not known."""
  sky = find_sky(picture)
  share, depth = sky.sum() / (COLUMNS * SKY_ROWS), np.percentile(sky.sum(axis=0), 25) / SKY_ROWS
  if share < 0.08:
    return 0.0
  pixels = picture[sky]
  r, g, b = pixels.T
  lit = pixels.max(axis=1) > 0.13
  warm = float((np.clip((r - g) * 3 + (r - b) * 0.8, 0, 1) * lit).mean())
  cool = float((np.clip((b - r) * 2.5, 0, 1) * lit).mean())
  rows = [picture[row][sky[row]].mean(axis=0) for row in range(SKY_ROWS) if sky[row].sum() > 8]
  fade = float(np.ptp(np.array(rows), axis=0).max()) if rows else 0.0  # from the horizon to the top
  clouds = float(pixels.mean(axis=1).std())
  golden = math.exp(-((sun + 1) / 5) ** 2) if sun is not None else 0.0
  room = (0.25 + 0.75 * min(share / 0.45, 1)) * min(depth / 0.25, 1)
  return float(room * (2.2 * warm + 6.4 * min(warm, cool) + 0.8 * fade + 1.5 * clouds) * (1 + 0.8 * golden))


def _resize(plane: np.ndarray, height: int, width: int) -> np.ndarray:
  def ends(size: int, count: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    at = np.clip((np.arange(size) + 0.5) * count / size - 0.5, 0, count - 1)
    low = np.minimum(at.astype(int), count - 2)
    return low, low + 1, (at - low).astype(np.float32)
  a, b, t = ends(height, plane.shape[0])
  t = t.reshape(-1, *[1] * (plane.ndim - 1))
  rows = plane[a] * (1 - t) + plane[b] * t
  a, b, t = ends(width, plane.shape[1])
  t = t.reshape(-1, *[1] * (plane.ndim - 2))
  return rows[:, a] * (1 - t) + rows[:, b] * t


class Shot:
  """One picture, the way the camera gave it."""

  def __init__(self, y: np.ndarray, uv: np.ndarray, distance: float = 0.0):
    """distance is how far into the drive it was, in meters."""
    self._y, self._uv = y, uv
    self.distance = distance
    self.score = 0.0
    self._pixels: np.ndarray | None = None
    self._lock = threading.Lock()

  @classmethod
  def copy_of(cls, frame: Any, distance: float) -> "Shot":
    """The camera uses the frame again soon."""
    rows = min(round(frame.width * SCREEN_HEIGHT / SCREEN_WIDTH), frame.height) // 2 * 2
    data = np.frombuffer(frame.data, np.uint8)
    y = data[:rows * frame.stride].reshape(rows, frame.stride)[:, :frame.width]
    uv = data[frame.uv_offset:frame.uv_offset + rows // 2 * frame.stride].reshape(rows // 2, frame.stride)[:, :frame.width]
    return cls(y.copy(), uv.copy().reshape(rows // 2, frame.width // 2, 2), distance)

  def judge(self, sun: float | None) -> None:
    self.score = score(small_picture(self._y, self._uv), sun)

  def pixels(self) -> np.ndarray:
    """WIDTH x HEIGHT in RGB. This takes a moment, so not where the screen is drawn."""
    with self._lock:
      if self._pixels is None:
        self._pixels = np.round(to_rgb(_resize(self._y, HEIGHT, WIDTH), _resize(self._uv, HEIGHT, WIDTH)) * 255).astype(np.uint8)
      return self._pixels


class ShotWatch:
  """The best one of this drive."""

  def __init__(self):
    self._looking: threading.Thread | None = None
    self.start_drive()

  def start_drive(self) -> None:
    self._drive = object()  # what an earlier drive still looks at is of no use
    self._next_look = float("-inf")
    self._best: Shot | None = None

  @property
  def best(self) -> Shot | None:
    """None when there was nothing worth keeping."""
    return self._best

  def look(self, now: float, frame: Any, sun: float | None, distance: float) -> None:
    """Call this with every frame. It copies one of them now and then, and the rest happens on the side."""
    if now < self._next_look or (self._looking is not None and self._looking.is_alive()):
      return
    self._next_look = now + LOOK_PERIOD
    if sun is not None and sun < DARK_BELOW:
      return
    try:
      self._looking = threading.Thread(target=self._judge, args=(self._drive, Shot.copy_of(frame, distance), sun), daemon=True)
      self._looking.start()
    except Exception:  # whatever it is, the driving screen goes on without this
      cloudlog.exception("shot of the day: could not take a picture, so there are none on this drive")
      self._next_look = float("inf")

  def _judge(self, drive: object, shot: Shot, sun: float | None) -> None:
    try:
      shot.judge(sun)
    except Exception:
      cloudlog.exception("shot of the day: could not look at a picture")
      return
    least = self._best.score if self._best is not None else WORTH_KEEPING
    if drive is self._drive and shot.score > least:
      self._best = shot


def png(pixels: np.ndarray) -> bytes:
  height, width = pixels.shape[:2]
  lines = np.zeros((height, 1 + width * 3), np.uint8)
  lines[:, 0] = 1  # each pixel is written as the difference to the one on its left
  lines[:, 1:4] = pixels[:, 0]
  lines[:, 4:] = (pixels[:, 1:] - pixels[:, :-1]).reshape(height, -1)

  def part(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
  header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
  return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", header) + part(b"IDAT", zlib.compress(lines.tobytes(), 3)) + part(b"IEND", b"")


def saved_shots() -> list[Path]:
  """Newest first."""
  try:
    return sorted((path for path in folder().iterdir() if NAME.fullmatch(path.name)), reverse=True)
  except OSError:
    return []


def taken_at(path: Path) -> datetime.datetime:
  """When that drive ended, in UTC."""
  return datetime.datetime.strptime(path.name, NAME_FORMAT).replace(tzinfo=datetime.UTC)


class Album:
  """Saves the shot of each drive. Without constant power the device goes off soon after you park, so it does that right away."""

  def __init__(self):
    self._lock = threading.Lock()
    self._shot: Shot | None = None
    self._path: Path | None = None  # of the last one

  def keep(self, shot: Shot | None, again: bool) -> threading.Thread | None:
    """again is when the same drive went on after park. Then a better shot takes the place of the one before it."""
    if again and (shot is None or shot is self._shot):
      return None
    self._shot = shot
    saving = threading.Thread(target=self._save, args=(shot, again), daemon=True)
    saving.start()
    return saving

  def _save(self, shot: Shot | None, again: bool) -> None:
    with self._lock:
      before, self._path = self._path if again else None, None
      if shot is None:
        return
      try:
        if not system_time_valid():
          self._path = before
          return  # it would end up somewhere among the old ones
        folder().mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder() / datetime.datetime.now(datetime.UTC).strftime(NAME_FORMAT)
        with atomic_write(str(path), "wb", overwrite=True) as file:
          file.write(png(shot.pixels()))
          file.flush()
          os.fsync(file.fileno())
        directory = os.open(folder(), os.O_RDONLY)
        try:
          os.fsync(directory)
        finally:
          os.close(directory)
        self._path = path
        for old in ([before] if before is not None and before != path else []) + saved_shots()[MOST_SHOTS:]:
          old.unlink(missing_ok=True)
      except Exception:
        cloudlog.exception("shot of the day: could not save it")
