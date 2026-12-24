"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Two soft chimes for a green light and for the car ahead leaving, in place of the one time warning tone sunnypilot plays
for both. Nothing else that uses that tone changes. They are as long and as loud as the tone they stand in for, the
gentle one included, and quiet mode mutes them the same way.
"""
import numpy as np

from openpilot.cereal import log
from openpilot.sunnypilot.selfdrive.ui.car_chimes import chime
from openpilot.sunnypilot.selfdrive.ui.car_looks import Note
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice, is_notice, which_notice

AudibleAlert = log.SelfdriveState.AudibleAlert

NOTES: dict[Notice, tuple[Note, ...]] = {
  Notice.GREEN_LIGHT: ((0.0, 659.25, 0.8), (0.15, 880.0, 1.0)),  # going up: go
  Notice.CAR_MOVED: ((0.0, 880.0, 0.9), (0.20, 880.0, 0.9)),  # the same note twice: look
}


class StopChimes:
  def __init__(self, stock: np.ndarray, sample_rate: int):
    self.sounds = {notice: chime(notes, len(stock), sample_rate) for notice, notes in NOTES.items()}
    self.current: Notice | None = None
    self._alerted = False

  def update(self, alert_type: str, alert: int, car_ahead: bool) -> None:
    """Which one the current alert is about. It is decided once when the alert comes up, and kept until the tone is needed for something else."""
    alerted = is_notice(alert_type)
    if alerted and not self._alerted:
      self.current = which_notice(car_ahead)
    elif not alerted and alert == AudibleAlert.prompt:
      self.current = None
    self._alerted = alerted

  def pick(self, alert: int, samples: np.ndarray) -> np.ndarray:
    """The samples to play for an alert, given the ones that would play without this."""
    current = self.current
    if alert != AudibleAlert.prompt or current is None or len(self.sounds[current]) != len(samples):
      return samples
    return self.sounds[current] * np.abs(samples).max()
