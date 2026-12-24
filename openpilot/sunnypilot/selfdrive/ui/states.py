"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Which state you are in, without the internet, and the ones you have driven in so far.

The outlines come with the software (states_outline.bin, made by tools/states_outline.py from the Census Bureau's map). They
follow the shore, so on a long bridge you are in no state at all and the last one still counts. The list of states is saved
on the device only.
"""
import json
import threading
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.route_line import POOR_ACCURACY, Place, meters_between

PARAM = "StatesVisited"
OUTLINE_PATH = Path(__file__).with_name("states_outline.bin")
OUTLINE_UNITS = 1e4  # one degree. Whole numbers in the file, about 11 meters each

RGB = tuple[int, int, int]
Outlines = dict[str, list[np.ndarray]]  # rings of longitude and latitude for each state

RED, BLUE, PAPER, GOLD, GREEN = (222, 48, 56), (58, 112, 226), (240, 242, 248), (242, 190, 60), (52, 172, 98)
SKY, ORANGE, BUFF = (104, 186, 240), (246, 132, 48), (232, 200, 134)


@dataclass(frozen=True)
class State:
  name: str
  colors: tuple[RGB, RGB]  # two from its flag, bright enough for a dark screen


STATES = {
  "AL": State("Alabama", (RED, PAPER)), "AK": State("Alaska", (BLUE, GOLD)), "AZ": State("Arizona", (ORANGE, RED)),
  "AR": State("Arkansas", (RED, BLUE)), "CA": State("California", (RED, PAPER)), "CO": State("Colorado", (BLUE, GOLD)),
  "CT": State("Connecticut", (SKY, PAPER)), "DE": State("Delaware", (SKY, BUFF)), "DC": State("Washington, DC", (RED, PAPER)),
  "FL": State("Florida", (RED, PAPER)), "GA": State("Georgia", (RED, GOLD)), "HI": State("Hawaii", (RED, BLUE)),
  "ID": State("Idaho", (BLUE, RED)), "IL": State("Illinois", (PAPER, GOLD)), "IN": State("Indiana", (GOLD, BLUE)),
  "IA": State("Iowa", (BLUE, RED)), "KS": State("Kansas", (BLUE, GOLD)), "KY": State("Kentucky", (BLUE, GOLD)),
  "LA": State("Louisiana", (BLUE, PAPER)), "ME": State("Maine", (BLUE, GREEN)), "MD": State("Maryland", (GOLD, RED)),
  "MA": State("Massachusetts", (PAPER, BLUE)), "MI": State("Michigan", (BLUE, GOLD)), "MN": State("Minnesota", (SKY, BLUE)),
  "MS": State("Mississippi", (RED, GOLD)), "MO": State("Missouri", (RED, BLUE)), "MT": State("Montana", (BLUE, GOLD)),
  "NE": State("Nebraska", (BLUE, GOLD)), "NV": State("Nevada", (BLUE, GREEN)), "NH": State("New Hampshire", (BLUE, GOLD)),
  "NJ": State("New Jersey", (BUFF, BLUE)), "NM": State("New Mexico", (GOLD, RED)), "NY": State("New York", (BLUE, GOLD)),
  "NC": State("North Carolina", (BLUE, RED)), "ND": State("North Dakota", (BLUE, GOLD)), "OH": State("Ohio", (RED, BLUE)),
  "OK": State("Oklahoma", (SKY, BUFF)), "OR": State("Oregon", (BLUE, GOLD)), "PA": State("Pennsylvania", (BLUE, GOLD)),
  "RI": State("Rhode Island", (GOLD, PAPER)), "SC": State("South Carolina", (BLUE, PAPER)), "SD": State("South Dakota", (SKY, GOLD)),
  "TN": State("Tennessee", (RED, BLUE)), "TX": State("Texas", (BLUE, RED)), "UT": State("Utah", (BLUE, RED)),
  "VT": State("Vermont", (GREEN, BLUE)), "VA": State("Virginia", (BLUE, PAPER)), "WA": State("Washington", (GREEN, GOLD)),
  "WV": State("West Virginia", (BLUE, GOLD)), "WI": State("Wisconsin", (BLUE, PAPER)), "WY": State("Wyoming", (RED, BLUE)),
}


def pack_outlines(outlines: Outlines) -> bytes:
  packed = {}
  for code, rings in sorted(outlines.items()):
    whole = [np.round(ring * OUTLINE_UNITS).astype(int) for ring in rings]
    packed[code] = [np.diff(ring, axis=0, prepend=np.zeros((1, 2), int)).ravel().tolist() for ring in whole]
  return zlib.compress(json.dumps(packed, separators=(",", ":")).encode(), 9)


def unpack_outlines(data: bytes) -> Outlines:
  packed = json.loads(zlib.decompress(data))
  return {code: [np.cumsum(np.array(ring).reshape(-1, 2), axis=0) / OUTLINE_UNITS for ring in rings] for code, rings in packed.items()}


def load_outlines(path: Path = OUTLINE_PATH) -> Outlines:
  """Empty when the file is not there or not right. Then there are no welcomes, and nothing else changes."""
  try:
    return unpack_outlines(path.read_bytes())
  except Exception:
    cloudlog.exception("states: could not read the outlines")
    return {}


def inside(rings: list[np.ndarray], longitude: float, latitude: float) -> bool:
  crossed = 0
  for ring in rings:
    x, y = ring[:, 0], ring[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    over = (y > latitude) != (y2 > latitude)
    crossed += np.count_nonzero(x[over] + (latitude - y[over]) * (x2[over] - x[over]) / (y2[over] - y[over]) > longitude)
  return crossed % 2 == 1


class StateFinder:
  def __init__(self, outlines: Outlines):
    self._outlines = outlines
    self._boxes = {code: (*np.min([ring.min(axis=0) for ring in rings], axis=0), *np.max([ring.max(axis=0) for ring in rings], axis=0))
                   for code, rings in outlines.items()}

  def find(self, latitude: float, longitude: float, first: str | None = None) -> str | None:
    """first is the state to try before the others: right at a border, where two outlines overlap a little, it stays the same one."""
    near = [code for code, (west, south, east, north) in self._boxes.items() if west <= longitude <= east and south <= latitude <= north]
    return next((code for code in sorted(near, key=lambda code: code != first) if inside(self._outlines[code], longitude, latitude)), None)


def load_visited(data: Any) -> list[str]:
  """In the order you first drove there. Whatever is wrong in what was saved is left out."""
  codes = data.get("states") if isinstance(data, dict) else None
  return [code for code in dict.fromkeys(c for c in codes if isinstance(c, str)) if code in STATES] if isinstance(codes, list) else []


def dump_visited(visited: list[str]) -> dict[str, Any]:
  return {"states": visited}


class StateWatch:
  """Notices when you drive into another state. The one a drive begins in counts, but gets no welcome."""
  LOOK_EVERY = 2.0  # seconds
  SURE_AFTER = 4  # looks in a row
  SURE_METERS = 500.0  # and this far on, so a road along the border does not go back and forth
  NOT_AGAIN = 600.0  # seconds until the same state gets another welcome
  WELCOME_SECONDS = 5.2
  WAIT_AT_MOST = 45.0  # for an alert to be over, before the welcome is old news

  def __init__(self, load: Callable[[], Outlines] = load_outlines, visited: list[str] | None = None):
    self._load = load
    self._finder: StateFinder | None = None
    self._loading = False
    self.visited: list[str] = visited or []
    self.start_drive()

  def start_drive(self) -> None:
    self.current: str | None = None
    self.welcome: str | None = None  # on the screen now
    self.welcome_age = 0.0
    self._waiting: str | None = None  # not on the screen yet
    self._waiting_since = self._welcome_since = 0.0
    self._last_look = float("-inf")
    self._next: str | None = None
    self._next_looks = 0
    self._next_place: Place = (0.0, 0.0)
    self._left: dict[str, float] = {}  # when you were last in each of them

  def _read_outlines(self) -> None:
    self._finder = StateFinder(self._load())

  def _ready(self) -> bool:
    if not self._loading:  # takes a moment, so it is done on the side
      self._loading = True
      threading.Thread(target=self._read_outlines, daemon=True).start()
    return self._finder is not None

  def look(self, now: float, latitude: float, longitude: float, accuracy: float = 0.0) -> str | None:
    """Call this with every GPS fix. Returns a state you had never driven in before, at the moment you are sure to be in it."""
    if now - self._last_look < self.LOOK_EVERY or accuracy > POOR_ACCURACY or not self._ready():
      return None
    self._last_look = now
    assert self._finder is not None
    place = (latitude, longitude)
    found = self._finder.find(latitude, longitude, self.current)
    if self.current is not None and found == self.current:
      self._left[self.current] = now
    if found is None or found == self.current:
      self._next = None
      return None
    if found != self._next:
      self._next, self._next_looks, self._next_place = found, 0, place
    self._next_looks += 1
    if self._next_looks < self.SURE_AFTER or (self.current is not None and meters_between(self._next_place, place) < self.SURE_METERS):
      return None

    if self.current is not None and now - self._left.get(found, float("-inf")) > self.NOT_AGAIN:
      self._waiting, self._waiting_since = found, now
    self.current, self._next = found, None
    self._left[found] = now
    if found in self.visited:
      return None
    self.visited.append(found)
    return found

  def update(self, now: float) -> None:
    """Every frame, for the welcome on the screen."""
    if self._waiting is not None and now - self._waiting_since > self.WAIT_AT_MOST:
      self._waiting = None
    if self.welcome is not None:
      self.welcome_age = now - self._welcome_since
      if self.welcome_age > self.WELCOME_SECONDS:
        self.welcome = None

  def show_welcome(self, now: float) -> None:
    """The driving screen has room for it now."""
    if self._waiting is not None:
      self.welcome, self._waiting = self._waiting, None
      self.welcome_age, self._welcome_since = 0.0, now
