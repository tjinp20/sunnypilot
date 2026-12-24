"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The engage chime of the car you are in, in place of the stock one. Every other sound is left alone.

The chimes are worked out here instead of loaded, so there is no sound file that can go missing. They are exactly as long
and as loud as the stock chime they stand in for, the gentle one included, and quiet mode mutes them the same way.
"""
import numpy as np

from opendbc.car.structs import car
from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.car_looks import CAR_LOOKS, PARAM, Note

AudibleAlert = log.SelfdriveState.AudibleAlert

ATTACK_TIME = 0.022  # seconds, each note fades in softly
RING_TIME = 0.20  # and rings out
OVERTONE = 0.16
FADE_OUT = 0.08


def chime(notes: tuple[Note, ...], length: int, sample_rate: int) -> np.ndarray:
  """The notes as samples, with a peak of 1."""
  t = np.arange(length) / sample_rate
  out = np.zeros(length)
  for start, pitch, level in notes:
    s = np.maximum(t - start, 0)
    shape = (1 - np.exp(-s / ATTACK_TIME)) * np.exp(-s / RING_TIME)
    out += level * shape * (np.sin(2 * np.pi * pitch * s) + OVERTONE * np.sin(4 * np.pi * pitch * s))
  out *= np.clip((length / sample_rate - t) / FADE_OUT, 0, 1)
  return (out / np.abs(out).max()).astype(np.float32)


class CarChimes:
  def __init__(self, stock_engage: np.ndarray, sample_rate: int):
    self.params = Params()
    self.sounds = {car_name: chime(look.chime, len(stock_engage), sample_rate) for car_name, look in CAR_LOOKS.items()}
    self._car_params: bytes | None = None
    self._fingerprint = ""
    self.current: np.ndarray | None = None
    self._frame = 0
    self._read()

  def _read(self) -> None:
    """Whatever goes wrong in here, the stock chime plays. The warnings come from the same process."""
    try:
      car_params = self.params.get("CarParamsPersistent")
      if car_params != self._car_params:
        self._car_params = car_params
        self._fingerprint = messaging.log_from_bytes(car_params, car.CarParams).carFingerprint if car_params else ""
      enabled = bool(self.params.get(PARAM, return_default=True))
      self.current = self.sounds.get(self._fingerprint) if enabled else None
    except Exception:
      cloudlog.exception("car chimes: using the stock one")
      self.current = None

  def load_param(self) -> None:
    self._frame += 1
    if self._frame % 50 == 0:  # 2.5 seconds
      self._read()

  def pick(self, alert: int, samples: np.ndarray) -> np.ndarray:
    """The samples to play for an alert, given the ones that would play without this."""
    current = self.current
    if alert != AudibleAlert.engage or current is None or len(current) != len(samples):
      return samples
    return current * np.abs(samples).max()
