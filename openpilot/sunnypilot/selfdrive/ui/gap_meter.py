"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

How many seconds you are behind the car ahead, for a line on the road behind it. The seconds show only while that is
less than 1.8: with nothing to say there is only the line. Cruise likes to sit right around two, and with two as the
cutoff the number would come up twice as often.

It repeats what the camera or the radar measured. It is not a warning, it makes no sound, and nothing reads it to drive.
"""
from openpilot.common.constants import CV

CLOSE, VERY_CLOSE = 1.8, 1.0  # seconds
COMFORTABLE_AGAIN = 2.0  # a little more than close, so it does not come and go at the line
FAR = 4.5  # seconds. From here on the car ahead is not the one you are following
FAST_ENOUGH, TOO_SLOW = 20 * CV.MPH_TO_MS, 15 * CV.MPH_TO_MS  # in slow traffic seconds say nothing
LOST_AFTER = 0.5  # seconds. The camera can lose a car for a moment
READ_SECONDS = 1.5  # the number stays at least this long
FADE_SECONDS = 0.25
SMOOTHING = 0.2  # seconds, like the stock line behind the car ahead
OTHER_CAR_SIDE, OTHER_CAR_AHEAD = 3.0, 0.45  # meters, and seconds of gap: a jump like this is another car


class GapMeter:
  def __init__(self):
    self.clear()

  def clear(self) -> None:
    self.ahead = self.side = 0.0  # where the car ahead is, in meters
    self.gap: float | None = None  # seconds
    self.shown = 0.0  # the same in tenths, for reading: it does not flip back and forth between two of them
    self.line = self.number = 0.0  # how much of each there is to see, 0 to 1
    self._lost_for = float("inf")
    self._close_for: float | None = None
    self._moving = False

  def update(self, dt: float, lead: tuple[float, float] | None, speed: float) -> None:
    """lead is how far the car is ahead of your bumper and how far to the left of your middle, in meters. speed in m/s."""
    self._moving = speed > (TOO_SLOW if self._moving else FAST_ENOUGH)
    self._lost_for = 0.0 if lead is not None else self._lost_for + dt
    if lead is not None and self._moving:
      self._measure(dt, *lead, lead[0] / speed)

    following = self._moving and self._lost_for < LOST_AFTER and self.gap is not None and self.gap < FAR
    if not following or self.gap is None:
      self._close_for = None
    elif self._close_for is not None:
      self._close_for += dt
      if self.gap > COMFORTABLE_AGAIN and self._close_for > READ_SECONDS:
        self._close_for = None
    elif self.gap < CLOSE:
      self._close_for = 0.0

    step = dt / FADE_SECONDS
    self.line = min(max(self.line + (step if following else -step), 0.0), 1.0)
    self.number = min(max(self.number + (step if self._close_for is not None else -step), 0.0), 1.0)
    if self.line == 0.0:
      self.gap = None

  def _measure(self, dt: float, ahead: float, side: float, gap: float) -> None:
    if self.gap is None or abs(side - self.side) > OTHER_CAR_SIDE or abs(gap - self.gap) > OTHER_CAR_AHEAD:
      self.ahead, self.side, self.gap = ahead, side, gap  # go to it at once instead of sliding over
    else:
      part = dt / (SMOOTHING + dt)
      self.ahead += part * (ahead - self.ahead)
      self.side += part * (side - self.side)
      self.gap += part * (gap - self.gap)
    if abs(self.gap - self.shown) > 0.08:
      self.shown = round(self.gap, 1)
