"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import json
import struct
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import state_pictures as pictures, states
from openpilot.sunnypilot.selfdrive.ui.states import STATES, StateFinder, StateWatch, dump_visited, inside, load_visited, pack_outlines, unpack_outlines
from openpilot.sunnypilot.tools import states_outline


def box(west: float, south: float, east: float, north: float) -> np.ndarray:
  return np.array([(west, south), (west, north), (east, north), (east, south)], float)


# not the real ones, but close
OUTLINES = {
  "CO": [box(-109.05, 37.0, -102.05, 41.0)],
  "WY": [box(-111.05, 41.0, -104.05, 45.0)],
  "NM": [box(-109.05, 31.33, -103.0, 37.0)],
  "UT": [np.array([(-114.05, 37.0), (-114.05, 42.0), (-111.05, 42.0), (-111.05, 41.0), (-109.05, 41.0), (-109.05, 37.0)])],
}
DENVER = (39.74, -104.99)


class TestStates(OpenpilotTestCase):
  def test_every_state_has_a_name_and_two_bright_colors(self):
    assert len(STATES) == 51 and len({state.name for state in STATES.values()}) == 51
    for state in STATES.values():
      assert state.colors[0] != state.colors[1] and all(max(tint) > 150 for tint in state.colors)

  def test_inside(self):
    ring, lake = box(0, 0, 10, 10), box(4, 4, 6, 6)
    assert inside([ring], 5, 5) and not inside([ring], 11, 5) and not inside([ring], 5, -1)
    assert not inside([ring, lake], 5, 5) and inside([ring, lake], 2, 5)

  def test_find(self):
    finder = StateFinder(OUTLINES)
    assert finder.find(*DENVER) == "CO" and finder.find(41.14, -104.82) == "WY" and finder.find(41.5, -110.0) == "WY"
    assert finder.find(40.76, -111.89) == "UT" and finder.find(30.0, -90.0) is None

  def test_at_a_border_it_stays_the_same_one(self):
    finder = StateFinder({"CO": [box(0, 0, 10, 10)], "WY": [box(0, 9.99, 10, 20)]})
    assert finder.find(9.995, 5, "CO") == "CO" and finder.find(9.995, 5, "WY") == "WY"

  def test_outlines_survive_the_file(self):
    again = unpack_outlines(pack_outlines(OUTLINES))
    assert set(again) == set(OUTLINES)
    for code, rings in OUTLINES.items():
      for ring, same in zip(rings, again[code], strict=True):
        np.testing.assert_allclose(ring, same, atol=1e-4)

  def test_a_broken_file_is_no_states(self):
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(states.cloudlog, "exception") as report:
      path = Path(folder) / "outline"
      assert states.load_outlines(path) == {}
      path.write_bytes(b"not it")
      assert states.load_outlines(path) == {}
    assert report.call_count == 2

  def test_visited_survives_saving_and_whatever_else_is_in_there(self):
    assert load_visited(json.loads(json.dumps(dump_visited(["CO", "WY"])))) == ["CO", "WY"]
    assert load_visited({"states": ["CO", "XX", 5, None, ["WY"], "CO"]}) == ["CO"]
    for data in (None, {}, [], "CO", {"states": "CO"}, {"states": None}):
      assert load_visited(data) == []


class TestStateWatch(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.watch, self.now = StateWatch(lambda: OUTLINES), 1000.0
    self.watch._loading, self.watch._finder = True, StateFinder(OUTLINES)

  def drive(self, a: tuple[float, float], b: tuple[float, float], seconds: int = 60, show: bool = True) -> tuple[list[str], list[str]]:
    """Returns the states that were new, and the ones that got a welcome."""
    new, welcomes = [], []
    for share in np.linspace(0, 1, seconds):
      self.now += 1
      self.watch.update(self.now)
      found = self.watch.look(self.now, a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
      new += [found] if found else []
      if show:
        self.watch.show_welcome(self.now)
      if self.watch.welcome and self.watch.welcome not in welcomes[-1:]:
        welcomes.append(self.watch.welcome)
    return new, welcomes

  def test_the_first_one_counts_without_a_welcome(self):
    assert self.drive(DENVER, (39.80, -104.99)) == (["CO"], [])

  def test_a_new_one(self):
    self.drive((40.95, -104.9), (40.97, -104.9))
    assert self.drive((40.97, -104.9), (41.03, -104.9), 200) == (["WY"], ["WY"])
    assert self.watch.visited == ["CO", "WY"]

  def test_known_ones_get_a_welcome_too(self):
    self.watch.visited = ["WY", "CO"]
    self.drive((40.95, -104.9), (40.97, -104.9))
    assert self.drive((40.97, -104.9), (41.03, -104.9), 200) == ([], ["WY"])

  def test_a_few_meters_over_the_line_is_not_it(self):
    self.drive((40.95, -104.9), (40.97, -104.9))
    assert self.drive((41.001, -104.9), (41.001, -104.902), 300) == ([], [])

  def test_a_road_along_the_line(self):
    self.watch.visited = ["CO", "WY"]
    self.drive((40.95, -104.9), (40.97, -104.9))
    welcomes = []
    for _ in range(4):
      welcomes += self.drive((40.99, -104.9), (41.02, -104.9), 60)[1]
      welcomes += self.drive((41.02, -104.9), (40.99, -104.9), 60)[1]
    assert welcomes == ["WY"]

  def test_over_water_the_last_one_still_counts(self):
    self.drive(DENVER, (39.80, -104.99))
    assert self.drive((30.0, -90.0), (30.1, -90.0)) == ([], [])
    assert self.watch.current == "CO"

  def test_the_welcome_waits_for_room_but_not_forever(self):
    self.drive((40.95, -104.9), (40.97, -104.9))
    assert self.drive((40.97, -104.9), (41.03, -104.9), 100, show=False)[1] == []
    self.watch.show_welcome(self.now)
    assert self.watch.welcome == "WY"
    self.watch.update(self.now + 2)
    assert self.watch.welcome_age == 2
    self.watch.update(self.now + 6)
    assert self.watch.welcome is None

    self.watch.start_drive()
    self.drive((40.95, -104.9), (40.97, -104.9))
    self.drive((40.97, -104.9), (41.03, -104.9), 300, show=False)
    self.watch.show_welcome(self.now)
    assert self.watch.welcome is None

  def test_poor_fixes_do_not_count(self):
    for _ in range(60):
      self.now += 1
      assert self.watch.look(self.now, *DENVER, 500.0) is None
    assert self.watch.current is None


class TestStatePictures(OpenpilotTestCase):
  def test_cover(self):
    mask = pictures.cover([np.array([(2, 1), (8, 1), (8, 5), (2, 5)], float)], 10, 8)
    assert mask.sum() == 24 and mask[1:5, 2:8].all()
    ring = pictures.cover([np.array([(0, 0), (10, 0), (10, 8), (0, 8)], float), np.array([(2, 1), (8, 1), (8, 5), (2, 5)], float)], 10, 8)
    assert ring.sum() == 80 - 24 and not ring[1:5, 2:8].any()

  def test_cover_reaches_past_the_picture(self):
    assert pictures.cover([np.array([(-50, -50), (50, -50), (50, 50), (-50, 50)], float)], 10, 8).all()

  def test_the_map_has_every_visited_state_on_it(self):
    west, south, east, north = pictures.map_box(OUTLINES, ["CO", "WY"])
    assert west < -111.05 and south < 37 and east > -102.05 and north > 45

  def test_far_away_ones_do_not_shrink_the_map(self):
    outlines = {**OUTLINES, "HI": [box(-160.2, 18.9, -154.8, 22.2)]}
    assert pictures.map_box(outlines, ["CO", "HI"]) == pictures.map_box(outlines, ["CO"])
    assert pictures.map_box(outlines, ["HI"])[0] < -160

  def test_layers(self):
    layers = pictures.map_layers(OUTLINES, ["CO", "WY"], ["WY"], 300, 232, 1)
    assert [layer.shape for layer in layers] == [(232, 300, 4)] * 3
    land, before, new = (layer[..., 3] > 0 for layer in layers)
    assert land.sum() > before.sum() + new.sum() - 400 and before.any() and new.any()
    assert (before & new).sum() < 0.02 * new.sum()
    assert new.nonzero()[0].mean() < before.nonzero()[0].mean()  # Wyoming is north of Colorado

  def test_welcome_shape_goes_from_one_color_to_the_other(self):
    shape = pictures.flag_shape(OUTLINES, "CO", 92, 44, 1)
    left, right = STATES["CO"].colors
    assert shape.shape == (44, 92, 4)
    middle, solid = shape[22], (shape[22, :, 3] == 255).nonzero()[0]
    np.testing.assert_allclose(middle[solid[4], :3], left, atol=12)
    np.testing.assert_allclose(middle[solid[-5], :3], right, atol=12)


class TestRealOutlines(OpenpilotTestCase):
  """The file that ships, made from the Census Bureau's map."""
  CAPITALS = {
    "AL": (32.38, -86.30), "AK": (58.30, -134.42), "AZ": (33.45, -112.10), "AR": (34.75, -92.29), "CA": (38.58, -121.49),
    "CO": (39.74, -104.98), "CT": (41.76, -72.68), "DE": (39.16, -75.52), "DC": (38.89, -77.01), "FL": (30.44, -84.28),
    "GA": (33.75, -84.39), "HI": (21.31, -157.86), "ID": (43.62, -116.20), "IL": (39.80, -89.65), "IN": (39.77, -86.16),
    "IA": (41.59, -93.60), "KS": (39.05, -95.68), "KY": (38.19, -84.88), "LA": (30.46, -91.19), "ME": (44.31, -69.78),
    "MD": (38.98, -76.49), "MA": (42.36, -71.06), "MI": (42.73, -84.56), "MN": (44.95, -93.10), "MS": (32.30, -90.18),
    "MO": (38.58, -92.17), "MT": (46.59, -112.02), "NE": (40.81, -96.70), "NV": (39.16, -119.77), "NH": (43.21, -71.54),
    "NJ": (40.22, -74.77), "NM": (35.68, -105.94), "NY": (42.65, -73.76), "NC": (35.78, -78.64), "ND": (46.82, -100.78),
    "OH": (39.96, -83.00), "OK": (35.49, -97.50), "OR": (44.94, -123.03), "PA": (40.26, -76.88), "RI": (41.83, -71.42),
    "SC": (34.00, -81.03), "SD": (44.37, -100.35), "TN": (36.17, -86.78), "TX": (30.27, -97.74), "UT": (40.78, -111.89),
    "VT": (44.26, -72.58), "VA": (37.54, -77.43), "WA": (47.04, -122.91), "WV": (38.34, -81.61), "WI": (43.08, -89.38),
    "WY": (41.14, -104.82),
  }

  def test_every_capital_is_in_its_state(self):
    finder = StateFinder(states.load_outlines())
    assert {code: finder.find(*place) for code, place in self.CAPITALS.items()} == {code: code for code in STATES}

  def test_out_at_sea_and_abroad(self):
    finder = StateFinder(states.load_outlines())
    assert finder.find(35.0, -65.0) is None and finder.find(51.05, -114.07) is None


class TestStatesOutlineTool(OpenpilotTestCase):
  """With a shapefile made up here, laid out the way the Census Bureau's is."""

  @staticmethod
  def shapefile(records: dict[str, list[np.ndarray]]) -> tuple[bytes, bytes]:
    shp = bytes(100)
    for i, rings in enumerate(records.values()):
      closed = [np.vstack([ring, ring[:1]]) for ring in rings]
      begins = np.cumsum([0, *(len(ring) for ring in closed)])
      body = struct.pack("<i4d2i", 5, 0, 0, 0, 0, len(closed), begins[-1]) + struct.pack(f"<{len(closed)}i", *begins[:-1])
      body += np.vstack(closed).astype("<f8").tobytes()
      shp += struct.pack(">2i", i + 1, len(body) // 2) + body
    fields = ((b"NAME", 12), (b"STUSPS", 2))
    header = 32 + 32 * len(fields) + 1
    dbf = struct.pack("<4sIHH20x", b"\x03", len(records), header, 1 + 14)
    dbf += b"".join(struct.pack("<11sc4xB15x", name, b"C", size) for name, size in fields) + b"\r"
    return shp, dbf + b"".join(b" " + b"x".ljust(12) + code.encode() for code in records)

  def test_reads_simplifies_and_leaves_out_tiny_islands(self):
    along = np.stack([np.linspace(-109, -102, 500), np.full(500, 41.0)], axis=1)
    records = {"CO": [np.vstack([along, [(-102, 37), (-109, 37)]]), box(-100, 40, -99.999, 40.001)], "XX": [box(0, 0, 1, 1)]}
    shp, dbf = self.shapefile(records)
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(states_outline, "STATES", {"CO": STATES["CO"]}):
      path = Path(folder) / "states.zip"
      with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a.shp", shp)
        archive.writestr("a.dbf", dbf)
      found = states_outline.outlines(path)
    (ring,), = found.values()
    assert len(ring) == 4 and inside([ring], -105, 39) and not inside([ring], -105, 41.5)

  def test_simplify_stays_close(self):
    x = np.linspace(0, 10, 2000)
    ring = np.vstack([np.stack([x, np.sin(x)], axis=1), [(10, -3), (0, -3), (0, 0)]])
    thin = states_outline.simplify(ring, 0.01)
    assert len(thin) < 80
    np.testing.assert_allclose(np.interp(x, thin[:-3, 0], thin[:-3, 1]), np.sin(x), atol=0.015)  # up and down, a bit more than straight across
