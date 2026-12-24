"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the comma four's status strip says about your speed: the speed limit sign, and why the car just slowed down.

Both only repeat what sunnypilot already worked out (see longitudinal_planner.py). Nothing here changes a speed, and the
notes stay away unless sunnypilot really has the speed: with its own gas and brake, or with the cruise buttons.
"""
from enum import Enum

from openpilot.common.constants import CV

WELL_OVER_MPH, WELL_OVER_KPH = 5, 10  # the sign never turns amber before this, however small your own offset is


class SpeedSign:
  """The number on the sign, in the units the driver reads."""

  def __init__(self):
    self.limit: int | None = None
    self.known_now = False  # False for a limit from a while ago: nothing says it still counts, and nothing says it changed
    self.over = False

  def update(self, limit: float, last_limit: float, offset: float, speed: float, is_metric: bool) -> None:
    """limit is 0 while there is none. offset is how far over the limit you told sunnypilot to go. All in m/s."""
    units = CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH
    self.known_now = limit > 0
    shown = limit if self.known_now else last_limit
    self.limit = round(shown * units) if shown > 0 else None
    if self.limit is None or not self.known_now:
      self.over = False
      return
    line = self.limit + max(round(offset * units), WELL_OVER_KPH if is_metric else WELL_OVER_MPH)
    self.over = round(speed * units) > line - (1 if self.over else 0)  # does not flicker at the line

  def clear(self) -> None:
    self.limit, self.known_now, self.over = None, False, False


class Why(Enum):
  CURVE = "curve"
  LIMIT = "limit"


class Slowdown:
  """Why sunnypilot is slowing down for something other than a car ahead, for as long as that is news."""
  NOTICEABLE = 1.0 * CV.MPH_TO_MS  # less than this is not slowing down
  AFTER = 0.4  # seconds it has to last
  AT_LEAST = 3.0  # seconds a note stays, so it can be read
  LIMIT_AT_MOST = 12.0

  def __init__(self):
    self.why: Why | None = None
    self.age = 0.0  # seconds this note has been up
    self._shown_since = 0.0
    self._curve_since: float | None = None
    self._limit_since: float | None = None
    self._last_limit: float | None = None

  def clear(self) -> None:
    self.__init__()

  def update(self, now: float, for_curve: bool, target: float, speed: float, set_speed: float, held_limit: float | None) -> None:
    """
    for_curve is whether a curve sets the speed right now, and target the speed it asks for. held_limit is the speed that
    speed limit assist holds, None while it holds none. All in m/s. Call clear() while sunnypilot does not have the speed.
    """
    # a curve: it has to ask for less than you are doing. Then it is the reason until the curve is over
    slower = target < min(speed, set_speed) - self.NOTICEABLE
    if not for_curve:
      self._curve_since = None
    elif self._curve_since is None and slower:
      self._curve_since = now
    curve = self._curve_since is not None and now - self._curve_since >= self.AFTER

    # a new, lower limit: until you are down to it
    if held_limit is not None:
      if self._last_limit is not None and held_limit < self._last_limit - self.NOTICEABLE and speed > held_limit + self.NOTICEABLE:
        self._limit_since = now
      elif self._last_limit is not None and held_limit > self._last_limit + self.NOTICEABLE:
        self._limit_since = None
      self._last_limit = held_limit
      if self._limit_since is not None and (speed <= held_limit + self.NOTICEABLE or now - self._limit_since > self.LIMIT_AT_MOST):
        self._limit_since = None
    else:
      self._limit_since = None

    wanted = Why.CURVE if curve else Why.LIMIT if self._limit_since is not None else None
    if wanted is not None and wanted != self.why:
      self.why, self._shown_since = wanted, now
    elif wanted is None and self.why is not None and now - self._shown_since >= self.AT_LEAST:
      self.why = None
    self.age = now - self._shown_since if self.why is not None else 0.0
