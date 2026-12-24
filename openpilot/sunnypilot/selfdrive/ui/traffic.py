"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Tells stop and go traffic on a fast road from everything else that is slow, and how long you have been in it.

A traffic jam is: you were going fast, then crawl for minutes with a car ahead most of the time. A red light at the end
of an off ramp looks the same for the first minute, so it takes a while before this says anything. On a road with a low
speed limit it says nothing at all.
"""
from openpilot.common.constants import CV

FAST, FAST_WITHIN = 45 * CV.MPH_TO_MS, 180.0  # what you were doing at most this many seconds before it
SLOW = 25 * CV.MPH_TO_MS  # it starts below this
MOVING_AGAIN, MOVING_AGAIN_FOR = 35 * CV.MPH_TO_MS, 8.0  # and it is over after this many seconds above that
CRAWL, CRAWL_NO_LIMIT = 15 * CV.MPH_TO_MS, 10 * CV.MPH_TO_MS  # average. Stricter when the speed limit is not known
STREET_LIMIT, STREET_FOR = 45 * CV.MPH_TO_MS, 20.0  # a lower limit for this many seconds is a street, with lights to wait at
CERTAIN_AFTER, GIVE_UP_AFTER = 120.0, 600.0  # seconds
CAR_AHEAD_SHARE = 0.6
LEAST_MOVED = 60.0  # meters. Without that you are parked, or it is a closed road
CLEAR_NOTE_SECONDS = 5.0


class TrafficWatch:
  def __init__(self):
    self.total = 0.0  # seconds in traffic on this drive
    self.cleared: float | None = None  # how many seconds the one that just ended took, while that is news
    self._since_fast = float("inf")
    self._fast_for = self._street_for = 0.0
    self._cleared_at = 0.0
    self._reset()

  def _reset(self) -> None:
    self._certain = False
    self._crawled: float | None = None  # seconds since it began, None while it has not
    self._moved = self._behind_a_car = 0.0

  @property
  def seconds(self) -> float | None:
    """How long you have been in traffic, None when you are not."""
    return self._crawled if self._certain else None

  def update(self, now: float, step: float, speed: float, car_ahead: bool, limit: float) -> None:
    """Call this often while driving. step is the time since the last call. limit is the speed limit, 0 when not known. In m/s."""
    if self.cleared is not None and now - self._cleared_at > CLEAR_NOTE_SECONDS:
      self.cleared = None
    self._fast_for = self._fast_for + step if speed >= MOVING_AGAIN else 0.0
    self._since_fast = 0.0 if speed >= FAST else self._since_fast + step

    self._street_for = self._street_for + step if 0 < limit < STREET_LIMIT else 0.0

    if self._street_for >= STREET_FOR:  # off the highway. One sign read wrong is not enough for that
      self._reset()
      self._since_fast = float("inf")
    elif self._crawled is None:
      if self._since_fast < FAST_WITHIN and speed < SLOW:
        self._crawled = 0.0
    elif self._fast_for >= MOVING_AGAIN_FOR:
      if self._certain:
        self.total -= MOVING_AGAIN_FOR  # that was not traffic any more
        self.cleared, self._cleared_at = self._crawled - MOVING_AGAIN_FOR, now
        self._since_fast = 0.0  # the next one can begin before you are all the way up to speed
      self._reset()
    else:
      self._crawled += step
      self._moved += speed * step
      self._behind_a_car += step if car_ahead else 0.0
      if self._certain:
        self.total += step
      elif self._crawled >= GIVE_UP_AFTER:  # slow for another reason
        self._reset()
        self._since_fast = float("inf")
      elif self._crawled >= CERTAIN_AFTER and self._looks_like_traffic(limit > 0):
        self._certain, self.cleared = True, None
        self.total += self._crawled

  def _looks_like_traffic(self, limit_known: bool) -> bool:
    assert self._crawled is not None
    return (LEAST_MOVED < self._moved < self._crawled * (CRAWL if limit_known else CRAWL_NO_LIMIT) and
            self._behind_a_car > CAR_AHEAD_SHARE * self._crawled)
