"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Where the sun and the moon are, and what time and day it is, from the clock and the last place the device was.
The device keeps no time zone, so local time comes from the longitude.
"""
import datetime
import json
import math

NEW_MOON = datetime.datetime(2000, 1, 6, 18, 14, tzinfo=datetime.UTC)
MONTH_DAYS = 29.530588853  # from one new moon to the next

DARKENS_FROM, DARK_BELOW = 0.0, -8.0  # degrees: from sunset until about the end of dusk


def last_position(position: str | None) -> tuple[float, float] | None:
  """Latitude and longitude from the LastGPSPositionFused param, None when there is no usable position."""
  try:
    data = json.loads(position) if position else None
    latitude, longitude = float(data["latitude"]), float(data["longitude"])
  except (TypeError, ValueError, KeyError):
    return None
  if latitude == 0.0 and longitude == 0.0:  # never had a fix
    return None
  if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
    return None
  return latitude, longitude


def local_time(now_utc: datetime.datetime, longitude: float | None) -> datetime.datetime | None:
  """
  The time where the device is, from the nominal time zone of its longitude.
  Daylight saving and zone borders can put this an hour off, which a greeting or a day of the week can live with.
  """
  if longitude is None or not -180.0 <= longitude <= 180.0:
    return None
  return now_utc + datetime.timedelta(hours=round(longitude / 15))


def local_hour(now_utc: datetime.datetime, longitude: float | None) -> float | None:
  local = local_time(now_utc, longitude)
  return local.hour + local.minute / 60 if local is not None else None


def sun_height(now_utc: datetime.datetime, latitude: float, longitude: float) -> tuple[float, bool]:
  """How many degrees the sun is above the horizon, and whether it is still climbing. Good to about a degree."""
  day = now_utc.timetuple().tm_yday
  tilt = math.radians(-23.44 * math.cos(2 * math.pi * (day + 10) / 365))
  b = 2 * math.pi * (day - 81) / 364
  clock_error = (9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)) / 60  # hours the sun runs ahead of the clock
  solar_hour = (now_utc.hour + now_utc.minute / 60 + longitude / 15 + clock_error) % 24
  angle, lat = math.radians(15 * (solar_hour - 12)), math.radians(latitude)
  height = math.asin(math.sin(lat) * math.sin(tilt) + math.cos(lat) * math.cos(tilt) * math.cos(angle))
  return math.degrees(height), solar_hour < 12


def darkness(now_utc: datetime.datetime | None, position: tuple[float, float] | None) -> float:
  """0 by day, 1 at night, in between at dusk and dawn. Day when the time or the place is not known."""
  if now_utc is None or position is None:
    return 0.0
  return darkness_at(sun_height(now_utc, *position)[0])


def darkness_at(height: float) -> float:
  """height is that of the sun, in degrees."""
  t = max(0.0, min(1.0, (DARKENS_FROM - height) / (DARKENS_FROM - DARK_BELOW)))
  return t * t * (3 - 2 * t)


def moon_phase(now_utc: datetime.datetime) -> float:
  """0 is a new moon, 0.25 the first quarter, 0.5 full. Good to about half a day."""
  return (now_utc - NEW_MOON).total_seconds() / 86400 / MONTH_DAYS % 1.0
