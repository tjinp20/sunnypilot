"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Where you live, for the house that welcomes you when you park there.

You set it yourself, parked in front of it. It is one param that stays on the device: it is not copied into the driving logs, not
part of the sunnylink backup, and sunnylink cannot read it (see LOCAL_PARAMS in params_guard.py). It is never logged either.
"""
import math
from typing import Any

from openpilot.sunnypilot.selfdrive.ui.route_line import POOR_ACCURACY, Place, meters_between

PARAM = "HomePlace"
HOME_METERS = 150.0  # this close to it is home, so a parking spot down the street counts too
BLIND_METERS = 100.0  # GPS is gone in a garage. This far after the last fix it still says where you are
FRESH_SECONDS = 5.0  # to save a place as home the fix has to be from right now
DECIMALS = 4  # of a degree, about 11 meters


def usable(latitude: Any, longitude: Any) -> bool:
  if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) for value in (latitude, longitude)):
    return False
  return -90 <= latitude <= 90 and -180 <= longitude <= 180 and not (latitude == 0 and longitude == 0)


def load_home(data: Any) -> Place | None:
  if not isinstance(data, dict) or not usable(data.get("latitude"), data.get("longitude")):
    return None
  return float(data["latitude"]), float(data["longitude"])


def dump_home(home: Place) -> dict[str, float]:
  return {"latitude": round(home[0], DECIMALS), "longitude": round(home[1], DECIMALS)}


class Whereabouts:
  """The last good GPS fix of this drive, in memory only."""

  def __init__(self):
    self.forget()

  def forget(self) -> None:
    self._place: Place | None = None
    self._time = self._driven = 0.0

  def add(self, now: float, driven: float, latitude: float, longitude: float, accuracy: float) -> None:
    """driven is how long the drive is so far, in meters."""
    if accuracy <= POOR_ACCURACY and usable(latitude, longitude):
      self._place, self._time, self._driven = (latitude, longitude), now, driven

  def right_now(self, now: float) -> Place | None:
    return self._place if self._place is not None and 0 <= now - self._time <= FRESH_SECONDS else None

  def at(self, home: Place | None, driven: float) -> bool:
    """Whether a drive this long ended at home."""
    return home is not None and self._place is not None and 0 <= driven - self._driven <= BLIND_METERS and \
      meters_between(self._place, home) <= HOME_METERS
