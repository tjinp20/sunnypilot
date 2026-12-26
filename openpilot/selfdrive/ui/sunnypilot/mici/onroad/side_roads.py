"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The roads that meet yours, for the drawn road: which ones, how far along them you are, and how much of them shows.

They come from the map, see map_roads.py. In between two looks at the map they move along with your speed. When it is not sure which road
you are on they fade away, and so they do in a turn, until the new road is there.
"""
import math
import time

import numpy as np

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.map_roads import Fix
from openpilot.sunnypilot.selfdrive.ui.road_shapes import NOTHING, Shapes

LOST = 4.0  # seconds without a word from the map. Reading its next part can take two
COME, GO = 0.5, 0.3  # seconds to fade in and out
CATCH_UP = 0.8  # seconds
JUMP = 12.0  # m. If it is further off than this, sliding there would look odd
SETTLE = 1.5  # seconds, for how wide your road is
WIDER = 0.5  # m, before the map hears about it
TELL_EVERY = 1.0  # seconds, at the most


class SideRoads:
  def __init__(self):
    self.shapes: Shapes = NOTHING
    self.moved = 0.0  # m along your road since they were worked out
    self.seen = 0.0  # 0 not at all, 1 all of them
    self.half = 0.0  # m, half as wide as your road is
    self._clear = False
    self._told_at = -math.inf
    self._blocked: dict[tuple[int, int, int], bool] = {}

  @property
  def there(self) -> bool:
    return self.seen > 0 and len(self.shapes.surfaces) > 0

  @property
  def end(self) -> float | None:
    """m ahead, where your road ends at another one. None while it goes on."""
    return self.shapes.ends - self.moved if self.seen > 0 and self.shapes.ends is not None else None

  def hide(self) -> None:
    """At once, for when the drawn road was not on the screen."""
    self.seen, self.half = 0.0, 0.0

  def update(self, v: float, dt: float, half: float) -> None:
    link, now = ui_state.map_roads, time.monotonic()
    fix, latest = link.fix, link.shapes
    self.half = half if self.half == 0 else self.half + (half - self.half) * (1 - math.exp(-dt / SETTLE))
    self._tell(now)

    self.moved += v * dt
    if latest is not None and latest is not self.shapes:
      if self.seen > 0 and latest.after == self.shapes.number:
        self.shapes, self.moved = latest, self.moved + latest.shift
      elif self.seen == 0:  # another road, once the last one is gone
        self.shapes, self._blocked = latest, {}
    if latest is None or fix is None or latest is not self.shapes or not 0 <= now - fix.time < LOST:
      self._clear = False
    elif fix.number == self.shapes.number:
      self._clear = self._catch_up(fix, fix.along + v * (now - fix.time), dt)
    self.seen = min(1.0, self.seen + dt / COME) if self._clear else max(0.0, self.seen - dt / GO)

  def _catch_up(self, fix: Fix, along: float, dt: float) -> bool:
    if self.seen == 0:
      self.moved, self._blocked = along, {}  # those were for where they seemed to be before
    miss = along - self.moved
    if not fix.clear or abs(miss) > JUMP:
      return False
    self.moved += miss * (1 - math.exp(-dt / CATCH_UP))
    return True

  def _tell(self, now: float) -> None:
    knows = ui_state.map_roads.knows
    if now - self._told_at > TELL_EVERY and (knows is None or abs(knows - self.half) > WIDER):
      self._told_at = now
      ui_state.map_roads.tell(self.half)

  def blocked(self, row: int, side: int, n: np.ndarray, x: np.ndarray, away: np.ndarray, wide: np.ndarray, room: float) -> np.ndarray:
    """What would stand on one of these roads: n counts what is along one side of yours, x is where they are. Each is looked at once."""
    keys = [(row, side, k) for k in n.tolist()]
    new = [i for i, key in enumerate(keys) if key not in self._blocked]
    if new:
      hit = self.shapes.off(x[new] + self.moved, side * (self.half + away[new])) < room + 0.42 * wide[new]
      self._blocked = {key: self._blocked[key] for key in self._blocked if key[:2] != (row, side) or key[2] >= keys[0][2]}
      self._blocked.update(zip((keys[i] for i in new), hit.tolist(), strict=True))
    return np.array([self._blocked[key] for key in keys])
