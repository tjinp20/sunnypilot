"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A drawn road in place of the camera picture, with your own car on it, seen from behind, or with just the path it takes.

It takes the place of the camera picture and of what the ModelRenderer draws on it, and reads the same messages: lane lines, road
edges and the path from the driving model, up to two cars ahead, your speed, brakes and turn signals. In a car whose radar or camera
tells what it follows there are also the cars ahead in the next lanes, see next_lanes.py and camera_cars.py. By day the other cars have their
own colors and the sky has as many clouds as the real one, both as the camera sees them, see road_asks.py. The driving screen brings the
camera picture back for every alert except the lane change prompt, and whenever this has nothing to go by.

What it cannot show: anything beside or behind you. The model only says where a line is. Which one has gaps and where there is a shoulder
comes from the camera picture, see real_lines.py, and where the gaps are just shows how fast you go. What stands beside the road and along
the horizon is decoration, see road_worlds.py. The roads that meet yours come from the map and from GPS, not from the camera, see
side_roads.py.

The screen draws 60 times a second on one core, so: everything is painted once, all that does not change with the road is kept, and
many small shapes go to the renderer in one call.
"""
import math
from dataclasses import dataclass

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.controls.radard import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.mici.onroad.model_renderer import LANE_EDGES, LANE_LINE_COLORS, LANE_LINE_PROB, ModelRenderer, _faded
from openpilot.selfdrive.ui.onroad.model_renderer import MAX_DRAW_DISTANCE, STOCK_PATH_GRADIENT
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.real_lines import RealLines
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.road_asks import Place, RoadAsks
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.side_roads import SideRoads
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.status_strip import detected_car
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.sunnypilot.selfdrive.ui import road_worlds
from openpilot.sunnypilot.selfdrive.ui.car_pictures import BELOW, CAR_PICTURES, RED, TALL, WIDE, CarPicture, paint
from openpilot.sunnypilot.selfdrive.ui.next_lanes import NextLanes, Point, Road
from openpilot.sunnypilot.selfdrive.ui.other_cars import BODIES, OTHER, OTHER_SCALES, in_color
from openpilot.sunnypilot.selfdrive.ui.road_worlds import (CLOUDS_HIGH, HIGH, LIGHTS_HIGH, ROUND, SHUFFLE, SPRITE_HEIGHTS, WORLDS, Light, Row, Thing,
                                                           World)
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.polygon import Gradient, draw_polygon
from openpilot.system.ui.sunnypilot.widgets.painted_pictures import PaintedPictures, screen_scale
from openpilot.system.ui.sunnypilot.widgets.road_scene import MOON, MOONLIGHT, NIGHT_GROUND, RGB, WHITE, clamp01, color, ellipse, mix, smooth, star_field

# where you look from
BACK = 11.0  # m from the eye to the rear of your car
UP = 2.82  # m above the road
FOCAL = 374.0  # px
HORIZON = 50.0  # px from the top
REAR = -3.0  # m, the rear of your car, seen from the comma behind the windshield
EYE = REAR - BACK

AHEAD = np.concatenate([np.linspace(EYE + 5.2, 20, 14), np.geomspace(20, 160, 16)[1:], [320.0, 1200.0]])  # m, where the road is worked out
SEEN = 120.0  # m. The model says little beyond this, so the road goes straight on from there
FAR = 150.0  # m, up to where things stand beside it
ROAD_LEAST, ROAD_MOST = 1.6, 14.0  # m from the path to the edges. In a parking lot the model's edges can be anywhere
EDGE_EASE = 0.4  # how much of the way to where the model sees an edge it moves, each time

DASH, EVERY, DASHES = 3.05, 12.2, 13  # m: ten feet of paint, thirty of gap
LINE_HALF, EDGE_HALF, EDGE_IN = 0.09, 0.13, 0.35  # m
FAINTEST = 0.15  # a line the model is less sure of than this is not drawn
PATH_HALF, RIM_HALF = 0.9, 0.06
SILENT = 0.3  # seconds without a word about the cars in the next lanes, after which nobody sees them any more
OTHERS = 1.45  # the cars ahead are drawn a little larger than life, or they would be specks on this screen
CYCLE = 64  # after this many things beside the road they repeat

AMBER = (255, 150, 30)
AMBER_LAMP = (255, 214, 120)
BRAKE = (255, 74, 52)
BEAM = (255, 236, 196)
HIGH_TORQUE = (255, 115, 0)  # the orange a lane line gets on the camera picture too
CAR_IN_THE_DARK = (150, 155, 180)
SAND, FOAM, SEA, GLITTER = (214, 158, 122), (255, 226, 208), (104, 66, 134), (255, 190, 124)
SNOW, LEAF = (236, 242, 255), (232, 128, 44)
RAIN, SPRAY, WET_AT_NIGHT = (196, 210, 236), (206, 216, 232), (92, 104, 142)
MIDDLE_LINE = (236, 190, 74)

SUN, GLOW, MOON_SIZE, MOON_GLOW = 12, 74, 7.5, 34  # px
STARS, FLAKES, LEAVES, GLINTS = 34, 70, 34, 60
DROPS, SPLASHES = 120, 36  # of rain, in the heaviest
MIRRORED = 1.15  # m of a car that the wet road shows
WET_FROM = int(AHEAD.searchsorted(-2.0))  # the sky in the road begins here, next to your car, and grows stronger from there
WET_UNTIL = (HORIZON + UP * FOCAL / (AHEAD[WET_FROM] - EYE)) / 240  # as a share of the screen from its top
LIGHT_STEP = 0.02  # the light changes slowly, and mixing its colors takes a while
SUN_STEP, RAIN_STEP, CLOUD_STEP = 0.15, 0.05, 0.02  # degrees, and the same for the rain and the clouds
REPAINT = 0.6  # seconds for another car to get its color
QUAD = np.array([[-1, -1], [-1, 1], [1, 1], [-1, -1], [1, 1], [1, -1]], np.float32)  # as two triangles
FULL = np.array([1.0, 1.0], np.float32)
SEEN_PARAM = "DrawnRoadSeen"

ROOM = 1.5  # m between a road that meets yours and what stands beside it
CLOSED = 9.0  # m past the end of your road, from where on things stand across it
UNSEEN = slice(int(AHEAD.searchsorted(SEEN, "right")), None)
PAST_SEEN, SEEN_ENDS = AHEAD[UNSEEN] - SEEN, np.array([SEEN, SEEN - 40])
DASH_AT = np.arange(DASHES) * EVERY - EVERY / 2
DASH_ENDS = np.arange(DASHES)[:, None] + np.array([0, 0, 1, 1, 0, 1]) * DASHES  # the two triangles of each one
DASH_SIDES = np.array([-1, 1, 1, 1, -1, -1])
EDGE_AT = np.concatenate([np.linspace(AHEAD[0], 30, 12), np.geomspace(30, 175, 14)[1:], AHEAD[-2:]])  # m, for edge lines with gaps


def rising(low: float, high: float, colors: list, stops: list[float]) -> Gradient:
  """From one height on the screen up to another, both as a share from the top. The polygons measure theirs from the bottom."""
  return Gradient((0.0, 1 - high), (0.0, 1 - low), colors, stops)


def packed(rgb: RGB) -> int:
  return int(rgb[0]) | int(rgb[1]) << 8 | int(rgb[2]) << 16


def pack(rgb: RGB, alpha: np.ndarray) -> np.ndarray:
  """One color with many strengths, as rl.cpu.triangles takes them."""
  return (np.clip(alpha * 255, 0, 255).astype(np.uint32) << 24) | np.uint32(packed(rgb))


def triangles(points: np.ndarray, colors: np.ndarray) -> None:
  rl.cpu.target_raylib()  # whatever raylib drew in between changed it
  rl.cpu.triangles(points, colors, rl.cpu.TRIANGLE_LIST)


def flecks(x: np.ndarray, y: np.ndarray, half_wide: np.ndarray, half_tall: np.ndarray, tint: RGB, alpha: np.ndarray) -> None:
  """Many small rectangles."""
  corners = np.stack([x, y], 1)[:, None] + QUAD * np.stack([half_wide, half_tall], 1)[:, None]
  triangles(corners.reshape(-1, 2).astype(np.float32), np.repeat(pack(tint, alpha), 6))


def spot(radius: float, scale: int, soft: bool) -> np.ndarray:
  """A white disc, or a glow that fades out."""
  size = round(2 * radius * scale)
  y, x = np.mgrid[:size, :size] + 0.5 - size / 2
  out = np.hypot(x, y)
  alpha = np.clip(1 - out / (size / 2), 0, 1) if soft else np.clip(size / 2 - out + 0.5, 0, 1)
  return np.ascontiguousarray(np.dstack([np.full((size, size, 3), 255, np.uint8), np.rint(255 * alpha).astype(np.uint8)]))


def things_of(world: World) -> list[Thing]:
  """Every thing in it, once."""
  return list({id(thing): thing for row in world.rows for thing in (*row.left, *row.right)}.values())


GRAY_SKY = "gray sky"  # the name of its picture


def paint_all(world: World, car: CarPicture, scale: int) -> dict[str, np.ndarray]:
  """Every picture it takes, by name."""
  pictures = {"backdrop": road_worlds.paint_backdrop(world, scale), "glow": spot(GLOW, scale, True), "disc": spot(SUN, scale, False)}
  for i, thing in enumerate(things_of(world)):
    pictures |= {f"thing {i} {height}": pixels for height, pixels in zip(SPRITE_HEIGHTS, thing.pictures(scale), strict=True)}
  if world.lights:
    pictures |= {f"lights {i}": pixels for i, pixels in enumerate(road_worlds.northern_lights(scale))}
  if world.earth:
    pictures["earth"] = road_worlds.paint_earth(scale)
  if world.by_day:
    pictures |= dict(zip(("clouds", GRAY_SKY), road_worlds.paint_clouds(scale), strict=True))
  for name, picture, sizes in (("car", car, (round(FOCAL / BACK),)), ("other", OTHER, OTHER_SCALES)):
    for size in sizes:
      painted, _ = paint(picture, size * scale)
      pictures |= {f"{name} {size}": painted.body, f"{name} {size} lights": painted.lights}
  for name, body in BODIES.items():
    pictures |= {f"{name} {size}": paint(in_color(body), size * scale)[0].body for size in OTHER_SCALES}
  return pictures


def draw_texture(texture: rl.Texture, x: float, y: float, wide: float, tall: float, tint: rl.Color) -> None:
  rl.draw_texture_pro(texture, rl.Rectangle(0, 0, texture.width, texture.height), rl.Rectangle(x, y, wide, tall), rl.Vector2(0, 0), 0.0, tint)


@dataclass(slots=True)
class Stroke:
  """A painted line without gaps."""
  where: np.ndarray  # m to the right, along AHEAD
  half: float  # m, half as wide as it is
  tint: RGB
  strength: float
  open_at: list[tuple[float, float]]  # from where to where there is none, in m ahead


class Follow:
  """Eases towards a value."""

  def __init__(self, seconds: float):
    self.x: float | None = None
    self._seconds = seconds

  def update(self, target: float, dt: float) -> float:
    self.x = target if self.x is None else self.x + (target - self.x) * (1 - math.exp(-dt / self._seconds))
    return self.x


class OtherCar:
  def __init__(self):
    self.ahead, self.side, self.there = Follow(0.12), Follow(0.15), 0.0
    self.speed = 0.0  # m/s faster than you
    self.paint: str | None = None  # its color, None until that is known
    self.before: str | None = None  # and the one it had
    self.painted = 1.0  # how much of it has the new one
    self._new = True

  def repaint(self, name: str | None) -> None:
    """A car that was known before it took this place has its color from the start."""
    if name is not None and name != self.paint:
      self.before, self.paint, self.painted = self.paint, name, float(self._new)
    self._new = False

  def update(self, place: tuple[float, float] | None, dt: float) -> None:
    """place is how far ahead it is and how far to the right, in meters."""
    if place is not None:
      if self.there < 0.02 or abs(place[1] - (self.side.x or 0.0)) > 2.5 or abs(place[0] - (self.ahead.x or 0.0)) > 15:
        self.ahead.x = self.side.x = None  # another car, so it does not slide over
        self.paint, self.painted, self._new = None, 1.0, True
      self.ahead.update(place[0], dt)
      self.side.update(place[1], dt)
    self.there = clamp01(self.there + (dt if place is not None else -dt) / 0.35)
    self.painted = min(1.0, self.painted + dt / REPAINT)


class Side:
  """What stands along one side of the road: which thing, how large and how far out, worked out once."""

  def __init__(self, things: tuple[Thing, ...], names: dict[int, int], seed: int):
    rng = np.random.default_rng(seed)
    which = rng.integers(len(things), size=CYCLE)
    size = np.array([things[i].size[0] for i in which]) + np.array([things[i].size[1] - things[i].size[0] for i in which]) * rng.random(CYCLE)
    self.away = np.array([things[i].away[0] for i in which]) + np.array([things[i].away[1] - things[i].away[0] for i in which]) * rng.random(CYCLE)
    self.names = [names[id(things[i])] for i in which]
    self.wide, self.tall = np.array([things[i].wide for i in which]) * size, np.array([things[i].tall for i in which]) * size


def uncovered(side: int, left: np.ndarray, right: np.ndarray, top: np.ndarray) -> list[tuple[int, float, float]]:
  """What is left to see of a row of buildings on one side of the road, nearest first: which one, and from where to where on the screen.
  The ones behind only show towards the road, unless they are taller."""
  seen: list[tuple[int, float, float]] = []
  cover: float | None = None  # up to here towards the road there are buildings, and all of them reach up to roof
  roof = 0.0
  for i in range(len(left)):
    x0, x1 = float(left[i]), float(right[i])
    if cover is not None and top[i] >= roof:
      x0, x1 = (max(x0, cover - 0.5), x1) if side < 0 else (x0, min(x1, cover + 0.5))
      if x1 - x0 < 1:
        continue
    seen.append((i, x0, x1))
    inner = float(right[i]) if side < 0 else float(left[i])
    if cover is None:
      cover, roof = inner, float(top[i])
    elif (inner > cover) == (side < 0):
      cover, roof = inner, max(roof, float(top[i]))
  return seen


class DrawnRoad(ModelRenderer):
  def __init__(self):
    super().__init__()
    self._made_of: tuple[str, str] | None = None  # the world and the car it is painted with
    self._gave_up = False
    ui_state.add_offroad_transition_callback(self._next_drive)
    self._pictures: PaintedPictures | None = None
    self._names: list[str] = []  # of the pictures, in the same order
    self._textures: dict[str, rl.Texture] = {}  # empty until they are painted
    self._kept: dict[str, np.ndarray] = {}  # the gray sky as it was painted
    self._gray_in: RGB | None = None  # the light the gray sky's own picture is in by now, if it is in any
    self._world, self._car = WORLDS[road_worlds.DEFAULT_WORLD], OTHER
    self._rows: list[tuple[Row, tuple[Side, Side]]] = []

    stars = star_field(gui_app.width, HORIZON * 1.9, STARS)
    self._star_corners = np.concatenate([QUAD * 0.85 * size + (at.x, at.y) for at, size, _ in stars]).astype(np.float32)
    self._star_phase = np.array([phase for _, _, phase in stars])
    self._bits = np.random.default_rng(6).random((max(2 * FLAKES, LEAVES, GLINTS, DROPS), 4))  # snow, leaves, rain, sunlight on the water

    self._others = [OtherCar(), OtherCar()]
    self._eye_side, self._push, self._brake, self._rain, self._clouds = Follow(0.55), Follow(0.45), Follow(0.08), Follow(2.5), Follow(6.0)
    self._x0 = 0.0  # the middle of the picture, in px
    self._travel = self._heading = 0.0
    self._last = float("-inf")
    self._lines: list[np.ndarray] = []
    self._edges: list[np.ndarray] = []
    self._way = self._lane = np.zeros_like(AHEAD)
    self._path_colors: Gradient | None = None
    self._side_roads = SideRoads()
    self._real, self._asks = RealLines(AHEAD), RoadAsks()
    self._next_lanes = NextLanes()
    self._next_cars: dict[int, OtherCar] = {}  # the same ones on the screen, by their number
    self._next_places: dict[int, tuple[float, float]] = {}  # m ahead and to the right, where those are going
    self._seen_at = 0.0  # when the radar or the camera last told about them
    self._side_points, self._side_x = np.empty((0, 2), np.float32), np.empty(0)  # everything about them on the screen, and how far ahead it is
    self._side_shown: list[int] = []  # the ones in view
    self._dark = self._night = 0.0
    self._light: Light | None = None  # what the colors are mixed for
    self._wet = 0.0  # how wet the road is
    self._shuffled = ""  # the world of this drive
    self._tint: dict[str, rl.Color] = {}
    self._things_tint: list[rl.Color] = []

  # ---- when it can be shown

  def ready(self) -> bool:
    """Whether it can take the place of the camera picture right now. Call it every frame while the switch is on."""
    try:
      # the same as what the lines on the camera picture wait for. Without a model that is running there is no road
      return (not self._gave_up and self._painted() and ui_state.received_since_started("modelV2") and
              ui_state.received_since_started("extrinsicsCalibration") and bool(ui_state.sm.alive["modelV2"]))
    except Exception:
      self._give_up()
      return False

  def _give_up(self) -> None:
    """Whatever it is, you get the camera picture for the rest of the drive."""
    cloudlog.exception("drawn road: could not draw it, so the camera picture is back")
    self._gave_up = True

  def _next_drive(self) -> None:
    self._gave_up, self._shuffled = False, ""

  def _world_name(self) -> str:
    name = ui_state.drawn_road_world
    if name != SHUFFLE:
      return name if name in WORLDS else road_worlds.DEFAULT_WORLD
    if not self._shuffled:
      self._shuffled, seen = road_worlds.next_world(ui_state.params.get(SEEN_PARAM))
      ui_state.params.put(SEEN_PARAM, seen)
    return self._shuffled

  def _painted(self) -> bool:
    car = detected_car()
    platform = str(car.carFingerprint) if car is not None else ""
    name = self._world_name()
    if (name, platform) != self._made_of:
      self._made_of = name, platform
      self._world, self._car = WORLDS[name], CAR_PICTURES.get(platform, OTHER)
      numbers = {id(thing): i for i, thing in enumerate(things_of(self._world))}
      self._rows = [(row, (Side(row.left, numbers, 4 * i), Side(row.right, numbers, 4 * i + 1))) for i, row in enumerate(self._world.rows)]
      self._light = None
      self._start_painting(self._world, self._car)
    if not self._textures and self._pictures is not None and (textures := self._pictures.textures()):
      self._textures = dict(zip(self._names, textures, strict=True))
    return bool(self._textures)

  def _start_painting(self, world: World, car: CarPicture) -> None:
    if self._pictures is not None:
      self._pictures.clear()
    names: list[str] = []  # its own, since the last ones may still be on their way
    kept: dict[str, np.ndarray] = {}

    def work(scale: int) -> list[np.ndarray]:
      painted = paint_all(world, car, scale)
      names.extend(painted)
      kept.update({name: pixels for name, pixels in painted.items() if name == GRAY_SKY})
      return list(painted.values())
    self._pictures, self._names, self._textures, self._kept, self._gray_in = PaintedPictures(work), names, {}, kept, None

  def _render(self, rect: rl.Rectangle):
    try:
      self._draw(rect)
    except Exception:
      self._give_up()

  # ---- from meters to the screen

  def _put(self, x, y) -> tuple[np.ndarray, np.ndarray]:
    zoom = FOCAL / (np.asarray(x) - EYE)
    return self._x0 + (np.asarray(y) - self._middle) * zoom, self._rect.y + HORIZON + UP * zoom

  @property
  def _middle(self) -> float:
    return self._eye_side.x or 0.0

  def _ribbon(self, left: np.ndarray, right: np.ndarray, first: int = 0, last: int | None = None) -> np.ndarray:
    """What is between two lines along the road."""
    zoom = self._zoom[first:last]
    y = self._heights[first:last]
    lx, rx = self._x0 + (left[first:last] - self._middle) * zoom, self._x0 + (right[first:last] - self._middle) * zoom
    n = len(y)
    points = np.empty((2 * n, 2), np.float32)
    points[:n, 0], points[:n, 1], points[n:, 0], points[n:, 1] = lx, y, rx[::-1], y[::-1]
    return points

  def _map_line_to_polygon(self, line: np.ndarray, y_off: float, z_off: float, max_idx: int, max_distance: float, allow_invert: bool = True) -> np.ndarray:
    """For what draws lines of its own on the road, from the edge of the picture as they expect it."""
    points = line[(line[:, 0] >= 0) & (line[:, 0] <= max_distance)]
    if len(points) < 2:
      return np.empty((0, 2), dtype=np.float32)
    (lx, y), (rx, _) = self._put(points[:, 0], points[:, 1] - y_off), self._put(points[:, 0], points[:, 1] + y_off)
    return np.concatenate([np.stack([lx, y], 1), np.stack([rx, y], 1)[::-1]]).astype(np.float32) - self._draw_offset()

  @staticmethod
  def _along(points: np.ndarray) -> np.ndarray:
    """A line of the model at the distances that are drawn: straight on behind the comma, and past what the model sees."""
    x, y = points[:, 0].astype(float), points[:, 1].astype(float)
    if len(x) < 8 or not np.isfinite(y).all():
      return np.zeros_like(AHEAD)
    out = np.interp(AHEAD, x, y)
    if x[0] > AHEAD[0]:
      near = AHEAD < x[0]
      out[near] = y[0] + (y[4] - y[0]) / max(x[4] - x[0], 1e-3) * (AHEAD[near] - x[0])
    y1, y0 = np.interp(SEEN_ENDS, x, y)
    out[UNSEEN] = y1 + (y1 - y0) / 40 * PAST_SEEN
    return out

  # ---- one frame

  def _draw(self, rect: rl.Rectangle) -> None:
    sm = ui_state.sm
    now = rl.get_time()
    since, self._last = now - self._last, now
    dt = min(0.1, max(0.0, since))
    if since > 0.5:  # it was not on the screen, so nothing slides over from where it was
      self._eye_side.x = self._push.x = self._brake.x = self._rain.x = self._clouds.x = None
      self._others, self._edges = [OtherCar(), OtherCar()], []
      self._side_roads.hide()
      self._real.hide()
      self._asks.hide()
      self._forget_next_lanes()

    if self._counter % 180 == 0:
      self._camera_offset = ui_state.params.get("CameraOffset", return_default=True) if ui_state.active_bundle else 0.0
    self._counter += 1

    model, car_state = sm["modelV2"], sm["carState"]
    model_updated = sm.updated["modelV2"]
    v = car_state.vEgo
    if model_updated or not self._edges:
      self._read_model(model)
    self._real.ease(dt)
    self._eye_side.update(float(np.interp(REAR, AHEAD, self._lane)), dt)  # it stays over the lane, so your car moves in it
    self._travel += v * dt
    ahead, here = AHEAD.searchsorted(40), AHEAD.searchsorted(0)
    self._heading += v * dt * float(self._way[ahead] - self._way[here]) * 2 / 40 ** 2  # the bend you are in
    self._push.update(float(np.clip(car_state.aEgo, -3, 2)), dt)
    self._brake.update(float(car_state.brakePressed or car_state.aEgo < -0.9), dt)
    self._torque_filter.update(-sm["carOutput"].actuatorsOutput.torque)
    self._visible = 1 - self._status.weight(UIStatus.DISENGAGED)
    self._x0 = rect.x + rect.width / 2
    self._zoom = FOCAL / (AHEAD - EYE)
    self._heights = rect.y + HORIZON + UP * self._zoom
    self._side_roads.update(v, dt, float(np.mean((self._edges[1] - self._edges[0])[here:ahead])) / 2)
    self._place_side_roads()
    rain = self._rain.update(ui_state.rain_watch.amount * self._world.air, dt)
    clouds = self._clouds.update(self._real_clouds(), dt)
    self._mix_colors(Light(ui_state.darkness, ui_state.sun, ui_state.sun_climbing, round(rain / RAIN_STEP) * RAIN_STEP,
                           round(clouds / CLOUD_STEP) * CLOUD_STEP))

    self._draw_sky(rect, now)
    self._draw_ground(rect, now)
    if self._wet > 0:
      self._draw_wet_road()
    self._draw_paint()
    if self._dark > 0.05:
      self._draw_beams()
    self._update_others(sm, dt)
    if model_updated:
      self._color_cars(now, model, v)
    if self._visible > 0.01:
      self._draw_way(model, model_updated)
      self.blendful.update(self, 0, MAX_DRAW_DISTANCE)
      self.blendful.draw(rect)
    for i, (row, sides) in enumerate(self._rows):
      for side, things, edge in zip((-1, 1), sides, self._edges, strict=True):
        self._draw_row(i, row, side, things, edge)
    self._draw_bars(sm, model, model_updated, v)
    self._draw_others(sm)
    if ui_state.drawn_road_car:
      self._draw_car(car_state, now)
    if self._world.falling and not (self._wet > 0.5):
      self._draw_falling(now)
    if self._wet > 0:
      self._draw_rain(now, v)

  def _read_model(self, model) -> None:
    self._update_raw_points(model)
    self._lines = [self._along(line.raw_points) for line in self._lane_lines]
    self._way = self._along(self._path.raw_points)
    self._lane = (self._lines[1] + self._lines[2]) / 2  # the middle of it
    left, right = (self._along(edge.raw_points) for edge in self._road_edges)
    if ui_state.real_lines:
      left, right = self._real.read(self._lines, self._lane_line_probs, [left, right], self._road_edge_stds, self._travel)
    else:
      self._real.hide()
    edges = [np.clip(left, self._way - ROAD_MOST, self._way - ROAD_LEAST), np.clip(right, self._way + ROAD_LEAST, self._way + ROAD_MOST)]
    self._edges = [old + (new - old) * EDGE_EASE for old, new in zip(self._edges, edges, strict=True)] if self._edges else edges

  # ---- the light

  def _same_light(self, light: Light) -> bool:
    old, darkness = self._light, light.darkness
    if old is None or (old.sun is None) != (light.sun is None) or old.climbing != light.climbing or (old.rain, old.clouds) != (light.rain, light.clouds):
      return False
    if old.sun is not None and light.sun is not None and abs(old.sun - light.sun) >= SUN_STEP and min(abs(old.sun), abs(light.sun)) < 10:
      return False
    return abs(darkness - old.darkness) < LIGHT_STEP and (darkness == old.darkness or 0 < darkness < 1)

  def _mix_colors(self, light: Light) -> None:
    if self._same_light(light):
      return
    self._light, darkness = light, light.darkness
    look = self._look = road_worlds.look_of(self._world, light)
    self._dark, self._night = clamp01(road_worlds.look_of(self._world, Light(darkness)).stars * 1.2), darkness
    self._wet = 0.0 if self._world.falling == "snow" else light.rain
    if self._wet > 0:
      self._pour(self._wet)
    backdrop, things = road_worlds.light_on(self._world, light)
    single, sheet = road_worlds.light_on_clouds(look)
    self._tint = {
      "top": color(mix(look.top, look.low, 0.15)), "low": color(look.low), "backdrop": color(backdrop),
      "ground": color(look.ground), "ground near": color(mix(look.ground, NIGHT_GROUND, 0.15 + 0.4 * clamp01(1.4 - look.height / 2))),
      "shoulder": color(mix(look.road, look.ground, 0.35)), "road": color(look.road), "edge": color(look.edge, 0.8),
      "sun glow": color(look.glow, 0.8 * look.shine), "sun": color(look.sun, 1 - 2 * max(light.rain, light.overcast)),
      "clouds": color(single, smooth((light.clouds - 0.05) / 0.25) * (1 - smooth((light.clouds - 0.6) / 0.35))), GRAY_SKY: color(sheet, light.overcast),
      "moon glow": color(MOONLIGHT, 0.25 * smooth((look.stars - 0.6) / 0.3)), "moon": color(MOON, smooth((look.stars - 0.6) / 0.3)),
      "car": color(road_worlds.in_light(self._world, light, mix(WHITE, CAR_IN_THE_DARK, self._dark))),
      **{name: color(self._shade(tint)) for name, tint in (("sand", SAND), ("foam", FOAM), ("sea", SEA))},
    }
    # what is further away takes on the color of the sky
    self._things_tint = [color(mix(things, mix(look.low, WHITE, 0.3), 0.5 * step / 3)) for step in range(4)]
    self._dash = mix(look.dash, WHITE, 0.3)
    self._yellow = mix((0, 0, 0), MIDDLE_LINE, max(self._dash) / 255)  # paint shines in the headlights, so as bright as the white
    self._beam = [rising(0.52, (HORIZON + 13) / gui_app.height, [color(BEAM, strength * self._dark), color(BEAM, 0)], [0.0, 1.0])
                  for strength in (0.24, 0.20, 0.16)]
    shine = mix(mix(look.low, WHITE, 0.15), WET_AT_NIGHT, 0.45 * self._dark)
    self._sheen = rising(WET_UNTIL, HORIZON / gui_app.height, [color(shine, 0), color(shine, 0.6 * self._wet)], [0.0, 1.0])

  def _real_clouds(self) -> float:
    """How much of the sky the clouds cover. In the dark nobody sees them."""
    seen = ui_state.road_camera.clouds if ui_state.real_sky and self._world.by_day else None
    return seen * (1 - clamp01((ui_state.darkness - 0.5) / 0.4)) if seen is not None else 0.0

  def _shade(self, tint: RGB) -> RGB:
    dark = road_worlds.IN_THE_DARK
    return mix(tint, (tint[0] * dark[0] / 255, tint[1] * dark[1] / 255, tint[2] * dark[2] / 255), self._night)

  # ---- the sky and the ground

  def _draw_sky(self, rect: rl.Rectangle, now: float) -> None:
    look, tint, world, horizon = self._look, self._tint, self._world, int(rect.y + HORIZON)
    rl.draw_rectangle_gradient_v(int(rect.x), int(rect.y), int(rect.width), horizon - int(rect.y) + 1, tint["top"], tint["low"])
    if look.stars > 0.02:  # all of them in one go, as small squares that twinkle
      alpha = look.stars * (0.55 + 0.45 * np.sin(now * 2.2 + self._star_phase))
      triangles(self._star_corners + np.array([rect.x, rect.y], np.float32), np.repeat(pack(WHITE, alpha), 6))
    swing = self._heading * FOCAL  # everything far away turns with the road
    if world.moon and tint["moon"].a > 0:
      x, y = self._x0 + 128 - swing, rect.y + 19
      self._draw_spot("glow", x, y, MOON_GLOW, tint["moon glow"])
      self._draw_spot("disc", x, y, MOON_SIZE, tint["moon"])
    if look.shine > 0.02:  # it stays for a while after the sun is gone
      x, y = self._x0 + world.sun - swing, horizon + 13 - 11 * look.height
      self._draw_spot("glow", x, min(y, horizon + 6.0), GLOW, tint["sun glow"], horizon + 1)
      if look.height > -0.45:
        self._draw_spot("disc", x, y, SUN, tint["sun"])
    if world.earth:
      draw_texture(self._textures["earth"], self._x0 + 96 - swing % ROUND, rect.y + 4, 30, 30, tint["backdrop"])
    if world.lights:
      for i, (drift, pulse) in enumerate(((5.0, 0.5), (-7.0, 0.37))):
        strength = 0.78 + 0.22 * math.sin(now * pulse + 2 * i)
        self._draw_around(rect, f"lights {i}", swing * 0.8 + now * drift, rect.y + 2 - 6 * i, LIGHTS_HIGH, color(WHITE, strength))
    for name, drift in ((GRAY_SKY, 1.2), ("clouds", 0.8)):  # px a second
      if world.by_day and tint[name].a > 0:
        light = self._light_up_the_gray(tint[name]) if name == GRAY_SKY else tint[name]
        self._draw_around(rect, name, swing + now * drift, horizon - CLOUDS_HIGH + 1, CLOUDS_HIGH, light)
    self._draw_around(rect, "backdrop", swing, horizon - HIGH + 1, HIGH, tint["backdrop"])

  def _light_up_the_gray(self, tint: rl.Color) -> rl.Color:
    """What to tint it with. A sky that is all gray stays that way for long, and a picture that needs no tint is drawn several times as fast.
    So then the picture itself gets the light."""
    rgb: RGB | None = (tint.r, tint.g, tint.b) if tint.a == 255 else None
    if rgb != self._gray_in:
      pixels = self._kept[GRAY_SKY]
      if rgb is not None:
        pixels = (pixels * np.array((*rgb, 255), np.uint16) // 255).astype(np.uint8)
      rl.update_texture(self._textures[GRAY_SKY], pixels)
      self._gray_in = rgb
    return tint if rgb is None else rl.WHITE

  def _draw_spot(self, name: str, x: float, y: float, radius: float, tint: rl.Color, until: float = math.inf) -> None:
    """Nothing of it below until, where something else is drawn over it anyway."""
    if tint.a and -radius < x - self._rect.x < self._rect.width + radius:
      texture, share = self._textures[name], min(1.0, (until - y + radius) / (2 * radius))
      rl.draw_texture_pro(texture, rl.Rectangle(0, 0, texture.width, share * texture.height),
                          rl.Rectangle(x - radius, y - radius, 2 * radius, share * 2 * radius), rl.Vector2(0, 0), 0.0, tint)

  def _draw_around(self, rect: rl.Rectangle, name: str, turn: float, y: float, tall: float, tint: rl.Color) -> None:
    """The part of a picture all the way around that is in view, in one or two pieces."""
    texture = self._textures[name]
    scale, start, left = texture.width / ROUND, (turn + (ROUND - rect.width) / 2) % ROUND, 0.0
    while left < rect.width:
      wide = min(rect.width - left, ROUND - start)
      rl.draw_texture_pro(texture, rl.Rectangle(start * scale, 0, wide * scale, texture.height), rl.Rectangle(rect.x + left, y, wide, tall),
                          rl.Vector2(0, 0), 0.0, tint)
      left, start = left + max(wide, 0.01), 0.0

  def _draw_ground(self, rect: rl.Rectangle, now: float) -> None:
    tint, top = self._tint, int(rect.y + HORIZON)
    rl.draw_rectangle_gradient_v(int(rect.x), top, int(rect.width), int(rect.y + rect.height) - top + 1, tint["ground"], tint["ground near"])
    left, right = self._edges
    if self._world.sea:
      self._draw_sea(rect, right, now)
    shapes, look = self._side_roads.shapes, self._look
    if self._side_shown:
      ground, seen = look.ground, self._side_roads.seen
      dim = max(0.0, 1 - sum(abs(a - b) for a, b in zip(look.road, ground, strict=True)) / 60)  # as dark as the ground: it needs an edge
      shoulder, road = (color(mix(ground, there, seen)) for there in (mix(mix(look.road, ground, 0.35), look.edge, 0.22 * dim), look.road))
      for i in self._side_shown:
        draw_polygon(rect, self._side_points[shapes.shoulders[i]], shoulder)
    zoom, heights = self._zoom, self._heights
    if self._side_roads.end is not None:
      if self._side_roads.seen < 1:  # what is about to go, or on its way back
        draw_polygon(rect, self._ribbon(left, right), color(mix(look.road, look.ground, self._side_roads.seen)))
      self._stop_at_end()
    real, rim = self._real, tint["shoulder"]
    if (paved := max(real.strip)) > 0:  # a wide one is pavement, not just a soft edge
      rim = color(mix(mix(look.road, look.ground, 0.35), mix(look.road, look.edge, 0.12), paved))
    draw_polygon(rect, self._ribbon(left - 0.5, right + 0.5), rim)
    for i in self._side_shown:
      draw_polygon(rect, self._side_points[shapes.surfaces[i]], road)
    # with a shoulder the road for the lanes goes up to the last line
    left, right = (edge + side * strip * wide for edge, side, strip, wide in zip(self._edges, (1, -1), real.strip, real.shoulder, strict=True))
    draw_polygon(rect, self._ribbon(left, right), tint["road"])
    self._zoom, self._heights = zoom, heights

  def _place_side_roads(self) -> None:
    """The roads that meet yours, hung onto the road the camera sees."""
    roads, shapes = self._side_roads, self._side_roads.shapes
    self._side_shown = []
    if not roads.there:
      return
    self._side_x = x = np.maximum(shapes.along - roads.moved, AHEAD[0])
    self._side_points = np.stack(self._put(x, np.interp(x, AHEAD, (self._edges[0] + self._edges[1]) / 2) + shapes.side), 1).astype(np.float32)
    self._side_shown = [i for i, part in enumerate(shapes.surfaces) if x[part].max() > AHEAD[0] and x[part].min() < FAR + 50]

  def _stop_at_end(self) -> None:
    """From here on, what is drawn along your road stops at the one across."""
    end = self._side_roads.end
    if end is not None:
      self._zoom = FOCAL / (np.minimum(AHEAD, max(end, AHEAD[0] + 0.1)) - EYE)
      self._heights = self._rect.y + HORIZON + UP * self._zoom

  @property
  def _limit(self) -> float:
    """m ahead, up to where your road has lines."""
    end = self._side_roads.end
    return end if end is not None and self._side_roads.seen > 0.5 else math.inf

  def _draw_wet_road(self) -> None:
    """The sky in the road, more of it the further away."""
    for i in self._side_shown:
      draw_polygon(self._rect, self._side_points[self._side_roads.shapes.surfaces[i]], gradient=self._sheen)
    left, right = self._edges
    zoom, heights = self._zoom, self._heights
    self._stop_at_end()
    draw_polygon(self._rect, self._ribbon(left, right, WET_FROM), gradient=self._sheen)
    self._zoom, self._heights = zoom, heights

  def _beyond(self, rect: rl.Rectangle, line: np.ndarray) -> np.ndarray:
    """Everything to the right of a line."""
    points = np.empty((len(AHEAD) + 2, 2), np.float32)
    points[:-2, 0], points[:-2, 1] = self._x0 + (line - self._middle) * self._zoom, self._heights
    points[-2:] = (rect.x + rect.width + 2, points[-3, 1]), (rect.x + rect.width + 2, rect.y + rect.height)
    return points

  def _draw_sea(self, rect: rl.Rectangle, right: np.ndarray, now: float) -> None:
    wash = 0.7 * math.sin(now * 0.9)
    draw_polygon(rect, self._beyond(rect, right + 0.4), self._tint["sand"])
    draw_polygon(rect, self._beyond(rect, right + 4.4 + wash), self._tint["foam"])
    draw_polygon(rect, self._beyond(rect, right + 5.0 + wash), self._tint["sea"])
    across, down, phase = self._bits[:GLINTS, 1] - 0.5, self._bits[:GLINTS, 0] ** 1.6, self._bits[:GLINTS, 2] * 20
    y = rect.y + HORIZON + 2 + down * 62
    x = self._x0 + self._world.sun - self._heading * FOCAL + across * (30 + 110 * down) + 70 * down
    shore = self._beyond(rect, right + 6.0)[:-2]
    alpha = np.where(x - 9 > np.interp(y, shore[::-1, 1], shore[::-1, 0]), 0.9 * (0.5 + 0.5 * np.sin(now * 3 + phase)), 0) * (1 - 0.5 * self._night)
    flecks(x, y, 3 + 8 * down, 0.7 + 0.6 * down, mix(GLITTER, MOONLIGHT, self._night), alpha)

  # ---- the road

  def _draw_paint(self) -> None:
    real, strokes = self._real, self._strokes()
    if self._side_shown:
      self._draw_open(strokes)
    else:
      for stroke in strokes:
        draw_polygon(self._rect, self._ribbon(stroke.where - stroke.half, stroke.where + stroke.half), color(stroke.tint, stroke.strength))
    there = [i for i, prob in enumerate(self._lane_line_probs) if prob >= FAINTEST and real.solid[i] < 1]
    if not there:
      return
    start = DASH_AT - self._travel % EVERY
    x = np.concatenate([np.maximum(start, AHEAD[0]), np.maximum(start + DASH, AHEAD[0] + 0.01)])  # where each one starts, and then where each one ends
    zoom = FOCAL / (x - EYE)
    middle = np.array([np.interp(x, AHEAD, self._lines[i]) for i in there])
    middle = self._x0 + (middle - self._middle) * zoom
    corners = np.empty((len(there), DASHES, 6, 2), np.float32)
    corners[..., 0] = middle[:, DASH_ENDS] + (LINE_HALF * zoom)[DASH_ENDS] * DASH_SIDES
    corners[..., 1] = (self._rect.y + HORIZON + UP * zoom)[DASH_ENDS]
    fade = np.minimum((150 - x[:DASHES]) / 90, 1.0)  # the last one is at 146 m
    if self._side_shown:  # not across a junction
      for first, last in self._across:
        fade = np.where((x[DASHES:] > first) & (x[:DASHES] < last), 0, fade)
    strengths = fade * np.array([[self._line_strength(i) * (1 - real.solid[i])] for i in there])
    colors = (strengths * 255).astype(np.uint32) << 24 | np.array([[packed(self._line_tint(i))] for i in there], np.uint32)
    triangles(corners.reshape(-1, 2), np.repeat(colors.ravel(), 6))

  def _line_strength(self, line: int) -> float:
    return min(1.0, float(self._lane_line_probs[line]) * 1.15)

  @property
  def _across(self) -> list[tuple[float, float]]:
    """Where the lines between the lanes stop: at junctions, and where your road ends."""
    return [*self._open(self._side_roads.shapes.crossings), (self._limit - 1, math.inf)]

  def _strokes(self) -> list[Stroke]:
    """The lines without gaps: one along each edge of the road, or the last line if that one is known to be it, and the solid ones in between."""
    real, strokes = self._real, []
    gaps = [[*self._open(gaps), (self._limit, math.inf)] for gaps in self._side_roads.shapes.gaps] if self._side_shown else [[], []]
    for edge, side, last, strip, wide, open_at in zip(self._edges, (1, -1), real.last, real.strip, real.shoulder, gaps, strict=True):
      tint = mix(self._look.edge, self._line_tint(last), strip) if strip > 0 and last is not None else self._look.edge
      strokes.append(Stroke(edge + side * (EDGE_IN + strip * (wide - EDGE_IN)), EDGE_HALF, tint, 0.8, open_at))
    between = self._across if self._side_shown else []
    for i, solid in enumerate(real.solid):
      strength = solid * self._line_strength(i) * (1 - real.strip[real.last.index(i)] if i in real.last else 1)
      if strength > 0.02 and self._lane_line_probs[i] >= FAINTEST:
        strokes.append(Stroke(self._lines[i], LINE_HALF, self._line_tint(i), strength, between))
    return strokes

  def _open(self, stretches: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """As far as you got: from where to where, in meters ahead."""
    moved = self._side_roads.moved
    return [(start - moved, stop - moved) for start, stop in stretches]

  def _draw_open(self, strokes: list[Stroke]) -> None:
    """The lines without gaps, open where another road meets yours, and the lines on those."""
    roads = self._side_roads
    ends = np.array([end for stroke in strokes for gap in stroke.open_at for end in gap])
    x = np.unique(np.concatenate([EDGE_AT, ends[(ends > AHEAD[0]) & (ends < AHEAD[-1])]]))
    middle = (x[:-1] + x[1:]) / 2
    where, half = np.stack([np.interp(x, AHEAD, stroke.where) for stroke in strokes]), np.array([[stroke.half] for stroke in strokes])
    closed = np.stack([np.all([(middle < start) | (middle > stop) for start, stop in stroke.open_at], 0) for stroke in strokes])
    (left, height), (right, _) = self._put(x, where - half), self._put(x, where + half)
    corners = np.empty((*where.shape, 2, 2), np.float32)  # stroke, point, side, x or y
    corners[..., 0, 0], corners[..., 1, 0], corners[..., 1] = left, right, height[:, None]
    pieces = np.concatenate([corners[:, :-1], corners[:, 1:]], 2)[closed]
    tints = np.concatenate([pack(stroke.tint, np.array([stroke.strength])) for stroke in strokes])
    paint = roads.shapes.paint
    x = self._side_x[paint]
    fade = np.clip((130 - x) / 70, 0, 1) * (x > AHEAD[0]) * 0.9 * roads.seen
    yellow = pack(mix(self._shade(MIDDLE_LINE), self._look.road, 0.1), fade)
    triangles(np.concatenate([pieces[:, [0, 1, 3, 0, 3, 2]].reshape(-1, 2), self._side_points[paint]]),
              np.concatenate([np.repeat(tints, closed.sum(1) * 6), np.where(roads.shapes.yellow, yellow, pack(self._look.edge, fade))]))

  def _line_tint(self, line: int) -> RGB:
    """The line on the side it steers to turns orange when it is close to all it can do, as on the camera picture."""
    torque, yellow = self._torque_filter.x, self._real.yellow[line]
    tint = mix(self._dash, self._yellow, yellow) if yellow > 0 else self._dash
    if line not in (1, 2) or abs(torque) <= 0.6 or (line == 1) != (torque > 0):
      return tint
    return mix(tint, HIGH_TORQUE, float(np.interp(abs(torque), [0.6, 0.8], [0.0, 1.0])) * self._visible)

  def _draw_beams(self) -> None:
    first, last = int(AHEAD.searchsorted(0.0)) if ui_state.drawn_road_car else 0, int(AHEAD.searchsorted(62.0))
    spread = 0.9 + 0.10 * np.maximum(AHEAD, 0)
    way = np.interp(AHEAD, [REAR, 60], [0.0, float(np.interp(60, AHEAD, self._way)) * 0.55])
    for wide, gradient in zip((1.0, 0.72, 0.45), self._beam, strict=True):
      draw_polygon(self._rect, self._ribbon(way - spread * wide, way + spread * wide, first, last), gradient=gradient)

  def _draw_way(self, model, model_updated: bool) -> None:
    """Where the car is headed, in the colors it has on the camera picture."""
    lead = self._others[0]
    way, first = self._way, int(AHEAD.searchsorted(0.5))
    if not ui_state.drawn_road_car:  # nothing covers where it begins, so it comes from under you
      way, first = np.where(AHEAD < 0, 0.0, way), 0
    reach = min(110.0, lead.ahead.x + 1.0) if lead.there > 0.5 and lead.ahead.x is not None else 110.0
    last = max(first + 2, int(AHEAD.searchsorted(min(reach, self._limit))) + 1)
    band = self._ribbon(way - PATH_HALF, way + PATH_HALF, first, last)
    draw_polygon(self._rect, band, gradient=self._way_colors(band, model, model_updated, first, last))
    who = self._status.color(LANE_LINE_COLORS)  # the two lines of your lane have this color on the camera picture
    rim = rl.Color(who.r, who.g, who.b, round(200 * self._visible))
    for side in (-1, 1):
      line = way + side * PATH_HALF
      draw_polygon(self._rect, self._ribbon(line - RIM_HALF, line + RIM_HALF, first, last), rim)

  def _way_colors(self, band: np.ndarray, model, model_updated: bool, first: int, last: int) -> Gradient:
    if ui_state.rainbow_path:
      gradient = self.rainbow_path.get_gradient()
    elif ui_state.has_longitudinal_control:  # green to speed up, red to slow down
      if model_updated or self._path_colors is None:
        speeding_up = self._acceleration_x
        x = self._path.raw_points[:, 0]
        self._acceleration_x = np.interp(AHEAD[first:last], x, speeding_up) if len(x) == len(speeding_up) and len(x) else np.zeros(last - first)
        self._path.projected_points = band - self._draw_offset()
        self._update_path_gradient()
        self._path_colors = self._path_gradient if len(self._path_gradient.colors) > 1 else STOCK_PATH_GRADIENT
      assert self._path_colors is not None
      gradient = self._path_colors
    else:
      strengths = zip(STOCK_PATH_GRADIENT.colors, (120, 110, 50), strict=True)
      gradient = rising(0.62, HORIZON / self._rect.height, [rl.Color(c.r, c.g, c.b, a) for c, a in strengths], [0.0, 0.5, 1.0])
    return _faded(gradient, self._visible)

  # ---- beside the road

  def _draw_row(self, number: int, row: Row, side: int, things: Side, edge: np.ndarray) -> None:
    """Nothing stands on a road that meets yours, and where yours ends, the row closes behind it."""
    rect, roads = self._rect, self._side_roads
    n = math.ceil((self._travel + EYE + 6.5) / row.every) + np.arange(int(FAR / row.every))
    x, i = n * row.every - self._travel, n % CYCLE
    zoom = FOCAL / (x - EYE)
    y = np.interp(x, AHEAD, edge) + side * things.away[i]
    if self._limit < FAR:
      middle = np.interp(x, AHEAD, (self._edges[0] + self._edges[1]) / 2)
      y = np.where(x > self._limit + CLOSED, middle + side * (0.5 * things.wide[i] if row.solid else 0.55 * things.away[i]), y)
    px = self._x0 + (y - self._middle) * zoom
    foot = rect.y + HORIZON + (UP + 0.05) * zoom
    wide, tall = things.wide[i] * zoom, things.tall[i] * zoom
    left, right = px - wide / 2, px + wide / 2
    in_view = (right > rect.x) & (left < rect.x + rect.width)
    if roads.there:
      in_view &= ~roads.blocked(number, side, n, x, things.away[i], things.wide[i], ROOM)
    seen = np.flatnonzero(in_view)
    if row.solid:
      parts = [(int(seen[k]), x0, x1) for k, x0, x1 in uncovered(side, left[seen], right[seen], (foot - tall)[seen])]
    else:
      parts = [(int(k), float(left[k]), float(right[k])) for k in seen]
    scale = screen_scale()
    for k, x0, x1 in reversed(parts):  # the far ones first
      high = float(tall[k])
      size = next((size for size in SPRITE_HEIGHTS if size >= 0.8 * high), SPRITE_HEIGHTS[-1])
      texture = self._textures[f"thing {things.names[i[k]]} {size}"]
      across = texture.width / float(wide[k])
      tint = self._things_tint[min(3, max(0, int((x[k] - 45) / 30)))]
      rl.draw_texture_pro(texture, rl.Rectangle((x0 - float(left[k])) * across, 0, (x1 - x0) * across, size * scale),
                          rl.Rectangle(x0, float(foot[k]) - high, x1 - x0, high), rl.Vector2(0, 0), 0.0, tint)

  # ---- the cars

  def _update_others(self, sm, dt: float) -> None:
    radar = sm["radarState"] if sm.valid["radarState"] else None
    leads = [lead if lead.present else None for lead in (radar.leadOne, radar.leadTwo)] if radar is not None else [None, None]
    if leads[0] is not None and leads[1] is not None and abs(leads[0].dRel - leads[1].dRel) < 3:
      leads[1] = None  # both can be the same car
    self._leads = leads
    for car, lead in zip(self._others, leads, strict=True):
      car.update((lead.dRel, self._camera_offset - lead.yRel) if lead is not None else None, dt)
      car.speed = lead.vRel if lead is not None else 0.0
    self._update_next_lanes(sm, radar, dt)
    # braking disengages without making openpilot unavailable
    self._available = sm["selfdriveState"].enabled or sm["selfdriveState"].engageable or sm["carState"].brakePressed
    self.has_lead = bool(ui_state.has_longitudinal_control and self._available and (leads[0] is not None or leads[1] is not None))

  def _color_cars(self, now: float, model, v: float) -> None:
    """Everywhere else it is where a car is on the screen, here it is where the camera sees it."""
    places: list[Place] = [(lead.dRel + RADAR_TO_CAMERA, -lead.yRel, lead.vRel) for lead in self._leads if lead is not None]
    places += [(ahead + RADAR_TO_CAMERA, side - self._camera_offset, self._next_cars[number].speed)
               for number, (ahead, side) in self._next_places.items() if number in self._next_cars]
    self._asks.ask(now, model, [line.raw_points for line in self._lane_lines], self._lane_line_probs, self._travel, v, places)
    for car in (*self._others, *self._next_cars.values()):
      if car.ahead.x is not None and car.side.x is not None and car.there > 0:
        car.repaint(self._asks.paint_at(now, car.ahead.x + RADAR_TO_CAMERA, car.side.x - self._camera_offset))

  def _forget_next_lanes(self) -> None:
    self._next_lanes.forget()
    self._next_cars, self._next_places = {}, {}

  def _seen_ahead(self, sm) -> list[Point] | None:
    """What the radar follows, or the camera in a car whose radar does not tell. None when there is nothing new."""
    if ui_state.camera_cars.on:
      seen = ui_state.camera_cars.take()
    elif sm.updated["radarTracks"]:
      seen = [(p.dRel, p.yRel, p.vRel) for p in sm["radarTracks"].points] if sm.valid["radarTracks"] else []
    else:
      return None
    return None if seen is None else [(ahead + RADAR_TO_CAMERA, self._camera_offset - left, speed) for ahead, left, speed in seen]

  def _update_next_lanes(self, sm, radar, dt: float) -> None:
    if not ui_state.next_lanes:
      if self._next_cars:
        self._forget_next_lanes()
      return
    points = self._seen_ahead(sm)
    if points is None and self._last - self._seen_at > SILENT:
      points = []  # it does not see them any more
    if points is not None:
      since, self._seen_at = self._last - self._seen_at, self._last
      leads = [(lead.dRel + RADAR_TO_CAMERA, self._camera_offset - lead.yRel) for lead in (radar.leadOne, radar.leadTwo) if lead.present] if radar else []
      self._next_lanes.update(points, leads, float(sm["carState"].vEgo), min(0.3, since), Road(AHEAD, self._lane, *self._edges))
    if points is not None or sm.updated["modelV2"]:
      cars = self._next_lanes.cars
      middle = np.interp([car.ahead for car in cars], AHEAD, self._lane).tolist() if cars else []
      self._next_places = {car.number: (car.ahead - RADAR_TO_CAMERA, place + car.off) for car, place in zip(cars, middle, strict=True)}
      for car in cars:
        self._next_cars.setdefault(car.number, OtherCar()).speed = car.speed
    for number, shown in list(self._next_cars.items()):
      shown.update(self._next_places.get(number), dt)
      if shown.there <= 0:
        del self._next_cars[number]

  def lead_bar(self, d_rel: float, y_rel: float) -> np.ndarray:
    x, y = d_rel + RADAR_TO_CAMERA, self._camera_offset - y_rel
    return self._bar(x, y - 0.95 * OTHERS, y + 0.95 * OTHERS)

  def _bar(self, x: float, left: float, right: float) -> np.ndarray:
    """A line across the road."""
    (x0, x1), (y, _) = self._put(np.array([x, x]), np.array([left, right]))
    thick = max(1.6, 0.14 * FOCAL / (x - EYE))
    return np.array([[x0, y], [x1, y], [x1, y + thick], [x0, y + thick]], np.float32)

  def _draw_bars(self, sm, model, model_updated: bool, v: float) -> None:
    """The white lines the camera picture has where sunnypilot has the gas and brakes: behind the cars ahead, and where it plans to stop."""
    if not ui_state.has_longitudinal_control:
      return
    opacity = (0.8 - 0.4 * (1 - self._visible)) if self._available else 0.0
    for car in self._others:
      if car.there > 0.02 and car.ahead.x is not None and car.side.x is not None and opacity:
        draw_polygon(self._rect, self.lead_bar(car.ahead.x, self._camera_offset - car.side.x), color(WHITE, opacity * smooth(car.there)))
    stop = self._stop_point
    planning = stop.update(model, model_updated, v, [lead.dRel + RADAR_TO_CAMERA for lead in self._leads if lead is not None])
    x = stop.d + RADAR_TO_CAMERA
    stop.fade_filter.update(opacity + 0.2 if self._available and planning and x < MAX_DRAW_DISTANCE else 0.0)
    if stop.fade_filter.x > 0.02:
      way = float(np.interp(x, AHEAD, self._way))
      sides = [float(np.interp(x, AHEAD, self._lines[i])) if self._lane_line_probs[i] > LANE_LINE_PROB else way + side
               for i, side in zip((1, 2), LANE_EDGES, strict=True)]
      draw_polygon(self._rect, self._bar(x, *sides), color(WHITE, stop.fade_filter.x))

  def _draw_sprite(self, bodies: list[tuple[str, float]], lights: str, x: float, y: float, meter: float, alpha: float, lamps: float) -> None:
    """bodies are its paint, or two of them while it changes, each with how strong it is."""
    place = x - WIDE * meter / 2, y - (TALL - BELOW) * meter, WIDE * meter, TALL * meter
    tint = self._tint["car"]
    for name, strength in bodies:
      draw_texture(self._textures[name], *place, rl.Color(tint.r, tint.g, tint.b, int(255 * alpha * strength)))
    draw_texture(self._textures[lights], *place, color((255 * lamps, 255 * lamps, 255 * lamps), alpha))

  def _draw_mirrored(self, name: str, lamp: tuple[float, float], x: float, y: float, meter: float, alpha: float, lit: float, tint: RGB) -> None:
    """What the wet road shows of a car: its lower part upside down, and its lights as long streaks."""
    texture, car = self._textures[name], self._tint["car"]
    per_meter = texture.height / TALL
    from_top, tall = (TALL - BELOW - MIRRORED) * per_meter, MIRRORED * per_meter
    shown = rl.Color(car.r, car.g, car.b, int(255 * 0.30 * self._wet * alpha))
    rl.draw_texture_pro(texture, rl.Rectangle(0, from_top, texture.width, -tall),
                        rl.Rectangle(x - WIDE * meter / 2, y, WIDE * meter, 0.8 * MIRRORED * meter), rl.Vector2(0, 0), 0.0, shown)
    if lit > 0.03:
      wide, long = 0.62 * meter, 1.35 * meter
      for side in (-1, 1):
        draw_texture(self._textures["glow"], x + side * lamp[0] * meter - wide / 2, y - 0.15 * meter, wide, long, color(tint, 0.9 * lit * self._wet * alpha))

  def _draw_spray(self, x: float, y: float, meter: float, v: float, now: float, alpha: float) -> None:
    """Water that the tires throw up."""
    strength = 0.34 * self._wet * clamp01((v - 5) / 20) * alpha
    if strength > 0.02 and meter > 5:
      tint = color(mix(SPRAY, WET_AT_NIGHT, 0.6 * self._dark), strength)
      for side in (-1, 1):
        drift = 0.06 * math.sin(now * 17 + 2 * side)
        self._draw_spot("glow", x + side * (0.82 + drift) * meter, y - 0.10 * meter, (0.62 + drift) * meter, tint)

  def _draw_glow(self, lamp: tuple[float, float], x: float, y: float, meter: float, tint: rl.Color, size: float, sides=(-1, 1)) -> None:
    for side in sides:
      self._draw_spot("glow", x + side * lamp[0] * meter, y - lamp[1] * meter, size * meter, tint)

  def _draw_others(self, sm) -> None:
    cars = [(car, lead is not None and lead.aLeadK < -1.0) for car, lead in zip(self._others, self._leads, strict=True)]
    cars += [(car, False) for car in self._next_cars.values()]  # a radar does not see brake lights
    v = float(sm["carState"].vEgo)
    for car, slowing in sorted(cars, key=lambda one: -(one[0].ahead.x or 0.0)):  # the far ones first
      if car.there >= 0.02 and car.ahead.x is not None:
        self._draw_other(car, slowing, v + car.speed)

  def _draw_other(self, car: OtherCar, slowing: bool, v: float) -> None:
    assert car.ahead.x is not None and car.side.x is not None
    x = max(car.ahead.x, 2.5) + RADAR_TO_CAMERA
    px, py = (float(p) for p in self._put(x, car.side.x))
    meter, alpha = FOCAL / (x - EYE) * OTHERS, smooth(car.there)
    paint, before = (car.paint or "other", car.before or "other") if ui_state.real_colors else ("other", "other")
    if self._wet > 0:
      lit = 0.6 if slowing else 0.35 * max(self._dark, self._wet)
      self._draw_mirrored(f"{paint} {OTHER_SCALES[-1] if meter > 14 else OTHER_SCALES[1]}", OTHER.lamp, px, py, meter, alpha, lit, BRAKE if slowing else RED)
    draw_texture(self._textures["disc"], px - 1.1 * meter, py - 0.11 * meter, 2.2 * meter, 0.22 * meter, color((0, 0, 0), 0.42 * alpha))  # its shadow
    size = next((size for size in OTHER_SCALES if size >= 0.95 * meter), OTHER_SCALES[-1])
    bodies = [(f"{paint} {size}", 1.0)] if car.painted >= 1 or paint == before else [(f"{before} {size}", 1.0), (f"{paint} {size}", smooth(car.painted))]
    self._draw_sprite(bodies, f"other {size} lights", px, py, meter, alpha, 1.0 if slowing or self._dark > 0.3 else 0.62)
    if self._wet > 0:
      self._draw_spray(px, py, meter, v, self._last, alpha)
    glow = 0.26 * self._dark * smooth((meter - 7) / 3)  # further off it is too small to see
    if slowing or glow > 0.01:
      strength = max(0.55 * slowing, glow) * alpha
      self._draw_glow(OTHER.lamp, px, py, meter, color(BRAKE if slowing else RED, strength), 0.8 if slowing else 0.55)

  def _draw_car(self, car_state, now: float) -> None:
    push, braking, dark, lamp = self._push.x or 0.0, self._brake.x or 0.0, self._dark, self._car.lamp
    x = REAR + 0.32 * push  # it pulls ahead a little when you speed up, and comes back when you brake
    px, py = (float(p) for p in self._put(x, 0.0))
    meter = FOCAL / (x - EYE)
    name, lit = f"car {round(FOCAL / BACK)}", max(braking, dark, 0.6 * self._wet)
    if self._wet > 0:
      self._draw_mirrored(name, lamp, px, py, meter, 1.0, 0.45 * lit + 0.35 * braking, mix(RED, BRAKE, braking))
    for grow, alpha in ((1.0, 0.30), (0.86, 0.34)):
      ellipse(px, py, 1.14 * meter * grow, 0.13 * meter * grow, color((0, 0, 0), alpha))
    py += min(0.0, push) * 0.028 * meter  # the rear comes up under braking
    self._draw_sprite([(name, 1.0)], f"{name} lights", px, py, meter, 1.0, 0.72 + 0.28 * lit)
    if self._wet > 0:
      self._draw_spray(px, py, meter, car_state.vEgo, now, 1.0)
    if max(braking, dark) > 0.03:
      self._draw_glow(lamp, px, py, meter, color(mix(RED, BRAKE, braking), 0.28 * dark + 0.42 * braking), 0.55 + 0.12 * braking)
    if braking > 0.05:
      half, high = self._car.third
      rl.draw_rectangle_rec(rl.Rectangle(px - half * meter, py - (high + 0.03) * meter, 2 * half * meter, 0.06 * meter), color(BRAKE, braking))
    if now % 0.72 < 0.38:
      sides = [side for side, on in ((-1, car_state.leftBlinker), (1, car_state.rightBlinker)) if on]
      signal = self._car.signal
      self._draw_glow(signal, px, py, meter, color(AMBER, 0.95), 0.62, sides)
      for side in sides:
        self._draw_spot("disc", px + side * signal[0] * meter, py - signal[1] * meter, 0.10 * meter, color(AMBER_LAMP))

  def _draw_falling(self, now: float) -> None:
    """Snow or leaves. They come towards you as you drive into them."""
    snow = self._world.falling == "snow"
    count = round(FLAKES * (1 + self._light.rain)) if snow and self._light is not None else LEAVES  # wipers mean heavier snow here
    around, start, speed, size = self._bits[:count].T
    near = (start + (self._travel * 0.011 + now * 0.10) * (0.6 + 0.8 * speed)) % 1.0
    out = 0.16 + near ** 1.7 * 1.2
    x = self._x0 + np.cos(around * 2 * np.pi) * out * 330 + 5 * np.sin(now * 1.7 + size * 9)
    y = self._rect.y + HORIZON + 4 + np.sin(around * 2 * np.pi) * out * 170
    grow = 0.6 + 1.4 * near ** 1.3 * (0.6 + 0.6 * size)
    alpha = np.clip(near * 3 - 0.2, 0, 0.9) * (1 - 0.45 * self._night)
    turn = np.ones_like(grow) if snow else 2.2 * (np.abs(np.sin(now * 4 + size * 20)) * 0.8 + 0.2)
    flecks(x, y, grow * turn, grow if snow else grow * 1.4, SNOW if snow else self._shade(LEAF), alpha)

  def _pour(self, wet: float) -> None:
    """Everything about the drops that stays the same while it rains this hard."""
    across, start, speed, size = self._bits[:round(DROPS * (0.35 + 0.65 * wet))].T
    out = across * 1.1 - 0.55  # from the middle, as a share of the screen
    wide = np.stack([0.55 + 0.45 * size, np.zeros_like(size)], 1)
    self._drops = (out, start, 1.7 + 0.9 * speed, (9 + 13 * size) * (0.7 + 0.5 * wet), wide,
                   np.repeat(pack(RAIN, (0.24 + 0.36 * size) * (0.75 + 0.25 * wet)), 3))

  def _draw_rain(self, now: float, v: float) -> None:
    """Drops that fall towards you and rings where they land."""
    rect, wet = self._rect, self._wet
    out, start, speed, long, wide, drops = self._drops
    y = rect.y - 24 + (start + now * speed) % 1.0 * (rect.height + 30)
    x = self._x0 + out * rect.width + (y - rect.y - HORIZON) * out * 0.35
    lean = out * (0.25 + 0.75 * min(1.0, v / 25))  # the faster you go, the more they come at you
    top, bottom = np.stack([x, y], 1), np.stack([x + long * lean, y + long], 1)
    corners = np.stack([top, bottom - wide, bottom + wide], 1)  # thin at the top, one triangle each

    n = round(SPLASHES * wet)
    turn = now * 4.0 + self._bits[:n, 1]
    place = (np.arange(n) * 7 + turn.astype(int) * 13) % len(self._bits)  # somewhere else every time
    down, ring = self._bits[place, 0] ** 1.4, turn % 1.0
    at = np.stack([self._x0 + (self._bits[place, 2] - 0.5) * (120 + 620 * down), rect.y + HORIZON + 10 + 180 * down], 1)
    half = np.stack([(0.8 + 3.2 * down) * (0.4 + ring), 0.35 + 0.45 * down], 1)
    rings = (at[:, None] + QUAD * half[:, None]).reshape(-1, 2)
    points = np.concatenate([corners.reshape(-1, 2), rings]).astype(np.float32)
    triangles(points, np.concatenate([drops, np.repeat(pack(RAIN, 0.42 * (1 - ring)), 6)]))
