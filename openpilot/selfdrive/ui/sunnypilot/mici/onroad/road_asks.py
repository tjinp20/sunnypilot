"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the drawn road asks the camera, and when: the lane lines, the color of the cars ahead and the sky. See road_camera.py, which passes it on.

Each can be switched off, and then nobody looks for it. Colors and the sky take daylight, so after sunset there is less to ask.
"""
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
from openpilot.common.transformations.orientation import rot_from_euler
from openpilot.selfdrive.ui.mici.onroad.model_renderer import LANE_LINE_PROB
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui import lane_paint
from openpilot.sunnypilot.selfdrive.ui.car_colors import FURTHEST, OFF_AHEAD, OFF_SHARE, OFF_SIDE, Cars
from openpilot.sunnypilot.selfdrive.ui.lane_paint import Look
from openpilot.sunnypilot.selfdrive.ui.road_camera import Ask

LINES_EVERY = 0.2  # seconds. At highway speed it still sees every bit of road twice
CARS_EVERY = 0.35
SKY_EVERY, SKY_FIRST = 6.0, 1.5  # seconds, later on and until it is known
SLOWEST = 2.0  # m/s. Under this there is nothing new to see about the lines
SUN_FOR_CARS, SUN_FOR_SKY = 0.0, -4.0  # degrees above the horizon that it takes
KNOWN_FOR = 1.5  # seconds after it was looked at that a car is found by where it should be

Place = tuple[float, float, float]  # m ahead of the camera, m to the right, and m/s faster than you


@dataclass(slots=True)
class Colored:
  """A car whose color was seen."""
  place: Place
  time: float
  paint: str


class RoadAsks:
  def __init__(self):
    self._camera: np.ndarray | None = None
    self._camera_frame = -1
    self._lines_at = self._cars_at = self._sky_at = -math.inf
    self._asked: tuple[float, list[Place]] | None = None  # when, and about which cars
    self._colored: list[Colored] = []

  def hide(self) -> None:
    """It was not on the screen for a while."""
    self._asked, self._colored = None, []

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

  def ask(self, now: float, model: Any, lines: list[np.ndarray], probs: np.ndarray, travel: float, v: float, cars: list[Place]) -> None:
    """For every word from the model. lines are as it has them: how far ahead, to the right, and down."""
    eye = ui_state.road_camera
    if not eye.free:
      return
    self._hear(eye.colors)
    sun = ui_state.sun
    cars = sorted(car for car in cars if car[0] < FURTHEST) if ui_state.real_colors and sun is not None and sun > SUN_FOR_CARS else []
    look_at_lines = ui_state.real_lines and v >= SLOWEST and now - self._lines_at >= LINES_EVERY
    look_at_cars = bool(cars) and now - self._cars_at >= CARS_EVERY
    look_at_sky = (ui_state.real_sky and sun is not None and sun > SUN_FOR_SKY and
                   now - self._sky_at >= (SKY_FIRST if eye.clouds is None else SKY_EVERY))
    if not (look_at_lines or look_at_cars or look_at_sky):
      return
    camera = self._picture_from_road()
    if camera is None or any(len(line) < 8 for line in lines):
      return

    frame = int(model.frameId)
    look = places = None
    if look_at_lines:
      sides, heights = (np.array([np.interp(lane_paint.AHEAD, line[:, 0], line[:, i]) for line in lines]) for i in (1, 2))
      look = Look(frame, travel, sides, heights, probs > LANE_LINE_PROB, camera)
    if look_at_cars:
      ahead, side, speed = np.array(cars).T
      down = (np.interp(ahead, lines[1][:, 0], lines[1][:, 2]) + np.interp(ahead, lines[2][:, 0], lines[2][:, 2])) / 2
      places = Cars(now, np.stack([ahead, side, down, speed], 1))
    if eye.ask(Ask(frame, camera, look, places, look_at_sky, sun)):
      self._lines_at = now if look_at_lines else self._lines_at
      self._sky_at = now if look_at_sky else self._sky_at
      if look_at_cars:
        self._cars_at, self._asked = now, (now, cars)

  def _hear(self, colors: tuple[str | None, ...] | None) -> None:
    if self._asked is None:
      return
    (time, cars), self._asked = self._asked, None
    if colors is not None and len(colors) == len(cars):
      self._colored = [Colored(place, time, paint) for place, paint in zip(cars, colors, strict=True) if paint is not None]

  def paint_at(self, now: float, ahead: float, side: float) -> str | None:
    """The color of the car that is there, None when nobody knows."""
    best, nearest = None, 1.0
    for car in self._colored:
      if now - car.time < KNOWN_FOR:
        off = math.hypot((ahead - car.place[0] - car.place[2] * (now - car.time)) / (OFF_AHEAD + OFF_SHARE * ahead), (side - car.place[1]) / OFF_SIDE)
        if off < nearest:
          best, nearest = car.paint, off
    return best
