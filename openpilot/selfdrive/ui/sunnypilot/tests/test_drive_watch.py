"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import time
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np

from openpilot.cereal import custom, messaging
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot import ui_state as ui_state_sp
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.ui.camera_cars import CameraCars
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import DriveTracker
from openpilot.sunnypilot.selfdrive.ui.engine_watch import EngineWatch
from openpilot.sunnypilot.selfdrive.ui.home_place import Whereabouts
from openpilot.sunnypilot.selfdrive.ui.map_roads import MapRoads
from openpilot.sunnypilot.selfdrive.ui.rain_watch import RainWatch
from openpilot.sunnypilot.selfdrive.ui.road_camera import RoadCamera
from openpilot.sunnypilot.selfdrive.ui.speed_notes import Slowdown, SpeedSign, Why
from openpilot.sunnypilot.selfdrive.ui.states import StateFinder, StateWatch

MPH = CV.MPH_TO_MS
PlanSource = custom.LongitudinalPlanSP.LongitudinalPlanSource


class TestDriveWatch(OpenpilotTestCase):
  """What ui_state makes of the real messages."""

  def setUp(self):
    super().setUp()
    self.now = 100.0
    self.messages: dict[str, Any] = {name: getattr(messaging.new_message(name), name) for name in
                                     ("carState", "carParams", "selfdriveState", "longitudinalPlanSP", "radarState", "gpsLocation", "gpsLocationExternal")}
    fake_sm: Any = mock.MagicMock()
    fake_sm.__getitem__.side_effect = lambda name: self.messages[name]
    fake_sm.valid = {"gpsLocation": True, "gpsLocationExternal": True, "selfdriveStateSP": False}
    fake_sm.recv_time = {"gpsLocation": float("inf"), "gpsLocationExternal": float("inf")}
    fake_sm.logMonoTime = {"gpsLocation": 2, "gpsLocationExternal": 1}
    self.params = Params()
    self.rpm, self.asked = 1200, []
    self.engine = EngineWatch(lambda: None)
    self.patch(mock.patch.object(self.engine, "_read", self.read_engine))
    self.rain = mock.Mock(spec=RainWatch)
    self.map_roads, self.road_camera, self.camera_cars = mock.Mock(spec=MapRoads), mock.Mock(spec=RoadCamera), mock.Mock(spec=CameraCars)
    self.watch = StateWatch(dict, [])
    square = np.array([(-109.05, 37.0), (-109.05, 41.0), (-102.05, 41.0), (-102.05, 37.0)])
    self.watch._loading, self.watch._finder = True, StateFinder({"CO": [square], "WY": [square + (0, 4)]})
    for name, value in {"sm": fake_sm, "params": self.params, "started": True, "ignition": True, "received_since_started": lambda service: True,
                        "is_metric": False, "has_longitudinal_control": False, "has_icbm": True, "drive_tracker": DriveTracker(),
                        "speed_sign": SpeedSign(), "slowdown": Slowdown(), "state_watch": self.watch, "drive_art": True, "state_lines": True,
                        "_place_time": float("-inf"), "_was_live": False, "parked": False, "engine_watch": self.engine, "electric_glow": True,
                        "rain_watch": self.rain, "drawn_road": True, "side_roads": True, "map_roads": self.map_roads,
                        "real_lines": True, "real_colors": False, "real_sky": False, "road_camera": self.road_camera,
                        "next_lanes": True, "camera_cars": self.camera_cars,
                        "home_welcome": True, "whereabouts": Whereabouts()}.items():
      self.patch(mock.patch.object(ui_state, name, value))
    self.patch(mock.patch.object(ui_state_sp, "time", SimpleNamespace(monotonic=lambda: self.now)))
    self.patch(mock.patch("openpilot.selfdrive.ui.sunnypilot.ui_state.latest_gps_source", lambda sm: self.gps))
    self.gps: str | None = "gpsLocation"

    self.messages["selfdriveState"].enabled = True
    car = self.messages["carState"]
    car.vEgo = car.vEgoCluster = 55 * MPH
    car.vCruise = 55 * CV.MPH_TO_KPH
    self.plan = self.messages["longitudinalPlanSP"]
    self.plan.vTarget = 55 * MPH

  def patch(self, patcher):
    patcher.start()
    self.addCleanup(patcher.stop)

  def read_engine(self, source) -> int:
    self.asked.append(source.address)
    return self.rpm

  def run_for(self, seconds: float, step: float = 0.05):
    for _ in range(round(seconds / step)):
      self.now += step
      ui_state._track_drive()

  def curve(self):
    self.plan.longitudinalPlanSource = PlanSource.sccVision
    self.plan.vTarget = 38 * MPH

  def test_sign(self):
    resolver = self.plan.speedLimit.resolver
    resolver.speedLimit, resolver.speedLimitValid, resolver.speedLimitOffset = 45 * MPH, True, 5 * MPH
    self.run_for(0.1)
    assert (ui_state.speed_sign.limit, ui_state.speed_sign.over) == (45, True)
    resolver.speedLimit, resolver.speedLimitValid, resolver.speedLimitLast, resolver.speedLimitLastValid = 0, False, 45 * MPH, True
    self.run_for(0.1)
    assert (ui_state.speed_sign.limit, ui_state.speed_sign.known_now, ui_state.speed_sign.over) == (45, False, False)

  def test_curve_note_on_both_kinds_of_cars(self):
    self.curve()
    for icbm, long in ((True, False), (False, True)):
      with mock.patch.object(ui_state, "has_icbm", icbm), mock.patch.object(ui_state, "has_longitudinal_control", long):
        ui_state.slowdown.clear()
        self.run_for(1)
        assert ui_state.slowdown.why == Why.CURVE

  def test_no_note_unless_sunnypilot_has_the_speed(self):
    self.curve()
    with mock.patch.object(ui_state, "has_icbm", False):
      self.run_for(1)
      assert ui_state.slowdown.why is None
    self.messages["selfdriveState"].enabled = False
    self.run_for(1)
    assert ui_state.slowdown.why is None
    self.messages["selfdriveState"].enabled, self.messages["carState"].gasPressed = True, True
    self.run_for(1)
    assert ui_state.slowdown.why is None

  def test_new_limit_note(self):
    self.plan.speedLimit.assist.active = True
    self.plan.speedLimit.resolver.speedLimitFinalLast = 55 * MPH
    self.run_for(1)
    assert ui_state.slowdown.why is None
    self.plan.speedLimit.resolver.speedLimitFinalLast = 45 * MPH
    self.run_for(1)
    assert ui_state.slowdown.why == Why.LIMIT

  def go(self, a: float, b: float, seconds: int = 60):
    fix = self.messages["gpsLocation"]
    fix.hasFix, fix.longitude, fix.horizontalAccuracy = True, -104.9, 3.0
    for latitude in np.linspace(a, b, seconds):
      fix.latitude = float(latitude)
      self.run_for(1, 1.0)

  def test_when_it_looks_for_the_shot_of_the_day(self):
    watch, frame = mock.Mock(), object()
    self.patch(mock.patch.object(ui_state, "shot_watch", watch))
    self.patch(mock.patch.object(ui_state, "sun", -1.0))
    self.patch(mock.patch.object(ui_state, "drive_shots", True))
    self.patch(mock.patch.object(ui_state, "_was_on", False))
    self.run_for(10)
    watch.start_drive.assert_called_once()
    ui_state.look_at_road(frame)
    (now, seen, sun, distance), _ = watch.look.call_args
    assert (now, seen, sun) == (self.now, frame, -1.0) and 200 < distance < 260

    car = self.messages["carState"]
    for change in ({"vEgo": 0.0}, {"vEgo": 0.0, "standstill": True, "gearShifter": "park"}):
      for name, value in change.items():
        setattr(car, name, value)
      self.run_for(1)
      ui_state.look_at_road(frame)
    car.vEgo = 20.0
    car.standstill = False
    self.run_for(1)
    with mock.patch.object(ui_state, "drive_shots", False):
      ui_state.look_at_road(frame)
    assert watch.look.call_count == 1

    ui_state.ignition = ui_state.started = False
    self.run_for(1)
    assert watch.start_drive.call_count == 1  # the recap still needs it
    ui_state.ignition = ui_state.started = True
    self.run_for(1)
    assert watch.start_drive.call_count == 2

  def test_the_wipers_are_only_watched_for_the_drawn_road(self):
    self.messages["carParams"].carFingerprint = "HONDA_CRV_6G"
    self.run_for(1)
    assert self.rain.start_drive.call_count == 1 and self.rain.update.call_args.args[1] == "HONDA_CRV_6G"
    with mock.patch.object(ui_state, "drawn_road", False):
      self.run_for(1)
    assert self.rain.update.call_args.args[1] == ""

  def test_the_helpers_only_run_for_what_is_on(self):
    def on() -> tuple[bool, ...]:
      self.run_for(0.2)
      return tuple(helper.run.call_args.args[0] for helper in (self.map_roads, self.road_camera, self.camera_cars))
    self.messages["carParams"].carFingerprint = "HONDA_CRV_6G"
    assert on() == (True, True, True)
    for name, without in (("drawn_road", (False, False, False)), ("side_roads", (False, True, True)), ("real_lines", (True, False, True)),
                          ("next_lanes", (True, True, False)), ("started", (False, False, False))):
      with mock.patch.object(ui_state, name, False):
        assert on() == without
      assert on() == (True, True, True)
    for name in ("real_lines", "real_colors", "real_sky"):  # any of them takes the camera
      with mock.patch.object(ui_state, "real_lines", False), mock.patch.object(ui_state, name, True):
        assert on() == (True, True, True)
    self.messages["carParams"].carFingerprint = "TOYOTA_COROLLA_TSS2"  # its radar tells
    assert on() == (True, True, False)

  def test_electric_miles_of_the_hybrid(self):
    self.messages["carParams"].carFingerprint = "HONDA_CRV_6G"
    self.run_for(20)
    assert ui_state.engine_watch.off is None
    self.rpm = 0
    self.run_for(20)
    assert ui_state.engine_watch.off is True
    ui_state.ignition = ui_state.started = False
    self.run_for(0.2)
    drive = ui_state.drive_tracker.take_finished()
    assert drive is not None and 0.45 < drive.electric / drive.distance < 0.5
    assert ui_state.engine_watch.off is None  # and nothing glows with the car off

  def test_no_one_looks_at_the_engine_of_another_car_or_with_it_switched_off(self):
    self.rpm = 0
    self.messages["carParams"].carFingerprint = "TOYOTA_COROLLA_TSS2"
    self.run_for(5)
    self.messages["carParams"].carFingerprint = "HONDA_CRV_6G"
    with mock.patch.object(ui_state, "electric_glow", False):
      self.run_for(5)
    assert not self.asked and ui_state.engine_watch.off is None

  def test_parked_at_home(self):
    home = (40.98, -104.9)
    self.go(40.95, 40.98)
    assert ui_state.here is None  # not on the move
    distance = ui_state.drive_tracker.distance
    assert ui_state.whereabouts.at(home, distance) and not ui_state.whereabouts.at((40.95, -104.9), distance)
    self.messages["carState"].vEgo, self.messages["carState"].standstill = 0.0, True
    self.messages["carState"].gearShifter = "park"
    self.go(40.98, 40.98, 3)
    assert ui_state.here == home
    self.gps = None
    self.run_for(20)
    assert ui_state.here is None and ui_state.whereabouts.at(home, distance)  # in the garage it is still home

  def test_places_and_states(self):
    self.go(40.95, 40.98)
    self.go(40.98, 41.03, 120)
    ui_state.ignition = ui_state.started = False
    self.run_for(0.2)
    drive = ui_state.drive_tracker.take_finished()
    assert drive is not None and drive.new_states == ["CO", "WY"] and len(drive.places) > 50
    for _ in range(100):  # saved on the side
      if self.params.get("StatesVisited") == {"states": ["CO", "WY"]}:
        break
      time.sleep(0.01)
    assert self.params.get("StatesVisited") == {"states": ["CO", "WY"]}

  def test_switched_off_nothing_is_kept(self):
    with mock.patch.object(ui_state, "drive_art", False), mock.patch.object(ui_state, "state_lines", False), \
         mock.patch.object(ui_state, "home_welcome", False):
      self.go(40.95, 41.03)
      ui_state.ignition = ui_state.started = False
      self.run_for(0.2)
    drive = ui_state.drive_tracker.take_finished()
    assert drive is not None and drive.places == [] and drive.new_states == [] and self.watch.visited == []
    assert ui_state.whereabouts._place is None

  def test_in_park(self):
    car = self.messages["carState"]
    self.run_for(100)
    for gear, standstill, parked in (("drive", True, False), ("park", False, False), ("park", True, True), ("reverse", True, False)):
      car.gearShifter, car.standstill, car.vEgo = gear, standstill, 0.0
      self.run_for(0.1)
      assert ui_state.parked == parked
    assert ui_state.drive_tracker.take_finished() is None
    car.gearShifter = "park"
    self.run_for(2)
    drive = ui_state.drive_tracker.take_finished()
    assert drive is not None and drive.distance > 2000
    ui_state.started = False  # the message is still there, but it is an old one
    self.run_for(0.1)
    assert not ui_state.parked

  def test_without_gps(self):
    self.gps = None
    self.go(40.95, 41.03)
    assert self.watch.current is None
