"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Reads the maps that are downloaded for mapd: one file for each quarter of a degree, with every road in it and a bit around it.
"""
import math
import os

import capnp
import numpy as np

from openpilot.common.hardware.hw import Paths
from openpilot.sunnypilot.selfdrive.ui.road_map import Way

SQUARE, FOLDER = 0.25, 2  # degrees
METERS = 111320.0  # in a degree of latitude
WORDS = 2 ** 40  # the reader stops after this many, which is there for files from strangers

offline = capnp.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "offline_map.capnp"))


def path_of(latitude: float, longitude: float) -> str:
  """The file this place is in."""
  south, west = (math.floor(x / SQUARE) * SQUARE for x in (latitude, longitude))
  folder = [str(math.floor(x / FOLDER) * FOLDER) for x in (latitude, longitude)]
  return os.path.join(Paths.mapd_root(), "offline", *folder, f"{south:.6f}_{west:.6f}_{south + SQUARE:.6f}_{west + SQUARE:.6f}")


class Square:
  """One of the files. Its roads come in meters from the middle of it."""

  def __init__(self, path: str):
    with open(path, "rb") as f:
      data = f.read()
    self._ways = self._read(data)
    self._bounds = np.array([(way.minLat, way.minLon, way.maxLat, way.maxLon) for way in self._ways]).reshape(-1, 4)
    south, west, north, east = (float(x) for x in os.path.basename(path).split("_"))
    self._middle = (south + north) / 2, (west + east) / 2
    self._scale = METERS, METERS * math.cos(math.radians(self._middle[0]))
    self._reach = (east - west) / 2 * self._scale[1], (north - south) / 2 * self._scale[0]

  def _read(self, data: bytes):
    try:
      self._message = offline.Offline.from_bytes_packed(data, traversal_limit_in_words=WORDS)  # it has to stay as long as its ways are used
      return self._message.ways
    except capnp.KjException as e:
      raise ValueError("this is not a map") from e

  def meters(self, latitude, longitude) -> np.ndarray:
    """East and north of the middle, for one place or for many."""
    return np.stack([(np.asarray(longitude) - self._middle[1]) * self._scale[1], (np.asarray(latitude) - self._middle[0]) * self._scale[0]], -1)

  def degrees(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return self._middle[0] + points[..., 1] / self._scale[0], self._middle[1] + points[..., 0] / self._scale[1]

  def holds(self, point: np.ndarray, spare: float = 0.0) -> bool:
    """Whether every road at this point is in the file. The files go a bit further than their edges, so with some to spare still most of them."""
    return abs(point[0]) <= self._reach[0] + spare and abs(point[1]) <= self._reach[1] + spare

  def ways_near(self, latitude: float, longitude: float, reach: float) -> list[Way]:
    """Every road that comes within reach, in meters."""
    down, across = reach / self._scale[0], reach / self._scale[1]
    south, west, north, east = self._bounds.T
    near = (north > latitude - down) & (south < latitude + down) & (east > longitude - across) & (west < longitude + across)
    ways = []
    for number in np.flatnonzero(near).tolist():
      way = self._ways[number]
      places = np.array([(node.latitude, node.longitude) for node in way.nodes]).reshape(-1, 2)
      points = self.meters(places[:, 0], places[:, 1])
      points = points[np.concatenate([[True], np.abs(np.diff(points, axis=0)).max(1, initial=0) > 0.01])[:len(points)]]
      if len(points) > 1 and np.isfinite(points).all():
        ways.append(Way(points, int(way.lanes), bool(way.oneWay), number))
    return ways
