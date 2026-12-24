#!/usr/bin/env python3
"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Makes selfdrive/ui/states_outline.bin out of the Census Bureau's cartographic boundary file, which is in the public domain:

  https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_500k.zip
  python openpilot/sunnypilot/tools/states_outline.py cb_2023_us_state_500k.zip
"""
import itertools
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.selfdrive.ui.states import OUTLINE_PATH, STATES, Outlines, pack_outlines

TOLERANCE = 0.0014  # degrees, about 150 meters
LEAST_AREA = 2e-4  # square degrees, about 2 square kilometers. Smaller islands are left out
POLYGON = 5


def codes(dbf: bytes) -> list[str]:
  """The two letters of each record."""
  count, header, size = struct.unpack("<IHH", dbf[4:12])
  at, start = 32, 1
  while dbf[at] != 0x0D:
    name, length = dbf[at:at + 11].split(b"\0")[0], dbf[at + 16]
    if name == b"STUSPS":
      return [dbf[header + i * size + start:header + i * size + start + length].decode().strip() for i in range(count)]
    start += length
    at += 32
  raise ValueError("no STUSPS column")


def shapes(shp: bytes) -> list[list[np.ndarray]]:
  """The rings of each record, as longitude and latitude."""
  out, at = [], 100
  while at < len(shp):
    length = 2 * struct.unpack(">i", shp[at + 4:at + 8])[0]
    record = shp[at + 8:at + 8 + length]
    kind, parts, points = *struct.unpack("<i", record[:4]), *struct.unpack("<ii", record[36:44])
    if kind != POLYGON:
      raise ValueError(f"a shape of kind {kind}")
    begins = [*struct.unpack(f"<{parts}i", record[44:44 + 4 * parts]), points]
    places = np.frombuffer(record, "<f8", 2 * points, 44 + 4 * parts).reshape(-1, 2)
    out.append([places[a:b] for a, b in itertools.pairwise(begins)])
    at += 8 + length
  return out


def area(ring: np.ndarray) -> float:
  x, y = ring[:, 0], ring[:, 1]
  return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2


def simplify(ring: np.ndarray, tolerance: float) -> np.ndarray:
  """Douglas and Peucker's way: only the points that are further than this from a straight line stay."""
  flat = ring * (np.cos(np.radians(ring[:, 1].mean())), 1.0)
  keep = np.zeros(len(ring), bool)
  far = int(np.argmax(np.hypot(*(flat - flat[0]).T)))
  keep[[0, far, len(ring) - 1]] = True
  todo = [(0, far), (far, len(ring) - 1)]
  while todo:
    a, b = todo.pop()
    if b - a < 2:
      continue
    along, off = flat[b] - flat[a], flat[a + 1:b] - flat[a]
    share = np.clip(off @ along / max(float(along @ along), 1e-18), 0, 1)
    away = np.hypot(*(off - share[:, None] * along).T)
    if away.max() > tolerance:
      middle = a + 1 + int(np.argmax(away))
      keep[middle] = True
      todo += [(a, middle), (middle, b)]
  return ring[keep]


def outlines(archive: Path) -> Outlines:
  with zipfile.ZipFile(archive) as files:
    names = {Path(name).suffix: name for name in files.namelist()}
    records = dict(zip(codes(files.read(names[".dbf"])), shapes(files.read(names[".shp"])), strict=True))
  found = {}
  for code in STATES:
    rings = records[code]
    largest = max(rings, key=area)
    kept = [simplify(ring, TOLERANCE)[:-1] for ring in rings if ring is largest or area(ring) > LEAST_AREA]  # the last point is the first one again
    found[code] = [ring for ring in kept if len(ring) > 2]
  return found


def main() -> None:
  found = outlines(Path(sys.argv[1]))
  data = pack_outlines(found)
  OUTLINE_PATH.write_bytes(data)
  print(f"{len(found)} states, {sum(len(ring) for rings in found.values() for ring in rings)} points, {len(data) / 1000:.0f} kB: {OUTLINE_PATH}")


if __name__ == "__main__":
  main()
