"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A drawn road in place of the camera picture, with your own car on it, seen from behind.

It takes the place of the camera picture and of what the ModelRenderer draws on it, and reads the same messages: lane lines, road
edges and the path from the driving model, up to two cars ahead, your speed, brakes and turn signals. The driving screen brings the
camera picture back for every alert except the lane change prompt, and whenever this has nothing to go by.

What it cannot show: anything beside or behind you, and which line has gaps. The model only says where a line is, so the dashes just
show how fast you go. What stands beside the road and along the horizon is decoration, see road_worlds.py.

The screen draws 60 times a second on one core, so: everything is painted once, all that does not change with the road is kept, and
many small shapes go to the renderer in one call.
"""
import math

import numpy as np
import raylib_nb as rl

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.controls.radard import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.mici.onroad.model_renderer import LANE_EDGES, LANE_LINE_COLORS, LANE_LINE_PROB, ModelRenderer, _faded
from openpilot.selfdrive.ui.onroad.model_renderer import MAX_DRAW_DISTANCE, STOCK_PATH_GRADIENT
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.status_strip import detected_car
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.sunnypilot.selfdrive.ui import road_worlds
from openpilot.sunnypilot.selfdrive.ui.car_pictures import (BELOW, BLACK, CAR_PICTURES, GLASS, GLASS_TOP, PLATE, RED, TALL, WIDE, CarPicture, Pen,
                                                            paint)
from openpilot.sunnypilot.selfdrive.ui.road_worlds import HIGH, LIGHTS_HIGH, ROUND, SPRITE_HEIGHTS, WORLDS, Row, Thing, World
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
PATH_HALF, RIM_HALF = 0.9, 0.06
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

SUN, GLOW, MOON_SIZE, MOON_GLOW = 12, 74, 7.5, 34  # px
STARS, FLAKES, LEAVES, GLINTS = 34, 70, 34, 60
LIGHT_STEP = 0.02  # the light changes slowly, and mixing its colors takes a while
QUAD = np.array([[-1, -1], [-1, 1], [1, 1], [-1, -1], [1, 1], [1, -1]], np.float32)  # as two triangles
FULL = np.array([1.0, 1.0], np.float32)


def paint_other(p: Pen) -> None:
  """Any other car: nobody knows what is ahead of you, only that something is."""
  p.shape([(0.56, 0.0), (0.88, 0.0), (0.88, 0.48), (0.56, 0.48)], BLACK, 0.03, both=False)
  p.shape([(0.0, 1.52), (0.46, 1.51), (0.61, 1.43), (0.77, 1.08), (0.90, 0.96), (0.92, 0.68), (0.90, 0.28), (0.78, 0.22), (0.0, 0.22)],
          (92, 98, 110), 0.03, shade=(148, 154, 166))
  p.shape([(0.0, 1.44), (0.44, 1.43), (0.55, 1.37), (0.68, 1.08), (0.0, 1.06)], GLASS, 0.03, shade=GLASS_TOP)
  p.shape([(0.0, 0.46), (0.88, 0.48), (0.89, 0.30), (0.76, 0.22), (0.0, 0.22)], (40, 42, 50), 0.025)
  p.shape([(0.0, 0.78), (0.16, 0.78), (0.16, 0.66), (0.0, 0.66)], PLATE, 0.008)


def light_other(p: Pen) -> None:
  p.shape([(0.52, 0.94), (0.86, 0.95), (0.88, 0.80), (0.54, 0.80)], RED, 0.012, both=False)


OTHER = CarPicture(paint_other, light_other, (0.72, 0.87))
OTHER_SCALES = (9, 18, 34)  # px per meter


def rising(low: float, high: float, colors: list, stops: list[float]) -> Gradient:
  """From one height on the screen up to another, both as a share from the top. The polygons measure theirs from the bottom."""
  return Gradient((0.0, 1 - high), (0.0, 1 - low), colors, stops)


def pack(rgb: RGB, alpha: np.ndarray) -> np.ndarray:
  """One color with many strengths, as rl.cpu.triangles takes them."""
  r, g, b = (int(c) for c in rgb)
  return (np.clip(alpha * 255, 0, 255).astype(np.uint32) << 24) | np.uint32(r | g << 8 | b << 16)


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


def paint_all(world: World, car: CarPicture, scale: int) -> dict[str, np.ndarray]:
  """Every picture it takes, by name."""
  pictures = {"backdrop": road_worlds.paint_backdrop(world, scale), "glow": spot(GLOW, scale, True), "disc": spot(SUN, scale, False)}
  for i, thing in enumerate(things_of(world)):
    pictures |= {f"thing {i} {height}": pixels for height, pixels in zip(SPRITE_HEIGHTS, thing.pictures(scale), strict=True)}
  if world.lights:
    pictures |= {f"lights {i}": pixels for i, pixels in enumerate(road_worlds.northern_lights(scale))}
  if world.earth:
    pictures["earth"] = road_worlds.paint_earth(scale)
  for name, picture, sizes in (("car", car, (round(FOCAL / BACK),)), ("other", OTHER, OTHER_SCALES)):
    for size in sizes:
      painted, _ = paint(picture, size * scale)
      pictures |= {f"{name} {size}": painted.body, f"{name} {size} lights": painted.lights}
  return pictures


def draw_texture(texture: rl.Texture, x: float, y: float, wide: float, tall: float, tint: rl.Color) -> None:
  rl.draw_texture_pro(texture, rl.Rectangle(0, 0, texture.width, texture.height), rl.Rectangle(x, y, wide, tall), rl.Vector2(0, 0), 0.0, tint)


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

  def update(self, place: tuple[float, float] | None, dt: float) -> None:
    """place is how far ahead it is and how far to the right, in meters."""
    if place is not None:
      if self.there < 0.02 or abs(place[1] - (self.side.x or 0.0)) > 2.5 or abs(place[0] - (self.ahead.x or 0.0)) > 15:
        self.ahead.x = self.side.x = None  # another car, so it does not slide over
      self.ahead.update(place[0], dt)
      self.side.update(place[1], dt)
    self.there = clamp01(self.there + (dt if place is not None else -dt) / 0.35)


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
    self._world, self._car = WORLDS[road_worlds.DEFAULT_WORLD], OTHER
    self._rows: list[tuple[Row, tuple[Side, Side]]] = []

    stars = star_field(gui_app.width, HORIZON * 1.9, STARS)
    self._star_corners = np.concatenate([QUAD * 0.85 * size + (at.x, at.y) for at, size, _ in stars]).astype(np.float32)
    self._star_phase = np.array([phase for _, _, phase in stars])
    self._bits = np.random.default_rng(6).random((max(FLAKES, LEAVES, GLINTS), 4))  # snow, leaves, sunlight on the water

    self._others = [OtherCar(), OtherCar()]
    self._eye_side, self._push, self._brake = Follow(0.55), Follow(0.45), Follow(0.08)
    self._x0 = 0.0  # the middle of the picture, in px
    self._travel = self._heading = 0.0
    self._last = float("-inf")
    self._lines: list[np.ndarray] = []
    self._edges: list[np.ndarray] = []
    self._way = np.zeros_like(AHEAD)
    self._path_colors: Gradient | None = None
    self._dark = self._night = 0.0
    self._light: float | None = None  # the darkness the colors are mixed for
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
    self._gave_up = False

  def _painted(self) -> bool:
    car = detected_car()
    platform = str(car.carFingerprint) if car is not None else ""
    name = ui_state.drawn_road_world if ui_state.drawn_road_world in WORLDS else road_worlds.DEFAULT_WORLD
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

    def work(scale: int) -> list[np.ndarray]:
      painted = paint_all(world, car, scale)
      names.extend(painted)
      return list(painted.values())
    self._pictures, self._names, self._textures = PaintedPictures(work), names, {}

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
    near, far = AHEAD < x[0], AHEAD > SEEN
    out[near] = y[0] + (y[4] - y[0]) / max(x[4] - x[0], 1e-3) * (AHEAD[near] - x[0])
    y1, y0 = np.interp([SEEN, SEEN - 40], x, y)
    out[far] = y1 + (y1 - y0) / 40 * (AHEAD[far] - SEEN)
    return out

  # ---- one frame

  def _draw(self, rect: rl.Rectangle) -> None:
    sm = ui_state.sm
    now = rl.get_time()
    since, self._last = now - self._last, now
    dt = min(0.1, max(0.0, since))
    if since > 0.5:  # it was not on the screen, so nothing slides over from where it was
      self._eye_side.x = self._push.x = self._brake.x = None
      self._others, self._edges = [OtherCar(), OtherCar()], []

    if self._counter % 180 == 0:
      self._camera_offset = ui_state.params.get("CameraOffset", return_default=True) if ui_state.active_bundle else 0.0
    self._counter += 1

    model, car_state = sm["modelV2"], sm["carState"]
    model_updated = sm.updated["modelV2"]
    if model_updated or not self._edges:
      self._read_model(model)
    v = car_state.vEgo
    self._eye_side.update(float(np.interp(REAR, AHEAD, (self._lines[1] + self._lines[2]) / 2)), dt)  # it stays over the lane, so your car moves in it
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
    self._mix_colors(ui_state.darkness)

    self._draw_sky(rect, now)
    self._draw_ground(rect, now)
    self._draw_paint()
    if self._dark > 0.05:
      self._draw_beams()
    self._update_others(sm, dt)
    if self._visible > 0.01:
      self._draw_way(model, model_updated)
      self.blendful.update(self, 0, MAX_DRAW_DISTANCE)
      self.blendful.draw(rect)
    for row, sides in self._rows:
      for side, things, edge in zip((-1, 1), sides, self._edges, strict=True):
        self._draw_row(row, side, things, edge)
    self._draw_bars(sm, model, model_updated, v)
    self._draw_others(sm)
    self._draw_car(car_state, now)
    if self._world.falling:
      self._draw_falling(now)

  def _read_model(self, model) -> None:
    self._update_raw_points(model)
    self._lines = [self._along(line.raw_points) for line in self._lane_lines]
    self._way = self._along(self._path.raw_points)
    left, right = (self._along(edge.raw_points) for edge in self._road_edges)
    edges = [np.clip(left, self._way - ROAD_MOST, self._way - ROAD_LEAST), np.clip(right, self._way + ROAD_LEAST, self._way + ROAD_MOST)]
    self._edges = [old + (new - old) * EDGE_EASE for old, new in zip(self._edges, edges, strict=True)] if self._edges else edges

  # ---- the light

  def _mix_colors(self, darkness: float) -> None:
    if self._light is not None and abs(darkness - self._light) < LIGHT_STEP and (darkness == self._light or 0 < darkness < 1):
      return
    self._light = darkness
    look = self._look = road_worlds.look_of(self._world, darkness)
    self._dark, self._night = clamp01(look.stars * 1.2), darkness
    backdrop, things = road_worlds.light_on(self._world, darkness)
    self._tint = {
      "top": color(mix(look.top, look.low, 0.15)), "low": color(look.low), "backdrop": color(backdrop),
      "ground": color(look.ground), "ground near": color(mix(look.ground, NIGHT_GROUND, 0.15 + 0.4 * clamp01(1.4 - look.height / 2))),
      "shoulder": color(mix(look.road, look.ground, 0.35)), "road": color(look.road), "edge": color(look.edge, 0.8),
      "sun glow": color(look.glow, 0.8 * look.shine), "sun": color(look.sun),
      "moon glow": color(MOONLIGHT, 0.25 * smooth((look.stars - 0.6) / 0.3)), "moon": color(MOON, smooth((look.stars - 0.6) / 0.3)),
      "car": color(mix(WHITE, CAR_IN_THE_DARK, self._dark)),
      **{name: color(self._shade(tint)) for name, tint in (("sand", SAND), ("foam", FOAM), ("sea", SEA))},
    }
    # what is further away takes on the color of the sky
    self._things_tint = [color(mix(things, mix(look.low, WHITE, 0.3), 0.5 * step / 3)) for step in range(4)]
    self._dash = mix(look.dash, WHITE, 0.3)
    self._beam = [rising(0.52, (HORIZON + 13) / gui_app.height, [color(BEAM, strength * self._dark), color(BEAM, 0)], [0.0, 1.0])
                  for strength in (0.24, 0.20, 0.16)]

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
    if look.height > -0.45:
      x, y = self._x0 + world.sun - swing, horizon + 13 - 11 * look.height
      self._draw_spot("glow", x, y, GLOW, tint["sun glow"])
      self._draw_spot("disc", x, y, SUN, tint["sun"])
    if world.earth:
      draw_texture(self._textures["earth"], self._x0 + 96 - swing % ROUND, rect.y + 4, 30, 30, tint["backdrop"])
    if world.lights:
      for i, (drift, pulse) in enumerate(((5.0, 0.5), (-7.0, 0.37))):
        strength = 0.78 + 0.22 * math.sin(now * pulse + 2 * i)
        self._draw_around(rect, f"lights {i}", swing * 0.8 + now * drift, rect.y + 2 - 6 * i, LIGHTS_HIGH, color(WHITE, strength))
    self._draw_around(rect, "backdrop", swing, horizon - HIGH + 1, HIGH, tint["backdrop"])

  def _draw_spot(self, name: str, x: float, y: float, radius: float, tint: rl.Color) -> None:
    if tint.a and -radius < x - self._rect.x < self._rect.width + radius:
      draw_texture(self._textures[name], x - radius, y - radius, 2 * radius, 2 * radius, tint)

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
    draw_polygon(rect, self._ribbon(left - 0.5, right + 0.5), tint["shoulder"])
    draw_polygon(rect, self._ribbon(left, right), tint["road"])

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
    for edge, side in zip(self._edges, (1, -1), strict=True):
      draw_polygon(self._rect, self._ribbon(edge + side * EDGE_IN - EDGE_HALF, edge + side * EDGE_IN + EDGE_HALF), self._tint["edge"])
    x = np.arange(DASHES) * EVERY - self._travel % EVERY - EVERY / 2
    x = np.stack([np.maximum(x, AHEAD[0]), np.maximum(x + DASH, AHEAD[0] + 0.01)], 1)  # where each one starts and ends
    there = [i for i, prob in enumerate(self._lane_line_probs) if prob >= 0.15]
    if not there:
      return
    y = np.stack([np.interp(x, AHEAD, self._lines[i]) for i in there])  # line, dash, end
    zoom = FOCAL / (x - EYE)
    middle, half, height = self._x0 + (y - self._middle) * zoom, LINE_HALF * zoom, self._rect.y + HORIZON + UP * zoom
    corners = np.empty((*y.shape, 2, 2), np.float32)  # and side, x or y
    corners[..., 0, 0], corners[..., 1, 0], corners[..., 1] = middle - half, middle + half, height[..., None]
    fade = np.clip((150 - x[:, 0]) / 90, 0, 1)
    colors = [np.repeat(pack(self._line_tint(i), min(1.0, float(self._lane_line_probs[i]) * 1.15) * fade), 6) for i in there]
    triangles(corners[:, :, [0, 0, 1, 1, 0, 1], [0, 1, 1, 1, 0, 0]].reshape(-1, 2), np.concatenate(colors))

  def _line_tint(self, line: int) -> RGB:
    """The line on the side it steers to turns orange when it is close to all it can do, as on the camera picture."""
    torque = self._torque_filter.x
    if line not in (1, 2) or abs(torque) <= 0.6 or (line == 1) != (torque > 0):
      return self._dash
    return mix(self._dash, HIGH_TORQUE, float(np.interp(abs(torque), [0.6, 0.8], [0.0, 1.0])) * self._visible)

  def _draw_beams(self) -> None:
    first, last = int(AHEAD.searchsorted(0.0)), int(AHEAD.searchsorted(62.0))
    spread = 0.9 + 0.10 * np.maximum(AHEAD, 0)
    way = np.interp(AHEAD, [REAR, 60], [0.0, float(np.interp(60, AHEAD, self._way)) * 0.55])
    for wide, gradient in zip((1.0, 0.72, 0.45), self._beam, strict=True):
      draw_polygon(self._rect, self._ribbon(way - spread * wide, way + spread * wide, first, last), gradient=gradient)

  def _draw_way(self, model, model_updated: bool) -> None:
    """Where the car is headed, in the colors it has on the camera picture."""
    lead = self._others[0]
    first = int(AHEAD.searchsorted(0.5))
    reach = min(110.0, lead.ahead.x + 1.0) if lead.there > 0.5 and lead.ahead.x is not None else 110.0
    last = max(first + 2, int(AHEAD.searchsorted(reach)) + 1)
    band = self._ribbon(self._way - PATH_HALF, self._way + PATH_HALF, first, last)
    draw_polygon(self._rect, band, gradient=self._way_colors(band, model, model_updated, first, last))
    who = self._status.color(LANE_LINE_COLORS)  # the two lines of your lane have this color on the camera picture
    rim = rl.Color(who.r, who.g, who.b, round(200 * self._visible))
    for side in (-1, 1):
      line = self._way + side * PATH_HALF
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

  def _draw_row(self, row: Row, side: int, things: Side, edge: np.ndarray) -> None:
    rect = self._rect
    n = math.ceil((self._travel + EYE + 6.5) / row.every) + np.arange(int(FAR / row.every))
    x, i = n * row.every - self._travel, n % CYCLE
    zoom = FOCAL / (x - EYE)
    px = self._x0 + (np.interp(x, AHEAD, edge) + side * things.away[i] - self._middle) * zoom
    foot = rect.y + HORIZON + (UP + 0.05) * zoom
    wide, tall = things.wide[i] * zoom, things.tall[i] * zoom
    left, right = px - wide / 2, px + wide / 2
    seen = np.flatnonzero((right > rect.x) & (left < rect.x + rect.width))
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
    # braking disengages without making openpilot unavailable
    self._available = sm["selfdriveState"].enabled or sm["selfdriveState"].engageable or sm["carState"].brakePressed
    self.has_lead = bool(ui_state.has_longitudinal_control and self._available and (leads[0] is not None or leads[1] is not None))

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

  def _draw_sprite(self, name: str, x: float, y: float, meter: float, alpha: float, lamps: float) -> None:
    place = x - WIDE * meter / 2, y - (TALL - BELOW) * meter, WIDE * meter, TALL * meter
    tint = self._tint["car"]
    draw_texture(self._textures[name], *place, rl.Color(tint.r, tint.g, tint.b, int(255 * alpha)))
    draw_texture(self._textures[f"{name} lights"], *place, color((255 * lamps, 255 * lamps, 255 * lamps), alpha))

  def _draw_glow(self, lamp: tuple[float, float], x: float, y: float, meter: float, tint: rl.Color, size: float, sides=(-1, 1)) -> None:
    for side in sides:
      self._draw_spot("glow", x + side * lamp[0] * meter, y - lamp[1] * meter, size * meter, tint)

  def _draw_others(self, sm) -> None:
    for i in (1, 0):  # the far one first
      car, lead = self._others[i], self._leads[i]
      if car.there < 0.02 or car.ahead.x is None:
        continue
      x = max(car.ahead.x, 2.5) + RADAR_TO_CAMERA
      px, py = (float(p) for p in self._put(x, car.side.x))
      meter, alpha = FOCAL / (x - EYE) * OTHERS, smooth(car.there)
      slowing = lead is not None and lead.aLeadK < -1.0
      ellipse(px, py, 1.1 * meter, 0.11 * meter, color((0, 0, 0), 0.42 * alpha), steps=14)
      size = next((size for size in OTHER_SCALES if size >= 0.95 * meter), OTHER_SCALES[-1])
      self._draw_sprite(f"other {size}", px, py, meter, alpha, 1.0 if slowing or self._dark > 0.3 else 0.62)
      if slowing or self._dark > 0.05:
        strength = max(0.55 * slowing, 0.26 * self._dark) * alpha
        self._draw_glow(OTHER.lamp, px, py, meter, color(BRAKE if slowing else RED, strength), 0.8 if slowing else 0.55)

  def _draw_car(self, car_state, now: float) -> None:
    push, braking, dark, lamp = self._push.x or 0.0, self._brake.x or 0.0, self._dark, self._car.lamp
    x = REAR + 0.32 * push  # it pulls ahead a little when you speed up, and comes back when you brake
    px, py = (float(p) for p in self._put(x, 0.0))
    meter = FOCAL / (x - EYE)
    for grow, alpha in ((1.0, 0.30), (0.86, 0.34)):
      ellipse(px, py, 1.14 * meter * grow, 0.13 * meter * grow, color((0, 0, 0), alpha))
    py += min(0.0, push) * 0.028 * meter  # the rear comes up under braking
    self._draw_sprite(f"car {round(FOCAL / BACK)}", px, py, meter, 1.0, 0.72 + 0.28 * max(braking, dark))
    if max(braking, dark) > 0.03:
      self._draw_glow(lamp, px, py, meter, color(mix(RED, BRAKE, braking), 0.28 * dark + 0.42 * braking), 0.55 + 0.12 * braking)
    if braking > 0.05:  # the third light, above the rear window
      high = 1.60 if lamp[1] > 1 else 1.35
      rl.draw_rectangle_rec(rl.Rectangle(px - 0.24 * meter, py - high * meter, 0.48 * meter, 0.06 * meter), color(BRAKE, braking))
    if now % 0.72 < 0.38:
      sides = [side for side, on in ((-1, car_state.leftBlinker), (1, car_state.rightBlinker)) if on]
      signal = lamp[0] + 0.03, lamp[1] - 0.10
      self._draw_glow(signal, px, py, meter, color(AMBER, 0.95), 0.62, sides)
      for side in sides:
        self._draw_spot("disc", px + side * signal[0] * meter, py - signal[1] * meter, 0.10 * meter, color(AMBER_LAMP))

  def _draw_falling(self, now: float) -> None:
    """Snow or leaves. They come towards you as you drive into them."""
    snow = self._world.falling == "snow"
    around, start, speed, size = self._bits[:FLAKES if snow else LEAVES].T
    near = (start + (self._travel * 0.011 + now * 0.10) * (0.6 + 0.8 * speed)) % 1.0
    out = 0.16 + near ** 1.7 * 1.2
    x = self._x0 + np.cos(around * 2 * np.pi) * out * 330 + 5 * np.sin(now * 1.7 + size * 9)
    y = self._rect.y + HORIZON + 4 + np.sin(around * 2 * np.pi) * out * 170
    grow = 0.6 + 1.4 * near ** 1.3 * (0.6 + 0.6 * size)
    alpha = np.clip(near * 3 - 0.2, 0, 0.9) * (1 - 0.45 * self._night)
    turn = np.ones_like(grow) if snow else 2.2 * (np.abs(np.sin(now * 4 + size * 20)) * 0.8 + 0.2)
    flecks(x, y, grow * turn, grow if snow else grow * 1.4, SNOW if snow else self._shade(LEAF), alpha)
