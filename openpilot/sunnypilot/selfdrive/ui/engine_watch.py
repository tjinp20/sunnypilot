"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Whether a hybrid drives with its engine off, for the electric glow and the electric miles.

openpilot has no field for this, so the screen looks at the car's own messages by itself: a few times a second, only in the
cars listed here, and it never sends anything. Nothing that drives the car knows about it.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from openpilot.cereal import messaging
from openpilot.common.swaglog import cloudlog


@dataclass(frozen=True)
class EngineSpeed:
  """Where the car says how fast its engine turns: two bytes, the high one first."""
  address: int
  bus: int
  first_byte: int


ENGINE_SPEED = {
  # POWERTRAIN_DATA. Exactly 0 with the engine off. The one in ENGINE_DATA is always 0 in this car
  "HONDA_CRV_6G": EngineSpeed(0x17C, 0, 2),
}


def engine_speed(frames: Any, source: EngineSpeed) -> int | None:
  """In rpm, None when the car's message is not among these."""
  for frame in frames:
    if frame.address == source.address and frame.src == source.bus and len(frame.dat) >= source.first_byte + 2:
      return int.from_bytes(frame.dat[source.first_byte:source.first_byte + 2], "big")
  return None


class EngineWatch:
  LOOK_EVERY = 0.1  # seconds
  SURE_AFTER = 3  # looks in a row
  GONE_AFTER = 1.0  # seconds without the car's message

  def __init__(self, connect: Callable[[], Any] = lambda: messaging.sub_sock("can", conflate=True)):
    self._connect = connect
    self._socket: Any = None
    self._broken = False
    self.start_drive()

  def start_drive(self) -> None:
    self.off: bool | None = None  # None while it is not known, and in a car without an electric mode
    self._hybrid = False  # the same platform can come without one. Its engine may stop at a light, but never on the move
    self._last_look = self._last_seen = float("-inf")
    self._next: bool | None = None
    self._looks = 0

  def update(self, now: float, car: str, moving: bool) -> None:
    """car is the platform openpilot detected, empty while it is not known or when nobody wants to know this."""
    source = ENGINE_SPEED.get(car)
    if source is None or self._broken:
      self.off = None
      return
    if now - self._last_look < self.LOOK_EVERY:
      return
    self._last_look = now
    speed = self._read(source)
    if speed is None:
      if now - self._last_seen > self.GONE_AFTER:
        self.off, self._next = None, None
      return

    self._last_seen, off = now, speed == 0
    if off != self._next:
      self._next, self._looks = off, 0
    self._looks += 1
    if self._looks >= self.SURE_AFTER:
      self._hybrid = self._hybrid or (off and moving)
      self.off = off if self._hybrid else None

  def _read(self, source: EngineSpeed) -> int | None:
    try:
      if self._socket is None:
        self._socket = self._connect()
      message = messaging.recv_one_or_none(self._socket)
      return engine_speed(message.can, source) if message is not None else None
    except Exception:  # a light on the strip is no reason to lose the driving screen
      cloudlog.exception("engine watch: could not read the car's messages")
      self._broken = True
      return None
