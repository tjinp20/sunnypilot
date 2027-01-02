"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Asks road_camera_reader.py what the drawn road wants to know about the camera picture: how the lane lines are painted, what color the cars
ahead are and how cloudy it is. What to look for is in lane_paint.py, car_colors.py and real_sky.py.

The screen tells it where the model sees the lines and where the cars are, so it does not have to listen to those itself. It asks one thing at a
time, and never waits for the answer.
"""
import pickle
from dataclasses import dataclass

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.car_colors import Cars
from openpilot.sunnypilot.selfdrive.ui.helper_process import HelperProcess, command_for
from openpilot.sunnypilot.selfdrive.ui.lane_paint import Look, Paint

COMMAND = command_for("openpilot.sunnypilot.selfdrive.ui.road_camera_reader")


@dataclass(frozen=True)
class Ask:
  """What to look at in one frame of the camera. None for what nobody wants to know this time."""
  frame: int
  picture_from_road: np.ndarray  # 3 by 3
  lines: Look | None = None
  cars: Cars | None = None
  sky: bool = False
  sun: float | None = None  # degrees above the horizon. It changes all colors while it is low


@dataclass(frozen=True)
class Answer:
  """What came of it. None for what was not asked, or is not known."""
  paint: Paint | None = None
  colors: tuple[str | None, ...] | None = None  # one for each car
  clouds: float | None = None  # 0 for a clear sky, up to 1


class ReaderProcess(HelperProcess):
  """The other program, and the last it said."""
  NAME = "road camera"
  LOSS = "the drawn road goes on without it"

  def __init__(self, command: list[str]):
    self.paint: Paint | None = None
    self.colors: tuple[str | None, ...] | None = None
    self.clouds: float | None = None
    self.asked = False  # and it has not answered yet
    super().__init__(command)

  def hear(self, news: Answer | None) -> None:
    if news is not None:  # it no longer had that frame
      self.paint = news.paint or self.paint
      self.colors = news.colors
      self.clouds = news.clouds if news.clouds is not None else self.clouds
    self.asked = False

  def forget(self) -> None:
    self.paint = self.colors = self.clouds = None


class RoadCamera:
  def __init__(self, command: list[str] = COMMAND):
    self._command = command
    self._reader: ReaderProcess | None = None

  @property
  def paint(self) -> Paint | None:
    return self._reader.paint if self._reader is not None else None

  @property
  def colors(self) -> tuple[str | None, ...] | None:
    """Of the cars in the last ask, once it is free again. None when it was not asked about any."""
    return self._reader.colors if self._reader is not None else None

  @property
  def clouds(self) -> float | None:
    return self._reader.clouds if self._reader is not None else None

  @property
  def free(self) -> bool:
    """Whether it would look at something right now."""
    return self._reader is not None and not self._reader.asked

  def run(self, on: bool) -> None:
    """Call it as often as you like. When the reader stops by itself, it is not started again before this was off."""
    if on and self._reader is None:
      self._reader = ReaderProcess(self._command)
    elif not on and self._reader is not None:
      self._reader.stop()
      self._reader = None

  def ask(self, ask: Ask) -> bool:
    """Returns whether it got through."""
    reader = self._reader
    if reader is None or reader.asked:
      return False
    reader.colors = None
    reader.asked = True  # before it can answer
    if not reader.send(pickle.dumps(ask, protocol=pickle.HIGHEST_PROTOCOL)):
      reader.asked = False
      return False
    return True
