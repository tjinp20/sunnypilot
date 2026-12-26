"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A sound of its own for a green light and for the car ahead leaving, in place of the one time warning tone sunnypilot plays
for both. Nothing else that uses that tone changes. They are as long as the tone they stand in for, and quiet mode mutes
them the same way.

A green light has nothing in front of you that moves, so it is the louder one. Both sound like wood, which nothing else
here does, and keep away from the notes of the warnings: 877 Hz (pay attention), 1046 and 1318 Hz (take over).
"""
import numpy as np

from openpilot.cereal import log
from openpilot.sunnypilot.selfdrive.ui.car_looks import Note
from openpilot.sunnypilot.selfdrive.ui.stop_helper import Notice, is_notice, which_notice

AudibleAlert = log.SelfdriveState.AudibleAlert

NOTES: dict[Notice, tuple[Note, ...]] = {
  Notice.GREEN_LIGHT: ((0.0, 587.33, 0.85), (0.09, 783.99, 0.85), (0.18, 987.77, 0.9), (0.27, 1174.66, 1.0)),  # a quick run up: go
  Notice.CAR_MOVED: ((0.0, 587.33, 1.0), (0.16, 587.33, 0.8)),  # two low knocks: look
}
RING_TIME = {Notice.GREEN_LIGHT: 0.13, Notice.CAR_MOVED: 0.075}  # seconds
# how high they peak next to the tone. A knock is over so soon that it has to peak higher to sound as loud
LEVEL = {Notice.GREEN_LIGHT: 2.13, Notice.CAR_MOVED: 1.9}
ATTACK_TIME = 0.006
WOOD = ((1.0, 1.0, 1), (3.9, 0.30, 5), (9.2, 0.06, 9))  # times the pitch, level, and how many times sooner it is gone
FADE_OUT = 0.08


def knocks(notes: tuple[Note, ...], ring: float, length: int, sample_rate: int) -> np.ndarray:
  """The notes as samples, like a stick on wood, with a peak of 1."""
  t = np.arange(length) / sample_rate
  out = np.zeros(length)
  for start, pitch, level in notes:
    s = np.maximum(t - start, 0)
    for times, much, sooner in WOOD:
      out += level * much * (1 - np.exp(-s / ATTACK_TIME)) * np.exp(-s * sooner / ring) * np.sin(2 * np.pi * pitch * times * s)
  out *= np.clip((length / sample_rate - t) / FADE_OUT, 0, 1)
  return (out / np.abs(out).max()).astype(np.float32)


class StopChimes:
  def __init__(self, stock: np.ndarray, sample_rate: int):
    self.sounds = {notice: knocks(notes, RING_TIME[notice], len(stock), sample_rate) for notice, notes in NOTES.items()}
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
    return self.sounds[current] * min(1.0, LEVEL[current] * float(np.abs(samples).max()))
