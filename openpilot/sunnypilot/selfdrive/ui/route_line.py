"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The line of one drive, for the picture you get when you park.

It is only ever in memory: while you drive, and until the picture has been shown. It is not written to a param, a file or
a log. The picture has no map, no street and no north: the line is turned until it lies flat.
"""
import math

import numpy as np

Place = tuple[float, float]  # latitude and longitude

METERS_PER_DEGREE = 111_195.0
FIRST_SPACING = 15.0  # meters between two points
MOST_POINTS = 600
FASTEST, SLACK = 70.0, 60.0  # m/s and meters. A fix further off than this allows is a wrong one
POOR_ACCURACY = 40.0  # meters

LEAST_POINTS = 12
LEAST_SIZE = 250.0  # meters across


def meters_between(a: Place, b: Place) -> float:
  north = (b[0] - a[0]) * METERS_PER_DEGREE
  east = (b[1] - a[1]) * METERS_PER_DEGREE * math.cos(math.radians(a[0]))
  return math.hypot(north, east)


class RouteRecorder:
  """Adds places to a list, further apart the longer the drive gets."""

  def __init__(self, places: list[Place]):
    self._places = places
    self._spacing = FIRST_SPACING
    self._last_time = 0.0

  def add(self, now: float, latitude: float, longitude: float, accuracy: float = 0.0) -> None:
    if accuracy > POOR_ACCURACY or not (math.isfinite(latitude) and math.isfinite(longitude)) or (latitude == 0.0 and longitude == 0.0):
      return
    place = (latitude, longitude)
    if self._places:
      gone = meters_between(self._places[-1], place)
      if gone < self._spacing or gone > FASTEST * (now - self._last_time) + SLACK:
        return
    self._places.append(place)
    self._last_time = now
    if len(self._places) >= MOST_POINTS:
      self._places[:] = self._places[::2]
      self._spacing *= 2


def flat_line(places: list[Place], points: int) -> np.ndarray | None:
  """
  The drive as this many evenly spaced points in meters, x to the right and y down, longest side lying flat and starting
  on the left. None when there is too little of it to make a picture.
  """
  if len(places) < LEAST_POINTS:
    return None
  spots = np.array(places)
  middle = spots.mean(axis=0)
  line = (spots - middle)[:, ::-1] * METERS_PER_DEGREE * (math.cos(math.radians(middle[0])), -1.0)
  if np.ptp(line, axis=0).max() < LEAST_SIZE:
    return None

  _, axes = np.linalg.eigh(np.cov(line.T))
  long_side = axes[:, 1]
  if (line[-1] - line[0]) @ long_side < 0:
    long_side = -long_side
  line = line @ np.stack([long_side, (-long_side[1], long_side[0])], axis=1)  # turned, not mirrored

  at = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
  even = np.stack([np.interp(np.linspace(0, at[-1], points), at, line[:, i]) for i in (0, 1)], axis=1)
  kernel = np.array([1, 2, 3, 2, 1]) / 9  # rounds off the last bit of GPS noise
  soft = np.stack([np.convolve(np.pad(even[:, i], 2, mode="edge"), kernel, mode="valid") for i in (0, 1)], axis=1)
  return soft
