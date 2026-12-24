"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Adds up one drive while it happens, for the recap on the comma four when you park.

A drive runs from the first time openpilot starts until the ignition goes off. A restart of the driving processes in
between, which some settings ask for, is part of the same drive. Nothing is saved: the numbers live in the UI process
until the recap has been shown.
"""
from dataclasses import dataclass

from openpilot.cereal import log

AlertStatus = log.SelfdriveState.AlertStatus

MAX_STEP = 1.0  # seconds. After a longer gap than this nobody knows what happened in between
MOVING_SPEED = 0.5  # m/s
ALERT_GAP = 2.0  # seconds. The same alert coming back sooner than this is still the same one


@dataclass
class Drive:
  duration: float = 0.0  # seconds, standing still included
  distance: float = 0.0  # meters
  top_speed: float = 0.0  # m/s, as the car shows it
  moving: float = 0.0  # seconds
  steered: float = 0.0  # seconds of those with openpilot steering
  alerts: int = 0  # times it asked you for something

  @property
  def steered_share(self) -> float:
    return self.steered / self.moving if self.moving > 0 else 0.0


def asks_for_something(alert_type: str, alert_status: int) -> bool:
  """Orange and red alerts. The greeting at the start is orange on a development branch, and does not count."""
  return alert_status != AlertStatus.normal and not alert_type.startswith("startup")


class DriveTracker:
  def __init__(self):
    self._drive: Drive | None = None
    self._finished: Drive | None = None
    self._last_update: float | None = None
    self._last_alert = ""
    self._last_alert_time = float("-inf")

  def update(self, now: float, ignition: bool, started: bool, speed: float, shown_speed: float, steering: bool,
             alert_type: str = "", alert_status: int = AlertStatus.normal) -> None:
    """Call this often. speed is the car's real speed and shown_speed the one on its dashboard, both in m/s."""
    step = 0.0 if self._last_update is None else min(max(now - self._last_update, 0.0), MAX_STEP)
    self._last_update = now

    if not ignition:
      if self._drive is not None:
        self._finished, self._drive = self._drive, None
      return

    if self._drive is None:
      if not started:
        return
      self._drive = Drive()
      self._finished = None
      self._last_alert, self._last_alert_time = "", float("-inf")
      step = 0.0

    drive = self._drive
    drive.duration += step
    if not started:
      return

    drive.distance += max(speed, 0.0) * step
    drive.top_speed = max(drive.top_speed, shown_speed)
    if speed > MOVING_SPEED:
      drive.moving += step
      if steering:
        drive.steered += step

    if asks_for_something(alert_type, alert_status):
      if alert_type != self._last_alert or now - self._last_alert_time > ALERT_GAP:
        drive.alerts += 1
      self._last_alert, self._last_alert_time = alert_type, now

  def take_finished(self) -> Drive | None:
    """The drive that just ended, once."""
    drive, self._finished = self._finished, None
    return drive
