"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A color and an engage chime for each car, so you can tell at a glance and by ear which one the device thinks it is in.
It follows the car openpilot detected. A car that is not in here looks and sounds like stock.
"""
from dataclasses import dataclass

PARAM = "CarLooks"

Note = tuple[float, float, float]  # start in seconds, pitch in Hz, level


@dataclass(frozen=True)
class CarLook:
  accent: tuple[int, int, int]  # edge of the status strip. Never green, white, orange or red: those mean something there
  chime: tuple[Note, ...]


CAR_LOOKS = {
  # blue, and two bright notes going up
  "HONDA_CRV_6G": CarLook((84, 170, 255), ((0.0, 523.25, 0.8), (0.17, 783.99, 1.0))),
  # purple, and three low, warm ones
  "TOYOTA_COROLLA_TSS2": CarLook((178, 112, 255), ((0.0, 329.63, 0.9), (0.14, 415.30, 0.9), (0.28, 493.88, 1.0))),
}


def car_look(CP) -> CarLook | None:
  return CAR_LOOKS.get(CP.carFingerprint) if CP is not None else None
