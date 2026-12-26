"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The roads around you on the map, for the drawn road.

Reading the map and working out the shapes takes too long for the screen, so map_follower.py does it, a program of its own that only the
screen knows about. It is not one of the manager's processes on purpose: when one of those stops, sunnypilot can not be turned on, and
this is only a picture. If it stops, or if there is no map, the drawn road looks as it does without it.
"""
import pickle
import subprocess
import sys
import threading
from dataclasses import dataclass

from openpilot.common.basedir import BASEDIR
from openpilot.common.hardware import COMMA_HARDWARE
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.road_shapes import Shapes

# on the slow cores, behind everything else that runs there
COMMAND = [*(["taskset", "-c", "0-3", "nice", "-n", "10"] if COMMA_HARDWARE else []), sys.executable, "-m", "openpilot.sunnypilot.selfdrive.ui.map_follower"]


@dataclass(frozen=True)
class Fix:
  """Where you are on the shapes."""
  time: float  # seconds, time.monotonic()
  number: int  # of the shapes
  along: float  # m along your road
  clear: bool  # False when it is not sure which road you are on, for example in a turn


class FollowerProcess:
  """The other program, from its start to its end, and the last it said."""

  def __init__(self, command: list[str]):
    self.shapes: Shapes | None = None
    self.fix: Fix | None = None
    self.knows: float | None = None  # what it was told last
    self._process: subprocess.Popen | None = None
    self._over = False
    threading.Thread(target=self._listen, args=(command,), daemon=True).start()

  def tell(self, half: float) -> bool:
    if self._process is None or self._process.stdin is None:
      return False
    try:
      self._process.stdin.write(f"{half:.2f}\n".encode())
      self._process.stdin.flush()
    except (OSError, ValueError):  # it has stopped
      return False
    self.knows = half
    return True

  def stop(self) -> None:
    """It stops when nobody talks to it any more, so it does too when the screen itself stops."""
    self._over = True
    if self._process is not None and self._process.stdin is not None:
      try:
        self._process.stdin.close()
      except OSError:
        pass

  def _listen(self, command: list[str]) -> None:
    reason = "it stopped"
    try:
      with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=BASEDIR) as process:
        assert process.stdout is not None
        self._process = process
        while not self._over:
          news = pickle.load(process.stdout)
          if isinstance(news, Fix):
            self.fix = news
          else:
            self.shapes = news
    except EOFError:
      pass
    except Exception as e:
      reason = type(e).__name__
    self.shapes = self.fix = None
    if not self._over:
      cloudlog.warning(f"map roads: the drawn road goes on without them, {reason}")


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
