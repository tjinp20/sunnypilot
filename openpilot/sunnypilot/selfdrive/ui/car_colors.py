"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What color the cars ahead are, for the drawn road.

It looks at the camera picture where a car is, at the part of its rear that is mostly paint. A camera does not see colors as they are: in the
shade everything is blue, and in the evening a white car is gold. But the road next to it is in about the same light, and a road is gray. So
what counts is how the car differs from the road.

It is only for the picture on the screen, and nothing that drives the car knows about it. Looking is up to road_camera_reader.py, see
road_camera.py. It keeps a few numbers about each car for as long as that is ahead of you, and no picture.
"""
import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

WHITE, SILVER, GRAY, BLACK, RED, ORANGE, YELLOW, GREEN, BLUE = PAINTS = ("white", "silver", "gray", "black", "red", "orange", "yellow", "green", "blue")

ACROSS = np.linspace(-0.55, 0.55, 12)  # m from the middle of the car. Past this are its lights
UP = np.linspace(0.35, 1.3, 12)  # m above the road
ROAD_ACROSS = np.linspace(-0.8, 0.8, 8)  # m from the middle of the car
ROAD_BEFORE = np.linspace(0.5, 0.88, 10)  # of the way to the car
NEAREST = 5.5  # m. Any road that is closer is under the hood
CLOSEST, FURTHEST = 4.0, 80.0  # m, for a car. Further away it is only a few pixels wide
PAINTED = (58, 82)  # percentiles, by how bright it is: glass and plastic are darker, lights and the plate are brighter
LUMA = np.array([0.21, 0.72, 0.07])
GAMMA = 2.2
MIDDLE = 100.0  # of 255. About as bright as the camera makes most of its picture

DARK, GRAYISH, LIGHT = -0.42, 0.08, 0.56  # how bright a car is, where black ends, where gray ends and where silver ends
HUES = {  # how much more red than green there is, compared with the road, and how much more blue: from where to where
  RED: ((0.60, 9.0), (-0.42, 1.2)),
  ORANGE: ((0.60, 9.0), (-9.0, -0.75)),
  YELLOW: ((-0.10, 0.60), (-9.0, -1.20)),
  GREEN: ((-9.0, -0.22), (-9.0, -0.40)),
  BLUE: ((-9.0, 0.10), (0.62, 9.0)),  # in the shade everything is a little blue, so a dark blue car counts as black or gray
}
LOW_SUN = 9.0  # degrees. Below this it makes white cars yellow and orange
MARGIN, MARGIN_LIGHT = 0.08, 0.16  # past a border by this much before a car that has a color gets another one

KEEP, ENOUGH = 15, 3  # looks at a car, and how many it takes to say something
FORGET = 2.5  # seconds without a look at it
OFF_AHEAD, OFF_SIDE = 3.0, 1.3  # m, how far from where it should be a car is still the same one
OFF_SHARE = 0.08  # and more of that the further away it is


@dataclass(frozen=True)
class Cars:
  """The cars to look at in one frame, the nearest first."""
  time: float  # seconds
  places: np.ndarray  # for each: m ahead of the comma, m to the right, m down to the road, and m/s faster than you


@dataclass(slots=True)
class Known:
  """A car that was looked at before."""
  ahead: float
  side: float
  speed: float
  time: float
  looks: deque = field(default_factory=lambda: deque(maxlen=KEEP))
  paint: str | None = None


def hidden(places: np.ndarray) -> list[bool]:
  """Which of them are behind another one, all or in part."""
  out, before = [], []
  for ahead, side, *_ in places.tolist():
    low, high = (side - 0.6) / ahead, (side + 0.6) / ahead
    out.append(any(low < right and high > left for left, right in before))
    before.append(((side - 1.0) / ahead, (side + 1.0) / ahead))
  return out


def sample(data: np.ndarray, width: int, height: int, stride: int, uv_offset: int, picture_from_road: np.ndarray, points: np.ndarray) -> np.ndarray | None:
  """Red, green and blue at points of the road, as the eye sees them, from 0 to 255. None when they are not all in the picture."""
  u, v, depth = (points.reshape(-1, 3) @ picture_from_road.T).T
  if (depth <= 0).any():
    return None
  u, v = u / depth, v / depth
  if u.min() < 0 or v.min() < 0 or u.max() >= width - 1 or v.max() >= height - 1:
    return None
  u, v = u.astype(np.int64), v.astype(np.int64)
  color = uv_offset + v // 2 * stride + u // 2 * 2
  light, blue, red = data[v * stride + u].astype(np.float32), data[color].astype(np.float32) - 128, data[color + 1].astype(np.float32) - 128
  return np.clip(np.stack([light + 1.402 * red, light - 0.344 * blue - 0.714 * red, light + 1.772 * blue], 1), 1, 255)


def look_at(data: np.ndarray, width: int, height: int, stride: int, uv_offset: int, picture_from_road: np.ndarray,
            place: np.ndarray) -> tuple[float, float, float] | None:
  """How bright a car is, how much more red than green it has than the road, and how much more blue, all as logarithms."""
  ahead, side, down, _ = place.tolist()
  if not CLOSEST <= ahead <= FURTHEST:
    return None
  y, z = np.meshgrid(side + ACROSS, down - UP)
  car = sample(data, width, height, stride, uv_offset, picture_from_road, np.stack([np.full_like(y, ahead), y, z], -1))
  x = np.maximum(ROAD_BEFORE * ahead, np.linspace(NEAREST, NEAREST + 0.5, len(ROAD_BEFORE)))
  x, y = np.meshgrid(x, side + ROAD_ACROSS)
  road = sample(data, width, height, stride, uv_offset, picture_from_road, np.stack([x, y, np.full_like(y, down)], -1))
  if car is None or road is None:
    return None
  ground = np.median(road, 0)
  lit = (car / ground) ** GAMMA  # as if the light were white
  order = np.argsort(lit @ LUMA)
  first, last = (len(order) * share // 100 for share in PAINTED)
  painted = order[first:last]
  red, green, blue = np.log(np.median(lit[painted], 0)).tolist()
  brightness = math.log(float(np.median(lit[painted] @ LUMA))), GAMMA * math.log(float(np.median(car[painted] @ LUMA)) / MIDDLE)
  return sum(brightness) / 2, red - green, blue - green


def paint_of(bright: float, red: float, blue: float, sun: float | None, before: str | None = None) -> str:
  """The name of the color. before is what it was so far."""
  def within(value: float, limits: tuple[float, float], margin: float) -> bool:
    return limits[0] - margin < value < limits[1] + margin

  for name, (reds, blues) in HUES.items():
    if name in (YELLOW, ORANGE) and sun is not None and sun < LOW_SUN:
      continue
    margin = MARGIN if name == before else -MARGIN if before is not None else 0.0
    if within(red, reds, margin) and within(blue, blues, margin):
      return name
  steps = (BLACK, GRAY, SILVER, WHITE)
  at = steps.index(before) if before in steps else None
  for i, border in enumerate((DARK, GRAYISH, LIGHT)):
    if bright < border + (0.0 if at is None else MARGIN_LIGHT if at <= i else -MARGIN_LIGHT):
      return steps[i]
  return WHITE


class ColorBook:
  """Remembers the cars by where they are, so one keeps its color when it changes lanes."""

  def __init__(self):
    self._known: list[Known] = []

  def _find(self, ahead: float, side: float, speed: float, now: float, taken: set[int]) -> Known:
    def off(car: Known) -> float:
      to_go = ahead - (car.ahead + car.speed * (now - car.time))
      return math.hypot(to_go / (OFF_AHEAD + OFF_SHARE * ahead), (side - car.side) / OFF_SIDE)
    near = [car for car in self._known if id(car) not in taken and off(car) < 1]
    car = min(near, key=off) if near else Known(ahead, side, speed, now)
    if not near:
      self._known.append(car)
    car.ahead, car.side, car.speed, car.time = ahead, side, speed, now
    return car

  def add(self, cars: Cars, looks: list[tuple[float, float, float] | None], sun: float | None) -> tuple[str | None, ...]:
    """The color of each, None while that is not known. sun is how many degrees it is above the horizon."""
    self._known = [car for car in self._known if 0 <= cars.time - car.time < FORGET]
    out, taken = [], set()
    for (ahead, side, _, speed), look in zip(cars.places.tolist(), looks, strict=True):
      car = self._find(ahead, side, speed, cars.time, taken)
      taken.add(id(car))
      if look is not None:
        car.looks.append(look)
        if len(car.looks) >= ENOUGH:
          bright, red, blue = np.median(np.array(car.looks), 0).tolist()
          car.paint = paint_of(bright, red, blue, sun, car.paint)
      out.append(car.paint)
    return tuple(out)
