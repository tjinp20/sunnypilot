"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The roads around you on the map, for the drawn road.

Reading the map and working out the shapes takes too long for the screen, so map_follower.py does it, a program of its own that only the
screen knows about, see helper_process.py. If it stops, or if there is no map, the drawn road looks as it does without it.
"""
from dataclasses import dataclass

from openpilot.sunnypilot.selfdrive.ui.helper_process import HelperProcess, command_for
from openpilot.sunnypilot.selfdrive.ui.road_shapes import Shapes

COMMAND = command_for("openpilot.sunnypilot.selfdrive.ui.map_follower")


@dataclass(frozen=True)
class Fix:
  """Where you are on the shapes."""
  time: float  # seconds, time.monotonic()
  number: int  # of the shapes
  along: float  # m along your road
  clear: bool  # False when it is not sure which road you are on, for example in a turn
  one_way: bool = False
  lanes: int = 0  # 0 when the map does not say


class FollowerProcess(HelperProcess):
  """The other program, and the last it said."""
  NAME = "map roads"
  LOSS = "the drawn road goes on without them"

  def __init__(self, command: list[str]):
    self.shapes: Shapes | None = None
    self.fix: Fix | None = None
    self.knows: float | None = None  # what it was told last
    super().__init__(command)

  def hear(self, news: Shapes | Fix) -> None:
    if isinstance(news, Fix):
      self.fix = news
    else:
      self.shapes = news

  def forget(self) -> None:
    self.shapes = self.fix = None

  def tell(self, half: float) -> bool:
    if not self.send(f"{half:.2f}\n".encode()):
      return False
    self.knows = half
    return True


class MapRoads:
  def __init__(self, command: list[str] = COMMAND):
    self._command = command
    self._follower: FollowerProcess | None = None

  @property
  def shapes(self) -> Shapes | None:
    return self._follower.shapes if self._follower is not None else None

  @property
  def fix(self) -> Fix | None:
    return self._follower.fix if self._follower is not None else None

  @property
  def knows(self) -> float | None:
    """Half as wide as your road is, as far as it was told. None when it is new."""
    return self._follower.knows if self._follower is not None else None

  def run(self, on: bool) -> None:
    """Call it as often as you like. When the follower stops by itself, it is not started again before this was off."""
    if on and self._follower is None:
      self._follower = FollowerProcess(self._command)
    elif not on and self._follower is not None:
      self._follower.stop()
      self._follower = None

  def tell(self, half: float) -> bool:
    """Half as wide as your road is, as the camera sees it. Returns whether it got through."""
    return self._follower is not None and self._follower.tell(half)
