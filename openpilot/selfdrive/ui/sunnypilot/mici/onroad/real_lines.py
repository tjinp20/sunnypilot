"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The lines of the drawn road as they really are: solid or with gaps, white or yellow, and a shoulder past the last one.

How they are painted comes from the camera, see lane_lines.py. Until that is known, a line has gaps, and there is a line along the edge of the
road, as without this. Nothing here tells a shoulder from a place to park: nobody sees that, so it is just road without lanes.

Everything is in meters to the right of the camera, at the distances the drawn road is worked out for. Side 0 is the left one, 1 the right one.
"""
import math
import time
from typing import Any

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from openpilot.selfdrive.ui.mici.onroad.model_renderer import LANE_LINE_PROB
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.side_roads import LOST
from openpilot.sunnypilot.selfdrive.ui import lane_paint
from openpilot.sunnypilot.selfdrive.ui.lane_paint import LINES, Kind, Look, moved_over

LOOK_EVERY = 0.2  # seconds. At highway speed it still sees every bit of road twice
SLOWEST = 2.0  # m/s. Under this there is nothing new to see
GONE = 0.2  # how sure the model still has to be of a line that was there. For a new one it is LANE_LINE_PROB
SAME = 1.2  # m between a line and where it was when it was looked at
OLD = 60.0  # m after which that no longer counts
YELLOW = 5.0  # how much less blue than the road yellow paint is by day. White is at 0 to 3
TOO_DARK = 0.5  # of ui_state.darkness. Street lights make everything yellow, so then only the map knows

NARROW, NOT_NARROW = 2.1, 2.6  # m from a line to the edge of the road. With less than this it was solid every time, even if the paint is too worn to tell
SHOULDER, OTHER_WAY = 4.5, 2.8  # m. With more than this there can be a lane, and on the left of a two way road there is one
SPARE = 1.0  # m more before a shoulder is none again
PAST = 0.7  # m. A line this far past the edge of the road is not one of yours
NEAR, FURTHEST = 5.0, 40.0  # m ahead, where that is measured
UNSURE = 1.5  # m. The model does not know where the edge is
SETTLE = 0.8  # seconds, for how far the edge is from the line. The model moves it back and forth by 20 cm
COME, GO = 1.5, 2.5  # seconds that it has to be so before a shoulder comes, or goes
CHANGE = 0.5  # seconds from one to the other
JUMP = 1.0  # m. Then it is another line
MODEL_DT = 0.05  # seconds
SETTLED = 1 - math.exp(-MODEL_DT / SETTLE)


def center_line(solid: list[float], seen: list[bool], one_way: bool, lanes: int) -> int | None:
  """Which line is yellow because of where it is: the one between you and the others, and on a one way road the one along its left edge."""
  if one_way:
    return 0 if seen[0] and solid[0] else 1 if seen[1] and solid[1] and not seen[0] else None
  if seen[1] and (solid[1] or lanes <= 2):
    return 1
  return 0 if seen[0] and solid[0] else None


def moved_by(values: list, by: int, empty: Any) -> list:
  """Gives the values of the lines to the ones they are now, see moved_over."""
  return [values[i + by] if 0 <= i + by < LINES else empty for i in range(LINES)]


def toward(value: float, goal: float, step: float) -> float:
  return min(goal, value + step) if goal > value else max(goal, value - step)


class RealLines:
  def __init__(self, ahead: np.ndarray):
    self._ahead = ahead
    self._at = int(ahead.searchsorted(lane_paint.AHEAD[lane_paint.AT]))
    self._near = slice(int(ahead.searchsorted(NEAR)), int(ahead.searchsorted(FURTHEST)))
    self._far = int(ahead.searchsorted(FURTHEST))
    self._asked_at = -math.inf
    self._camera: np.ndarray | None = None
    self._camera_frame = -1
    self.hide()

  def hide(self) -> None:
    """It was not on the screen for a while, so it starts over."""
    self.solid, self._solid_goal = [0.0] * LINES, [0.0] * LINES  # 0 with gaps, 1 without
    self.yellow, self._yellow_goal = [0.0] * LINES, [0.0] * LINES
    self.strip, self._strip_goal = [0.0, 0.0], [0.0, 0.0]  # 1 when the last line is the edge line, with a shoulder past it
    self.last: list[int | None] = [None, None]  # the last line on each side. None while the edge line is still on its way from another one
    self.shoulder = [np.zeros(len(self._ahead)), np.zeros(len(self._ahead))]  # m, how wide it is
    self._last_at = [math.nan, math.nan]  # m to the right, where the last line was
    self._gaps: list[np.ndarray | None] = [None, None]  # from there to the edge of the road
    self._held = [0.0, 0.0]
    self._narrow = [False, False]
    self._where = np.full(LINES, np.nan)
    self._seen = [False] * LINES

  # ---- what the camera is asked

  def _picture_from_road(self) -> np.ndarray | None:
    """Where a point of the road is in the camera picture."""
    sm = ui_state.sm
    if self._camera_frame != sm.recv_frame["extrinsicsCalibration"]:
      self._camera_frame, self._camera = sm.recv_frame["extrinsicsCalibration"], None
      angles = sm["extrinsicsCalibration"].rpyCalib
      camera = DEVICE_CAMERAS.get((str(sm["deviceState"].deviceType), str(sm["narrowRoadCameraState"].sensor)))
      if len(angles) == 3 and camera is not None:
        self._camera = camera.narrow_road.intrinsics @ view_frame_from_device_frame @ rot_from_euler(angles)
    return self._camera

  def ask(self, now: float, model: Any, lines: list[np.ndarray], probs: np.ndarray, travel: float, v: float) -> None:
    """lines are as the model has them: how far ahead, to the right, and down."""
    if now - self._asked_at < LOOK_EVERY or v < SLOWEST or not ui_state.lane_lines.free:
      return
    camera = self._picture_from_road()
    if camera is None or any(len(line) < 8 for line in lines):
      return
    self._asked_at = now
    sides, heights = (np.array([np.interp(lane_paint.AHEAD, line[:, 0], line[:, i]) for line in lines]) for i in (1, 2))
    ui_state.lane_lines.ask(Look(int(model.frameId), travel, sides, heights, probs > LANE_LINE_PROB, camera))

  # ---- what it makes of it

  def _read_paint(self, where: np.ndarray, probs: np.ndarray, travel: float) -> None:
    """Finds each line again in what was seen of them. By where it is, as in a lane change they get other numbers."""
    by = moved_over(self._where, np.where(probs > LANE_LINE_PROB, where, np.nan))
    if by:
      self.solid, self.yellow = moved_by(self.solid, by, 0.0), moved_by(self.yellow, by, 0.0)
      self._solid_goal, self._yellow_goal = moved_by(self._solid_goal, by, 0.0), moved_by(self._yellow_goal, by, 0.0)
      self._seen = moved_by(self._seen, by, False)
    self._seen = seen = [prob > (GONE if before else LANE_LINE_PROB) for prob, before in zip(probs.tolist(), self._seen, strict=True)]
    self._where = np.where(seen, where, np.nan)
    paint = ui_state.lane_lines.paint
    if paint is not None and not 0 <= travel - paint.travel < OLD:
      paint = None
    for i, side in enumerate(where.tolist()):
      if not seen[i]:
        continue  # it stays what it was while it fades
      self._solid_goal[i] = self._yellow_goal[i] = 0.0
      if paint is None:
        continue
      off, j = min((abs(other - side), j) for j, other in enumerate(paint.sides.tolist()))
      if off < SAME:
        self._solid_goal[i] = float(paint.kinds[j] == Kind.SOLID)
        self._yellow_goal[i] = float(paint.tints[j] > YELLOW and ui_state.darkness < TOO_DARK)

  def read(self, lines: list[np.ndarray], probs: np.ndarray, edges: list[np.ndarray], unsure: np.ndarray, travel: float) -> list[np.ndarray]:
    """For every word from the model. Returns the edges of the road, without most of their back and forth."""
    self._read_paint(np.array([line[self._at] for line in lines]), probs, travel)
    fix = ui_state.map_roads.fix
    one_way = fix.one_way if fix is not None and fix.clear and time.monotonic() - fix.time < LOST else None
    out = [self._read_side(side, lines, edges[side], float(unsure[side]), one_way) for side in (0, 1)]
    if fix is not None and one_way is not None and ui_state.darkness >= TOO_DARK:
      yellow = center_line(self._solid_goal, self._seen, one_way, fix.lanes)
      if yellow is not None:
        self._yellow_goal[yellow] = 1.0
    return out

  def _middle(self, line: np.ndarray) -> float:
    return float(np.add.reduce(line[self._near])) / (self._near.stop - self._near.start)

  def _read_side(self, side: int, lines: list[np.ndarray], edge: np.ndarray, unsure: float, one_way: bool | None) -> np.ndarray:
    outer, own, sign = ((0, 1, -1), (3, 2, 1))[side]
    last = own
    if self._seen[outer]:
      at_own, at_outer, at_edge = (self._middle(x) for x in (lines[own], lines[outer], edge))
      if sign * (at_outer - at_own) > SAME and sign * (at_edge - at_outer) > -PAST:
        last = outer
    if not self._seen[last]:
      self._gaps[side], self._narrow[side] = None, False
      self._want(side, False)
      return edge

    at, gap = float(lines[last][self._at]), sign * (edge - lines[last])
    if not abs(at - self._last_at[side]) < JUMP:  # another line, whatever its number is
      self._gaps[side], self._narrow[side] = None, False
      if self.strip[side] > 0:
        self.last[side] = None
    self._last_at[side] = at
    known = self._gaps[side]
    gap = self._gaps[side] = gap if known is None else known + (gap - known) * SETTLED
    wide = self._middle(gap)
    self._narrow[side] = wide < (NOT_NARROW if self._narrow[side] else NARROW) and unsure < UNSURE
    if self._narrow[side]:
      self._solid_goal[last] = 1.0

    if self.last[side] is None and self.strip[side] > 0:
      self._strip_goal[side] = 0.0
      return lines[last] + sign * gap
    self.last[side] = last
    most = (SHOULDER if side == 1 or one_way else OTHER_WAY) + SPARE * self._strip_goal[side]
    self._want(side, self._solid_goal[last] > 0 and wide < most)
    even = np.maximum(gap, 0.0)
    even[self._far:] = even[self._far - 1]  # further off it is a guess
    self.shoulder[side] = even
    return lines[last] + sign * (gap + self.strip[side] * (even - gap))

  def _want(self, side: int, shoulder: bool) -> None:
    """Not before it has been so for a moment."""
    if shoulder == (self._strip_goal[side] > 0):
      self._held[side] = 0.0
      return
    self._held[side] += MODEL_DT
    if self._held[side] >= (COME if shoulder else GO):
      self._strip_goal[side], self._held[side] = float(shoulder), 0.0

  def ease(self, dt: float) -> None:
    """For every picture."""
    step = dt / CHANGE
    for values, goals in ((self.solid, self._solid_goal), (self.yellow, self._yellow_goal), (self.strip, self._strip_goal)):
      if values != goals:
        values[:] = [toward(value, goal, step) for value, goal in zip(values, goals, strict=True)]
