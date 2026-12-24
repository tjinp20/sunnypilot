"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Waiting at a red light: how long you have been there, and the moment sunnypilot noticed that it is time to look up.

sunnypilot itself decides when the light turned green or the car ahead left (see e2e_alerts_helper.py), when the
GreenLightAlert and LeadDepartAlert settings are on. It then sends one alert with a chime and no words. This only tells
which of the two it was: a green light is only reported with no car ahead, a car that left only with one.
"""
from enum import StrEnum

EVENT = "e2eChime"
NOTICE_SECONDS = 5.0


class Notice(StrEnum):
  GREEN_LIGHT = "green light"
  CAR_MOVED = "car moved"


def is_notice(alert_type: str) -> bool:
  return alert_type.split("/", maxsplit=1)[0] == EVENT


def which_notice(car_ahead: bool) -> Notice:
  return Notice.CAR_MOVED if car_ahead else Notice.GREEN_LIGHT


class StopHelper:
  def __init__(self):
    self.stopped: float | None = None  # seconds you have been waiting, None while you are not
    self.notice: Notice | None = None  # what sunnypilot noticed, for as long as it is news and you are still there
    self.notice_age = 0.0  # seconds
    self._stopped_since = 0.0
    self._notice_since = 0.0
    self._alerted = False

  def update(self, now: float, waiting: bool, alert_type: str, car_ahead: bool) -> None:
    """Call this often. waiting is whether you stand still in a car that is in gear, with your own foot on the brake."""
    alerted, before = is_notice(alert_type), self._alerted
    self._alerted = alerted
    if not waiting:
      self.stopped = self.notice = None
      return

    if self.stopped is None:
      self._stopped_since = now
    self.stopped = now - self._stopped_since

    if alerted and not before:
      self.notice, self._notice_since = which_notice(car_ahead), now
    self.notice_age = now - self._notice_since
    if self.notice_age > NOTICE_SECONDS:
      self.notice = None
