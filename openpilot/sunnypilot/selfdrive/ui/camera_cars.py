"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The cars ahead that the car's own camera follows, for the picture only.

The CR-V's radar tells the comma nothing, but its camera tells the radar about every car it sees, on a wire the comma listens to. Nobody wrote
down how. This was found by comparing recorded drives with the list that Honda itself makes for the dash, and it fits that within 2 m. It is
there whether Honda or sunnypilot has the gas and brakes.

Listening to that wire is left to another program, see camera_cars_reader.py. It only listens, and it only tells the screen.
"""
from openpilot.sunnypilot.selfdrive.ui.helper_process import HelperProcess, command_for

CARS = frozenset({"HONDA_CRV_6G"})  # the ones it was checked on
COMMAND = command_for("openpilot.sunnypilot.selfdrive.ui.camera_cars_reader")

WIRE = 1
PLACES = range(0x62, 0x82, 2)  # one message each
LONG = 64  # bytes
AHEAD_STEP, AHEAD_ZERO = 0.0565, 4170  # m, from the front of the car
SIDE_STEP, SIDE_ZERO = 0.01, 24576  # m to the left
SPEED_STEP, SPEED_ZERO = 0.1, 1536  # m/s faster than you

Seen = tuple[float, float, float]  # m ahead, m to the left, and m/s faster than you, like a point of a radar


def read(data: bytes) -> Seen | None:
  """One place of the list. None when it is empty."""
  if not data[4]:
    return None
  numbers = int.from_bytes(data[6:12], "little")
  ahead, side, speed = numbers & 0x1fff, numbers >> 16 & 0xffff, numbers >> 32 & 0xfff
  return (ahead - AHEAD_ZERO) * AHEAD_STEP, (side - SIDE_ZERO) * SIDE_STEP, (speed - SPEED_ZERO) * SPEED_STEP


class Rounds:
  """Puts the list together again. Its messages come in any order, and those of one round have the same count."""

  def __init__(self):
    self._rounds: dict[bytes, dict[int, Seen | None]] = {}

  def add(self, address: int, data: bytes) -> list[Seen] | None:
    """Returns the list once all of it is there."""
    if address not in PLACES or len(data) != LONG:
      return None
    count = data[2:4]
    places = self._rounds.setdefault(count, {})
    places[address] = read(data)
    if len(places) == len(PLACES):
      self._rounds.clear()
      return [seen for seen in places.values() if seen is not None]
    if len(self._rounds) > 2:  # one of the first never came
      del self._rounds[next(iter(self._rounds))]
    return None


class ListenerProcess(HelperProcess):
  """The other program, and the last it said."""
  NAME = "camera cars"
  LOSS = "the drawn road goes on without them"

  def __init__(self, command: list[str]):
    self.news: list[Seen] | None = None
    super().__init__(command)

  def hear(self, news: list[Seen]) -> None:
    self.news = news

  def forget(self) -> None:
    self.news = None


class CameraCars:
  def __init__(self, command: list[str] = COMMAND):
    self._command = command
    self._listener: ListenerProcess | None = None

  @property
  def on(self) -> bool:
    return self._listener is not None

  def run(self, on: bool) -> None:
    """Call it as often as you like. When the listener stops by itself, it is not started again before this was off."""
    if on and self._listener is None:
      self._listener = ListenerProcess(self._command)
    elif not on and self._listener is not None:
      self._listener.stop()
      self._listener = None

  def take(self) -> list[Seen] | None:
    """What it saw last. None when that is not new."""
    if self._listener is None:
      return None
    news, self._listener.news = self._listener.news, None
    return news
