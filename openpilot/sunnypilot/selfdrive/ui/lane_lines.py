"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Asks lane_reader.py how the lane lines on the camera picture are painted, for the drawn road. What to look for is in lane_paint.py.

The screen tells it where the model sees the lines, so it does not have to listen to the model itself. It asks for one look at a time, and
never waits for the answer.
"""
import pickle

from openpilot.sunnypilot.selfdrive.ui.helper_process import HelperProcess, command_for
from openpilot.sunnypilot.selfdrive.ui.lane_paint import Look, Paint

COMMAND = command_for("openpilot.sunnypilot.selfdrive.ui.lane_reader")


class ReaderProcess(HelperProcess):
  """The other program, and the last it said."""
  NAME = "lane lines"
  LOSS = "the drawn road goes on without them"

  def __init__(self, command: list[str]):
    self.paint: Paint | None = None
    self.asked = False  # and it has not answered yet
    super().__init__(command)

  def hear(self, news: Paint | None) -> None:
    if news is not None:  # it no longer had that frame
      self.paint = news
    self.asked = False

  def forget(self) -> None:
    self.paint = None


class LaneLines:
  def __init__(self, command: list[str] = COMMAND):
    self._command = command
    self._reader: ReaderProcess | None = None

  @property
  def paint(self) -> Paint | None:
    return self._reader.paint if self._reader is not None else None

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

  def ask(self, look: Look) -> bool:
    """Returns whether it got through."""
    reader = self._reader
    if reader is None or reader.asked:
      return False
    reader.asked = True  # before it can answer
    if not reader.send(pickle.dumps(look, protocol=pickle.HIGHEST_PROTOCOL)):
      reader.asked = False
      return False
    return True
