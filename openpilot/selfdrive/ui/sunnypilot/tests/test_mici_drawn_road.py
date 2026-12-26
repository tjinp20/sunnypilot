"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import random
import threading
import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np
import raylib_nb as rl

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.ui.mici.onroad import status
from openpilot.selfdrive.ui.mici.onroad.augmented_road_view import AugmentedRoadView
from openpilot.selfdrive.ui.onroad import cameraview
from openpilot.selfdrive.ui.onroad.cameraview import CameraView
from openpilot.selfdrive.ui.sunnypilot.mici.onroad import drawn_road, side_roads
from openpilot.selfdrive.ui.sunnypilot.mici.onroad.drawn_road import EYE, HORIZON, ROAD_LEAST, ROAD_MOST, DrawnRoad, Side, uncovered
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.sunnypilot.selfdrive.ui.car_pictures import CAR_PICTURES
from openpilot.sunnypilot.selfdrive.ui.map_roads import Fix
from openpilot.sunnypilot.selfdrive.ui.road_map import RoadMap, Way
from openpilot.sunnypilot.selfdrive.ui.road_shapes import Shapes, lay
from openpilot.sunnypilot.selfdrive.ui.road_worlds import DEFAULT_WORLD, SHUFFLE, WORLDS
from openpilot.sunnypilot.selfdrive.ui.sky import darkness_at
from openpilot.system.ui.sunnypilot.widgets import painted_pictures, road_scene

SCREEN = rl.Rectangle(8, 0, 528, 240)
X = np.array(ModelConstants.X_IDXS)
LANE = 3.6
CRV, COROLLA = "HONDA_CRV_6G", "TOYOTA_COROLLA_TSS2"


class Drawing:
  """Stands in for raylib: keeps what would have been drawn."""
  TRIANGLE_LIST = 0

  def __init__(self):
    self.calls: list[tuple[str, tuple]] = []
    self.now = 100.0
    self.cpu = SimpleNamespace(target_raylib=lambda: None, TRIANGLE_LIST=0, screen=lambda: np.zeros((240, 536, 4), np.uint8),
                               triangles=lambda *args: self.calls.append(("triangles", args)))

  def __getattr__(self, name):
    if name.startswith("draw_"):
      return lambda *args: self.calls.append((name, args))
    return getattr(rl, name)

  def get_time(self) -> float:
    return self.now

  def polygon(self, rect, points, tint=None, gradient=None) -> None:
    self.calls.append(("polygon", (rect, np.array(points), tint, gradient)))

  def numbers(self) -> np.ndarray:
    """Every coordinate of the last frame."""
    out: list[float] = []

    def collect(value: Any) -> None:
      if isinstance(value, np.ndarray):
        out.extend(value.astype(float).ravel())
      elif isinstance(value, rl.Rectangle):
        out.extend((value.x, value.y, value.width, value.height))
      elif isinstance(value, rl.Vector2):
        out.extend((value.x, value.y))
      elif isinstance(value, (int, float)):
        out.append(float(value))
      elif isinstance(value, (list, tuple)):
        for one in value:
          collect(one)
    for _, args in self.calls:
      collect(args)
    return np.array(out)


class DrawnRoadCase(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.drawing = Drawing()
    self.messages: dict[str, Any] = {name: getattr(messaging.new_message(name), name) for name in
                                     ("modelV2", "carState", "carOutput", "radarState", "selfdriveState", "selfdriveStateSP", "modelDataV2SP")}
    self.drive()
    sm: Any = mock.MagicMock()
    sm.__getitem__.side_effect = lambda name: self.messages[name]
    sm.updated = {"modelV2": True, "radarState": True, "modelDataV2SP": True}
    sm.valid = {"radarState": True, "selfdriveStateSP": False}
    sm.alive = {"modelV2": True}
    sm.frame = 0
    self.sm = sm
    self.car = SimpleNamespace(carFingerprint=CRV)
    self.received = {"modelV2", "extrinsicsCalibration"}
    self.patch(ui_state, sm=sm, status=UIStatus.ENGAGED, darkness=0.0, sun=None, sun_climbing=False, rain_watch=SimpleNamespace(amount=0.0),
               drawn_road=True, drawn_road_world="mountains", rainbow_path=False, has_longitudinal_control=False,
               map_roads=SimpleNamespace(shapes=None, fix=None, knows=None, tell=lambda half: True),
               active_bundle=None, received_since_started=lambda service: service in self.received)
    self.patch(drawn_road, rl=self.drawing, draw_polygon=self.drawing.polygon, detected_car=lambda: self.car, screen_scale=lambda: 1)
    self.patch(status, rl=self.drawing)
    self.patch(drawn_road.gui_app, font=lambda weight: None)
    self.patch(road_scene, rl=self.drawing)
    self.patch(painted_pictures, load_picture=lambda pixels: SimpleNamespace(width=pixels.shape[1], height=pixels.shape[0]), screen_scale=lambda: 1)
    self.patch(painted_pictures.rl, unload_texture=lambda texture: None)

  def patch(self, target: Any, **values: Any) -> None:
    for name, value in values.items():
      patcher = mock.patch.object(target, name, value)
      patcher.start()
      self.addCleanup(patcher.stop)

  def drive(self, speed: float = 25.0, curve: float = 0.0, lane: float = 0.0, probs: tuple[float, ...] = (0.6, 0.95, 0.95, 0.6)) -> None:
    """A straight or bent road with three lanes, and you in the middle one."""
    model = self.messages["modelV2"]
    way = curve * X ** 2 - lane
    model.position.x, model.position.y, model.position.z = X.tolist(), way.tolist(), [0.0] * len(X)
    model.acceleration.x, model.velocity.x = [0.0] * len(X), [speed] * len(X)
    model.laneLines = [{"x": X.tolist(), "y": (way + (i - 1.5) * LANE).tolist(), "z": [0.0] * len(X)} for i in range(4)]
    model.roadEdges = [{"x": X.tolist(), "y": (way + at).tolist(), "z": [0.0] * len(X)} for at in (-7.0, 8.0)]
    model.laneLineProbs, model.laneLineStds, model.roadEdgeStds = list(probs), [0.1] * 4, [0.1] * 2
    self.messages["carState"].vEgo = speed

  def lead(self, ahead: float | None, side: float = 0.0) -> None:
    lead = self.messages["radarState"].leadOne
    lead.present = ahead is not None
    lead.dRel, lead.yRel = ahead or 0.0, side

  def painted(self, road: DrawnRoad) -> bool:
    until = time.monotonic() + 20
    while not road.ready() and time.monotonic() < until and not road._gave_up:
      time.sleep(0.005)
    return road.ready()

  def frames(self, road: DrawnRoad, count: int = 1) -> None:
    for _ in range(count):
      self.drawing.calls.clear()
      self.drawing.now += 1 / 60
      self.sm.frame += 1
      road.render(SCREEN)
    assert not road._gave_up


class TestDrawnRoad(DrawnRoadCase):
  def test_every_world_by_day_and_by_night(self):
    road = DrawnRoad()
    for name in WORLDS:
      ui_state.drawn_road_world = name
      assert self.painted(road)
      for darkness in (0.0, 0.5, 1.0):
        with self.subTest(world=name, darkness=darkness):
          ui_state.darkness = darkness
          self.lead(30.0)
          self.frames(road, 40)
          assert len(self.drawing.calls) > 20 and np.isfinite(self.drawing.numbers()).all()

  def test_every_world_in_the_rain_and_at_sunset(self):
    road = DrawnRoad()
    for name in WORLDS:
      ui_state.drawn_road_world = name
      assert self.painted(road)
      for amount, sun in ((1.0, 40.0), (0.45, -2.0), (1.0, -30.0), (0.0, 1.0)):
        with self.subTest(world=name, rain=amount, sun=sun):
          ui_state.rain_watch.amount, ui_state.sun, ui_state.darkness = amount, sun, darkness_at(sun)
          for ahead in (None, 6.0, 60.0):
            self.lead(ahead)
            self.frames(road, 12)
          assert np.isfinite(self.drawing.numbers()).all()
      ui_state.rain_watch.amount = 1.0
      self.frames(road, 60 * 12)
      assert road._light is not None and abs(road._light.rain - WORLDS[name].air) < 0.06
      assert (road._wet > 0) == (name not in ("moon", "winter"))  # up there it does not rain, and in winter it snows

  def test_it_does_not_mix_the_colors_all_the_time(self):
    road = DrawnRoad()
    assert self.painted(road)
    ui_state.sun = 3.0
    self.frames(road, 5)
    with mock.patch.object(drawn_road.road_worlds, "look_of", wraps=drawn_road.road_worlds.look_of) as look_of:
      self.frames(road, 60)
      assert look_of.call_count == 0
      ui_state.rain_watch.amount = 1.0
      self.frames(road, 60 * 20)
      assert 0 < look_of.call_count <= 2 * 21
      look_of.reset_mock()
      ui_state.sun = 2.0
      self.frames(road, 1)
      assert look_of.call_count == 2

  def test_shuffle_stays_the_same_for_a_whole_drive(self):
    params = Params()
    params.remove(drawn_road.SEEN_PARAM)
    self.patch(ui_state, params=params)
    ui_state.drawn_road_world = SHUFFLE
    road, seen = DrawnRoad(), []
    for _ in range(len(WORLDS)):
      name = road._world_name()
      assert all(road._world_name() == name for _ in range(20))
      seen.append(name)
      road._next_drive()  # it stops
      road._next_drive()  # and starts again
      params.put(drawn_road.SEEN_PARAM, ",".join(seen), block=True)
    assert sorted(seen) == sorted(WORLDS)
    assert self.painted(road) and road._world in WORLDS.values()

  def test_the_third_brake_light_is_where_the_car_has_it(self):
    for name in (CRV, COROLLA):
      self.car = SimpleNamespace(carFingerprint=name)
      road = DrawnRoad()
      assert self.painted(road)
      self.messages["carState"].brakePressed = True
      self.frames(road, 30)
      lights = [args[0] for call, args in self.drawing.calls if call == "draw_rectangle_rec"]
      assert len(lights) == 1
      meter = drawn_road.FOCAL / drawn_road.BACK
      assert abs(lights[0].width / meter - 2 * CAR_PICTURES[name].third[0]) < 0.05

  def test_waits_for_the_model_and_the_pictures(self):
    road = DrawnRoad()
    with mock.patch.object(drawn_road, "paint_all", side_effect=lambda *args: hold.wait(20) and {}) as painting:
      hold = threading.Event()
      assert not road.ready() and not road.ready()  # still being painted
      hold.set()
      assert painting.call_count <= 1
    self.car = SimpleNamespace(carFingerprint=COROLLA)
    assert self.painted(road)
    for service in ("modelV2", "extrinsicsCalibration"):
      self.received.discard(service)
      assert not road.ready()
      self.received.add(service)
    self.sm.alive["modelV2"] = False  # it stopped
    assert not road.ready()
    self.sm.alive["modelV2"] = True
    assert road.ready()

  def test_changing_the_world_while_the_last_one_is_being_painted(self):
    road = DrawnRoad()
    real, hold = drawn_road.paint_all, threading.Event()

    def slowly(world, car, scale):
      if world is WORLDS["city"]:
        hold.wait(20)
      return real(world, car, scale)
    with mock.patch.object(drawn_road, "paint_all", slowly):
      ui_state.drawn_road_world = "city"
      assert not road.ready()
      ui_state.drawn_road_world = "moon"
      assert self.painted(road)
      hold.set()
      time.sleep(0.3)  # now the city is done too, and nobody wants it
      assert road.ready() and "earth" in road._textures
      self.frames(road, 3)

  def test_another_car_and_a_world_nobody_knows(self):
    road = DrawnRoad()
    ui_state.drawn_road_world = "atlantis"
    assert self.painted(road) and road._world is WORLDS[DEFAULT_WORLD]
    crv = road._car
    self.car = SimpleNamespace(carFingerprint=COROLLA)
    assert self.painted(road) and road._car is not crv
    self.car = SimpleNamespace(carFingerprint="SOMETHING_ELSE")
    assert self.painted(road) and road._car is drawn_road.OTHER
    self.car = None  # before there is any
    assert road.ready() or self.painted(road)
    self.frames(road, 3)

  def test_an_error_brings_the_camera_back_until_the_next_drive(self):
    road = DrawnRoad()
    assert self.painted(road)
    with mock.patch.object(road, "_draw_sky", side_effect=ValueError), mock.patch.object(drawn_road.cloudlog, "exception") as log:
      road.render(SCREEN)
      assert log.call_count == 1
    assert not road.ready()
    road._next_drive()
    assert road.ready()

  def test_nonsense_from_the_model_does_not_leave_the_screen_without_a_road(self):
    road = DrawnRoad()
    assert self.painted(road)
    model, rng = self.messages["modelV2"], random.Random(3)
    for kind in ("nan", "huge", "crossed", "short", "empty", "noise"):
      with self.subTest(kind=kind):
        self.drive()
        for line in (*model.laneLines, *model.roadEdges, model.position):
          if kind == "nan":
            line.y = [float("nan")] * len(X)
          elif kind == "huge":
            line.y = (X * 1e6).tolist()
          elif kind == "short":
            line.x, line.y, line.z = X[:3].tolist(), [0.0] * 3, [0.0] * 3
          elif kind == "empty":
            line.x, line.y, line.z = [], [], []
          elif kind == "noise":
            line.y = [rng.uniform(-40, 40) for _ in X]
        if kind == "crossed":
          left, right = list(model.roadEdges[0].y), list(model.roadEdges[1].y)
          model.roadEdges[0].y, model.roadEdges[1].y = right, left
        self.frames(road, 20)
        assert np.isfinite(self.drawing.numbers()).all()
        width = road._edges[1] - road._edges[0]
        assert (width >= 2 * ROAD_LEAST - 1e-3).all() and (width <= 2 * ROAD_MOST + 1e-3).all()

  def test_standing_and_very_fast(self):
    road = DrawnRoad()
    assert self.painted(road)
    for speed in (0.0, 0.3, 70.0):
      for ahead in (0.0, 1.0, 250.0, None):
        self.drive(speed=speed, curve=0.002)
        self.lead(ahead)
        self.frames(road, 15)
        assert np.isfinite(self.drawing.numbers()).all()

  def test_the_lines_are_where_the_model_sees_them(self):
    road = DrawnRoad()
    self.drive(lane=0.8)  # you are to the right of the middle of your lane
    assert self.painted(road)
    self.frames(road, 5)
    ahead = np.array([20.0])
    left, right = (float(np.interp(20, drawn_road.AHEAD, road._lines[i])) for i in (1, 2))
    np.testing.assert_allclose([left, right], [-LANE / 2 - 0.8, LANE / 2 - 0.8], atol=0.01)
    (x_left, *_), (y, *_) = road._put(ahead, left)
    (x_right, *_), _ = road._put(ahead, right)
    (x_car, *_), _ = road._put(ahead, 0.0)
    assert x_left < x_car < x_right and SCREEN.y + HORIZON < y < SCREEN.y + SCREEN.height
    assert x_right - x_car < x_car - x_left  # closer to the right line, and it looks like it

  def test_a_line_the_model_is_not_sure_of_is_not_drawn(self):
    road = DrawnRoad()
    assert self.painted(road)

    def dashes() -> int:
      self.frames(road, 2)
      return sum(len(args[0]) for name, args in self.drawing.calls if name == "triangles")
    four = dashes()
    self.drive(probs=(0.0, 0.95, 0.95, 0.1))
    assert dashes() == four / 2
    self.drive(probs=(0.0, 0.0, 0.0, 0.0))
    assert dashes() == 0

  def test_the_path_only_while_it_drives(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.frames(road, 60)
    assert road._visible > 0.95
    with mock.patch.object(road, "_draw_way") as way:
      ui_state.status = UIStatus.DISENGAGED
      self.frames(road, 120)
      way.reset_mock()
      self.frames(road)
      assert not way.called

  def test_the_edge_of_the_path_has_the_color_of_the_lane_lines(self):
    road = DrawnRoad()
    assert self.painted(road)
    for state, rgb in ((UIStatus.ENGAGED, (0, 255, 64)), (UIStatus.OVERRIDE, (255, 255, 255))):
      ui_state.status = state
      self.frames(road, 120)
      tints = [args[2] for name, args in self.drawing.calls if name == "polygon" and args[2] is not None]
      assert sum((tint.r, tint.g, tint.b, tint.a) == (*rgb, 200) for tint in tints) == 2, state

  def test_the_line_behind_the_car_ahead_is_on_the_road_behind_it(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.lead(30.0)
    self.frames(road, 30)
    bar = road.lead_bar(30.0, 0.0)
    assert bar.shape == (4, 2) and np.isfinite(bar).all()
    assert bar[:, 0].min() < SCREEN.x + SCREEN.width / 2 < bar[:, 0].max()
    nearer = road.lead_bar(10.0, 0.0)
    assert nearer[:, 1].min() > bar[:, 1].max()  # lower on the screen
    assert road.lead_bar(30.0, 3.6)[:, 0].mean() < bar[:, 0].mean()  # yRel is to the left

  def test_has_lead_as_on_the_camera_picture(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.messages["selfdriveState"].enabled = True
    self.lead(30.0)
    self.frames(road)
    assert not road.has_lead  # the car's own cruise keeps the distance
    ui_state.has_longitudinal_control = True
    self.frames(road)
    assert road.has_lead
    self.sm.valid["radarState"] = False
    self.frames(road)
    assert not road.has_lead

  def test_the_stop_line_where_it_plans_to_stop(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.messages["selfdriveState"].enabled = True
    ui_state.has_longitudinal_control = True
    model = self.messages["modelV2"]
    model.position.x = np.linspace(0, 40, len(X)).tolist()
    model.velocity.x = np.linspace(12, 0, len(X)).tolist()
    with mock.patch.object(road, "_bar", wraps=road._bar) as bar:
      self.frames(road, 90)
      assert bar.called and 20 < bar.call_args.args[0] < 60

  def test_it_does_not_slide_over_after_a_break(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.lead(30.0)
    self.frames(road, 40)
    self.drawing.now += 60  # an alert, or a page of the settings
    self.lead(80.0)
    self.drive(lane=1.5)
    self.frames(road)
    assert road._others[0].ahead.x == 80.0
    assert abs(road._middle - -1.5) < 0.01

  def test_the_turn_signals_blink(self):
    road = DrawnRoad()
    assert self.painted(road)
    self.messages["carState"].leftBlinker = True
    with mock.patch.object(road, "_draw_glow") as glow:
      seen = set()
      for _ in range(60):
        glow.reset_mock()
        self.frames(road)
        seen.add(tuple(call.args[-1][0] for call in glow.call_args_list if len(call.args) == 7))
    assert seen == {(), (-1,)}


class TestBuildings(OpenpilotTestCase):
  def test_what_stands_in_front_covers_the_rest(self):
    rng = np.random.default_rng(2)
    for side in (-1, 1):
      for _ in range(200):
        n = int(rng.integers(1, 9))
        depth = np.sort(rng.uniform(12, 150, n))
        middle, wide, top = 268 + side * 6000 / depth, 4000 / depth, 50 - rng.uniform(4000, 9000, n) / depth
        left, right = middle - wide / 2, middle + wide / 2
        parts = {i: (x0, x1) for i, x0, x1 in uncovered(side, left, right, top)}
        for x in rng.uniform(0, 536, 40):
          covering = [i for i in range(n) if left[i] + 1.5 < x < right[i] - 1.5]
          for i in covering:
            shown = i in parts and parts[i][0] <= x <= parts[i][1]
            higher = [k for k in range(i) if k in parts and parts[k][0] - 0.6 <= x <= parts[k][1] + 0.6 and top[k] <= top[i]]
            if not higher and all(not (left[k] - 1 < x < right[k] + 1) for k in range(i)):
              assert shown, "a hole in the street"

  def test_nothing_is_the_same_twice_in_a_row_of_things(self):
    things = WORLDS["fall"].rows[0].left
    side = Side(things, {id(thing): i for i, thing in enumerate(things)}, 1)
    assert set(side.names) == set(range(len(things))) and np.ptp(side.away) > 2 and np.ptp(side.tall) > 1


class TestWhichRoad(DrawnRoadCase):
  def view(self, ready: bool = True) -> Any:
    view: Any = object.__new__(AugmentedRoadView)
    view._covered = False
    view._model_renderer, view._drawn_road = mock.Mock(), mock.Mock()
    view._drawn_road.ready.return_value = ready
    return view

  def test_off_is_the_camera_picture(self):
    ui_state.drawn_road = False
    view = self.view()
    assert view._pick_road(True) is view._model_renderer and not view._covered
    assert not view._drawn_road.mock_calls  # not even painted
    assert not view._model_renderer.mock_calls

  def test_every_alert_brings_the_camera_back_at_once(self):
    view = self.view()
    assert view._pick_road(True) is view._drawn_road and view._covered
    assert view._pick_road(False) is view._model_renderer and not view._covered
    view._model_renderer.catch_up.assert_called_once()  # so its lines do not start where they were
    view._pick_road(False)
    view._model_renderer.catch_up.assert_called_once()

  def test_the_camera_until_it_is_ready(self):
    view = self.view(ready=False)
    assert view._pick_road(True) is view._model_renderer and not view._covered

  def test_the_frames_keep_coming_while_it_is_covered(self):
    drawn = []
    fake = SimpleNamespace(draw_rectangle_rec=lambda *args: drawn.append("placeholder"), Rectangle=rl.Rectangle,
                           cpu=SimpleNamespace(target_raylib=lambda: None, nv12=lambda *args: drawn.append(args[-1])))
    self.patch(cameraview, rl=fake)
    view: Any = object.__new__(CameraView)
    view.available_streams, view._clients = [], {}  # it lets go of them in the end
    view._switching, view._new_frame, view.frame, view._placeholder_color = False, False, None, rl.BLACK
    view._stream_type = cameraview.VisionStreamType.VISION_STREAM_NARROW_ROAD
    view._ensure_connection = lambda: True
    view._calc_frame_matrix, view._frame_color = lambda rect: np.eye(3), lambda: (None, 1.0)
    frames = [SimpleNamespace(width=4, height=2, data=None, uv_offset=0, stride=4) for _ in range(3)]
    view.client = SimpleNamespace(recv=lambda timeout_ms: frames.pop(0) if frames else None, is_connected=lambda: True)
    view._covered = True
    first = frames[0]
    view._render(SCREEN)
    assert view.frame is first and not drawn
    view._render(SCREEN)
    view._covered = False
    last = frames[0]
    view._render(SCREEN)
    assert view.frame is last and drawn == [True]
    view._render(SCREEN)
    assert drawn == [True, False]
    view.client = None
    view._render(SCREEN)
    view._covered = True
    view._render(SCREEN)
    assert drawn == [True, False, "placeholder"]


class TestCatchUp(DrawnRoadCase):
  def test_the_lines_on_the_camera_picture_start_with_the_road_of_now(self):
    from openpilot.selfdrive.ui.mici.onroad.model_renderer import ModelRenderer
    renderer = ModelRenderer()
    self.drive(lane=0.0)
    renderer.catch_up()
    before = renderer._lane_lines[1].raw_points[0, 1]
    self.drive(lane=1.0)
    renderer._transform_dirty = False
    renderer.catch_up()
    assert abs(renderer._lane_lines[1].raw_points[0, 1] - (before - 1.0)) < 0.01 and renderer._transform_dirty
    self.received.clear()
    renderer.catch_up()  # nothing to catch up with


class TestWhereYouLookFrom(OpenpilotTestCase):
  def test_nothing_is_drawn_behind_the_eye(self):
    assert drawn_road.AHEAD.min() > EYE and (np.diff(drawn_road.AHEAD) > 0).all()


class Map:
  """Stands in for the follower: the shapes, and where you are on them."""

  def __init__(self, shapes: Shapes | None = None):
    self.shapes, self.fix = shapes, None
    self.told: list[float] = []
    self.knows: float | None = None
    self.along = 0.0

  def tell(self, half: float) -> bool:
    self.told.append(half)
    self.knows = half
    return True


def crossing(ends: bool = False, number: int = 1, after: int = 0, shift: float = 0.0, at: float = 100.0) -> Shapes:
  """A road across, so many meters ahead."""
  yours = Way(np.array([(0, -100), (0, at)] if ends else [(0, -100), (0, at), (0, at + 400)], float), number=1)
  roads = RoadMap([yours, Way(np.array([(-160, at), (0, at), (160, at)], float), number=2)])
  spot = roads.locate(np.zeros(2), 0.0)
  assert spot is not None
  route = roads.route(spot)
  return replace(lay(roads.around(route), route.ends, 7.0), number=number, after=after, shift=shift)


class TestSideRoads(DrawnRoadCase):
  def setUp(self):
    super().setUp()
    self.map = Map(crossing())
    self.now = 50.0
    self.patch(ui_state, map_roads=self.map)
    self.patch(side_roads, time=SimpleNamespace(monotonic=lambda: self.now))
    self.speed = 15.0
    self.drive(speed=self.speed)

  def road(self) -> DrawnRoad:
    road = DrawnRoad()
    assert self.painted(road)
    return road

  def go(self, road: DrawnRoad, seconds: float, clear: bool = True, says: bool = True) -> None:
    for i in range(round(seconds * 60)):
      self.now += 1 / 60
      self.map.along += self.speed / 60
      if says and i % 12 == 0:
        assert self.map.shapes is not None
        self.map.fix = Fix(self.now, self.map.shapes.number, self.map.along, clear)
      self.frames(road)

  def test_they_come_and_go(self):
    road = self.road()
    roads = road._side_roads
    self.go(road, 0.1, says=False)  # the shapes alone do not say where you are
    assert roads.seen == 0 and not road._side_shown
    self.go(road, 1.0)
    assert roads.seen == 1 and len(road._side_shown) == 2
    np.testing.assert_allclose(roads.moved, self.map.along, atol=0.3)
    self.go(road, 1.0, clear=False)  # a turn
    assert roads.seen == 0 and not road._side_shown
    self.go(road, 1.0)
    assert roads.seen == 1
    self.map.shapes = self.map.fix = None  # it has stopped
    self.go(road, 0.1, says=False)
    assert 0 < roads.seen < 1
    self.go(road, 1.0, says=False)
    assert roads.seen == 0

  def test_without_a_word_they_go_on_with_your_speed_for_a_while(self):
    road = self.road()
    self.go(road, 1.0)
    self.go(road, 3.0, says=False)
    np.testing.assert_allclose(road._side_roads.moved, self.map.along, atol=0.5)
    assert road._side_roads.seen == 1
    self.go(road, 2.0, says=False)
    assert road._side_roads.seen == 0

  def test_nothing_jumps(self):
    road = self.road()
    roads = road._side_roads
    self.go(road, 1.0)
    self.map.along += 5  # GPS changes its mind
    before = roads.moved
    self.go(road, 1 / 60)
    assert 0 < roads.moved - before < 0.6 and roads.seen == 1
    self.go(road, 4.0)
    np.testing.assert_allclose(roads.moved, self.map.along, atol=0.2)

    crossing_at = 100 - roads.moved
    self.map.shapes = crossing(number=2, after=1, shift=-30.0, at=70.0)  # worked out again: the same roads
    self.map.along -= 30
    self.go(road, 1 / 60)
    assert roads.shapes.number == 2 and roads.seen == 1
    np.testing.assert_allclose(70 - roads.moved, crossing_at - self.speed / 60, atol=0.1)

    self.map.along += 40  # too far off to slide there
    before = roads.moved
    self.go(road, 0.15)
    assert 0 < roads.seen < 1 and roads.moved - before < 4
    self.go(road, 1.0)
    np.testing.assert_allclose(roads.moved, self.map.along, atol=0.2)

  def test_another_road_waits_until_the_last_one_is_gone(self):
    road = self.road()
    roads = road._side_roads
    self.go(road, 1.0)
    self.map.shapes, self.map.along = crossing(number=2, at=150.0), 0.0
    self.go(road, 0.1)
    assert roads.shapes.number == 1 and 0 < roads.seen < 1
    self.go(road, 1.0)
    assert roads.shapes.number == 2 and roads.seen == 1

  def test_the_map_hears_how_wide_your_road_is(self):
    road = self.road()
    self.go(road, 3.0)
    assert len(self.map.told) == 1
    np.testing.assert_allclose(self.map.told[0], 7.5, atol=0.3)
    self.messages["modelV2"].roadEdges = [{"x": X.tolist(), "y": [at] * len(X), "z": [0.0] * len(X)} for at in (-10.0, 11.0)]
    self.go(road, 8.0)
    assert 2 <= len(self.map.told) <= 8
    np.testing.assert_allclose(self.map.told[-1], 10.5, atol=0.8)

  def test_a_new_follower_hears_it_too(self):
    road = self.road()
    self.go(road, 2.0)
    assert len(self.map.told) == 1
    self.map.knows = None  # another drive, and it was there before the first picture
    self.go(road, 2.0)
    assert len(self.map.told) == 2

  def test_every_world_by_day_and_by_night(self):
    for world in WORLDS:
      for dark in (0.0, 1.0):
        with self.subTest(world=world, dark=dark):
          self.map.shapes, self.map.along = crossing(ends=dark == 1.0), 0.0
          self.patch(ui_state, drawn_road_world=world, darkness=dark, rain_watch=SimpleNamespace(amount=dark))
          road = self.road()
          for curve in (0.0, 0.002, -0.004):
            self.drive(speed=self.speed, curve=curve)
            self.go(road, 0.6)
            assert np.isfinite(self.drawing.numbers()).all() and not road._gave_up
          self.go(road, 6.0)  # and past it
          assert np.isfinite(self.drawing.numbers()).all() and not road._gave_up

  def test_your_lines_stop_at_a_crossing(self):
    road = self.road()
    self.go(road, 2.0)

    def painted(at: float) -> bool:
      """Whether some triangle of the lines on your road covers this, so many meters ahead."""
      _, (y, *_) = road._put(np.array([at, at + 1]), 0.0)
      left, right = (float(road._x0 + (np.interp(at, drawn_road.AHEAD, edge) - road._middle) * drawn_road.FOCAL / (at - EYE)) for edge in road._edges)
      for name, args in self.drawing.calls:
        if name != "triangles":
          continue
        points, colors = np.asarray(args[0], float).reshape(-1, 3, 2), np.asarray(args[1]).reshape(-1, 3)
        inside = (points[..., 0] > left - 2).all(1) & (points[..., 0] < right + 2).all(1)
        covers = (points[..., 1].min(1) < y) & (points[..., 1].max(1) > y) & (np.right_shift(colors.astype(np.uint32), 24).max(1) > 20)
        if (inside & covers).any():
          return True
      return False
    meets = 100 - road._side_roads.moved
    assert all(painted(meets + far) for far in (-24, -14, 13, 22)) and not any(painted(meets + far) for far in (-5, 0, 5))

  def test_nothing_stands_on_them(self):
    road = self.road()
    roads = road._side_roads
    self.go(road, 1.0)
    along = np.linspace(100 - 3, 100 + 3, 7) - roads.moved
    for side in (-1, 1):
      hit = roads.blocked(0, side, np.arange(1000, 1007), along, np.full(7, 12.0), np.full(7, 2.0), 1.5)
      free = roads.blocked(1, side, np.arange(1000, 1007), along - 40, np.full(7, 12.0), np.full(7, 2.0), 1.5)
      assert hit.all() and not free.any()
    count = len(roads._blocked)
    roads.blocked(0, 1, np.arange(1005, 1012), along, np.full(7, 12.0), np.full(7, 2.0), 1.5)
    assert len(roads._blocked) == count  # five new ones, and the five behind you are forgotten

  def test_where_your_road_ends(self):
    self.map.shapes = crossing(ends=True)
    road = self.road()
    self.go(road, 1.0)
    end = road._side_roads.end
    assert end is not None and road._limit == end
    np.testing.assert_allclose(end, 100 - self.map.along, atol=0.5)
    heights = road._heights.copy()
    self.go(road, 1.0, clear=False)
    assert road._side_roads.end is None and road._limit == math.inf  # as the camera sees it again
    np.testing.assert_allclose(road._heights, heights)

  def test_the_wet_road_ends_there_too(self):
    self.map.shapes = crossing(ends=True)
    self.patch(ui_state, rain_watch=SimpleNamespace(amount=1.0))
    road = self.road()
    self.go(road, 3.0)
    assert road._wet > 0.5 and road._side_roads.end is not None
    self.drawing.calls.clear()
    heights = road._heights.copy()
    road._draw_wet_road()
    np.testing.assert_allclose(road._heights, heights)
    (_, (y, *_)) = road._put(np.array([road._side_roads.end, 200.0]), 0.0)
    yours = np.asarray(self.drawing.calls[-1][1][1])
    np.testing.assert_allclose(yours[:, 1].min(), y, atol=0.5)

  def test_nothing_stands_on_them_after_the_camera_picture_either(self):
    road = self.road()
    roads = road._side_roads
    self.go(road, 2.0)
    assert roads._blocked
    self.sm.frame += 200
    self.drawing.now += 3
    self.now += 3
    self.map.along += 3 * self.speed
    self.go(road, 0.5)
    checked = 0
    for (row, side, k), hit in roads._blocked.items():
      things = road._rows[row][1][0 if side < 0 else 1]
      every, i = road._rows[row][0].every, k % drawn_road.CYCLE
      x = k * every - road._travel
      gap = roads.shapes.off(np.array([x + roads.moved]), np.array([side * (roads.half + things.away[i])]))[0] - drawn_road.ROOM - 0.42 * things.wide[i]
      if abs(gap) > 1.5:  # it is allowed to be a little off
        assert hit == (gap < 0)
        checked += 1
    assert checked > 5

  def test_after_the_camera_picture_they_come_back_in(self):
    road = self.road()
    self.go(road, 1.0)
    self.sm.frame += 200
    self.drawing.now += 3
    self.now += 3
    self.map.along += 3 * self.speed
    self.go(road, 1 / 60)
    assert road._side_roads.seen < 0.3
    np.testing.assert_allclose(road._side_roads.moved, self.map.along, atol=0.5)
