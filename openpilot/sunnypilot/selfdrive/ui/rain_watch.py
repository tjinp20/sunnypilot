"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Whether it rains, from how the wipers run, for the drawn road.

openpilot has no field for this either, so like engine_watch.py the screen looks at the car's own messages by itself: a few times a
second, only in the cars listed here, and it never sends anything. Nothing that drives the car knows about it.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openpilot.cereal import messaging
from openpilot.common.swaglog import cloudlog


@dataclass(frozen=True)
class TwoBits:
  """Where in the car's messages a number from 0 to 3 is."""
  address: int
  byte: int
  shift: int

  def read(self, dat: bytes) -> int | None:
    return dat[self.byte] >> self.shift & 3 if len(dat) > self.byte else None


@dataclass(frozen=True)
class Wipers:
  bus: int
  stalk: TwoBits  # 0 off, 1 now and then, 2 slow, 3 fast
  motor: TwoBits  # 0 while they rest, 1 while they move, 2 while they move fast


WIPERS = {
  # STALK_STATUS and STALK_STATUS_2, ten times a second. On "now and then" the motor runs for 2 seconds in every 11
  "HONDA_CRV_6G": Wipers(0, TwoBits(884, 6, 4), TwoBits(891, 2, 0)),
}


def read_wipers(frames: Any, wipers: Wipers) -> tuple[int | None, int | None]:
  """The stalk and the motor, None for what is not among these."""
  stalk = motor = None
  for frame in frames:
    if frame.src == wipers.bus:
      if frame.address == wipers.stalk.address:
        stalk = wipers.stalk.read(frame.dat)
      elif frame.address == wipers.motor.address:
        motor = wipers.motor.read(frame.dat)
  return stalk, motor


class RainWatch:
  LOOKS = (0.05, 0.07, 0.09, 0.11, 0.13)  # seconds from one look to the next. Uneven, or it could miss the same messages every time
  NON_STOP = 8.0  # seconds. Cleaning the glass takes less than that
  AGAIN = (5.0, 45.0)  # seconds from one wipe to the next one that make it rain
  STOPS_AFTER, OFF_AFTER = 45.0, 4.0  # seconds without a wipe, and with the stalk turned off
  AMOUNT = {1: 0.45, 2: 0.75, 3: 1.0}

  def __init__(self, connect: Callable[[], Any] = lambda: messaging.sub_sock("can", conflate=True)):
    self._connect = connect
    self._socket: Any = None
    self._broken = False
    self.start_drive()

  def start_drive(self) -> None:
    self.amount = 0.0  # up to 1 in heavy rain
    self._next_look, self._looks = float("-inf"), 0
    self._stalk = 0
    self._resting = True
    self._began = self._moved = float("-inf")  # the last wipe

  def update(self, now: float, car: str) -> None:
    """car is the platform openpilot detected, empty while it is not known or when nobody wants to know this."""
    wipers = WIPERS.get(car)
    if wipers is None or self._broken:
      self.amount = 0.0
      return
    if now < self._next_look:
      return
    self._looks += 1
    self._next_look = now + self.LOOKS[self._looks % len(self.LOOKS)]
    stalk, motor = self._read(wipers)
    if stalk is not None:
      self._stalk = stalk

    raining = self.amount > 0
    if motor == 0:
      self._resting = True
    elif motor is not None:
      if self._resting:
        raining = raining or self.AGAIN[0] <= now - self._began <= self.AGAIN[1]
        self._resting, self._began = False, now
      raining = raining or now - self._began >= self.NON_STOP
      self._moved = now
    if now - self._moved > (self.STOPS_AFTER if self._stalk else self.OFF_AFTER):
      raining = False
    self.amount = self.AMOUNT.get(self._stalk, self.amount or self.AMOUNT[1]) if raining else 0.0

  def _read(self, wipers: Wipers) -> tuple[int | None, int | None]:
    try:
      if self._socket is None:
        self._socket = self._connect()
      message = messaging.recv_one_or_none(self._socket)
      return read_wipers(message.can, wipers) if message is not None else (None, None)
    except Exception:  # rain on the drawn road is no reason to lose the driving screen
      cloudlog.exception("rain watch: could not read the car's messages")
      self._broken = True
      return None, None
