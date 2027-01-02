"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import time
from collections.abc import Callable
from enum import Enum
from typing import Any

from openpilot.cereal import messaging, log, custom
from opendbc.car.honda.values import HondaFlags
from opendbc.car.structs import car
from opendbc.sunnypilot.car.interfaces import has_bsm
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.time_helpers import system_time_valid
from openpilot.selfdrive.navigation.helpers import latest_gps_source
from openpilot.selfdrive.ui.sunnypilot.layouts.settings.display import OnroadBrightness
from openpilot.sunnypilot.models.helpers import ACTIVE_BUNDLE_KEYS, get_active_source
from openpilot.sunnypilot.selfdrive.ui.camera_cars import CARS as CAMERA_CARS, CameraCars
from openpilot.sunnypilot.selfdrive.ui.drive_shot import ShotWatch
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import DriveTracker
from openpilot.sunnypilot.selfdrive.ui.engagement import engagement_status
from openpilot.sunnypilot.selfdrive.ui.engine_watch import EngineWatch
from openpilot.sunnypilot.selfdrive.ui.home_place import PARAM as HOME_PARAM, Whereabouts, dump_home, load_home
from openpilot.sunnypilot.selfdrive.ui.map_roads import MapRoads
from openpilot.sunnypilot.selfdrive.ui.route_line import Place
from openpilot.sunnypilot.selfdrive.ui.rain_watch import RainWatch
from openpilot.sunnypilot.selfdrive.ui.road_camera import RoadCamera
from openpilot.sunnypilot.selfdrive.ui.sky import darkness, last_position, sun_height
from openpilot.sunnypilot.selfdrive.ui.speed_notes import Slowdown, SpeedSign
from openpilot.sunnypilot.selfdrive.ui.states import PARAM as STATES_PARAM, StateWatch, dump_visited, load_visited
from openpilot.sunnypilot.selfdrive.ui.stop_helper import StopHelper
from openpilot.sunnypilot.sunnylink.sunnylink_state import SunnylinkState
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.sunnypilot.widgets.screen_saver import make_screen_saver

GearShifter = car.CarState.GearShifter
MADSState = custom.ModularAssistiveDrivingSystem.ModularAssistiveDrivingSystemState
PlanSource = custom.LongitudinalPlanSP.LongitudinalPlanSource

ONROAD_BRIGHTNESS_TIMER_PAUSED = -1
SKY_PERIOD = 20.0  # seconds between looks at where the sun is
PLACE_PERIOD = 1.0  # and between looks at where the car is
ON_THE_MOVE = 3.0  # m/s. A car without an electric mode never does this with its engine off


class OnroadTimerStatus(Enum):
  NONE = 0
  PAUSE = 1
  RESUME = 2


class UIStateSP:
  CP: "car.CarParams | None"
  has_longitudinal_control: bool
  chestnut_present: bool
  chestnut_active: bool | None
  chestnut_loading: bool
  is_metric: bool
  is_offroad: Callable[[], bool]
  sm: messaging.SubMaster
  started: bool
  ignition: bool
  received_since_started: Callable[[str], bool]

  def __init__(self):
    self.params = Params()
    self.CP_SP: custom.CarParamsSP | None = None
    self.has_icbm: bool = False
    self.is_sp_release: bool = self.params.get_bool("IsReleaseSpBranch")
    self.sm_services_ext = [
      "modelManagerSP", "selfdriveStateSP", "longitudinalPlanSP", "backupManagerSP",
      "lateralTorqueParameters", "carStateSP", "liveMapDataSP", "carParamsSP", "lateralDelay", "modelDataV2SP", "radarTracks"
    ]

    self.sunnylink_state = SunnylinkState()

    self.screensaver = make_screen_saver(self.params)
    self.screensaver_enabled: bool = False

    self.drive_tracker = DriveTracker()
    self.parked: bool = False  # in park with the car still on
    self.drive_recap: bool = True
    self.engage_glow: bool = True
    self.electric_glow: bool = True
    self.engine_watch = EngineWatch()
    self.car_looks: bool = True
    self.lane_change_light: bool = True
    self.night_strip: bool = True
    self.darkness: float = 0.0  # 0 by day, 1 at night
    self.sun: float | None = None  # its height in degrees, None when the time or the place is not known
    self.sun_climbing: bool = False  # before noon
    self._sky_time: float = float("-inf")
    self.stop_helper = StopHelper()
    self.car_on_road: bool = True
    self.drive_records: bool = True
    self.season_scenes: bool = True
    self.smooth_score: bool = True
    self.speed_limit_sign: bool = True
    self.speed_sign = SpeedSign()
    self.slow_notes: bool = True
    self.slowdown = Slowdown()
    self.traffic_timer: bool = True
    self.gap_meter: bool = True
    self.state_lines: bool = True
    self.state_watch = StateWatch(visited=load_visited(self.params.get(STATES_PARAM)))
    self.drawn_road: bool = False
    self.drawn_road_world: str = ""
    self.drawn_road_car: bool = True
    self.rain_watch = RainWatch()
    self.side_roads: bool = True
    self.real_lines: bool = True
    self.real_colors: bool = True
    self.real_sky: bool = True
    self.next_lanes: bool = True
    self.map_roads = MapRoads()
    self.road_camera = RoadCamera()
    self.camera_cars = CameraCars()
    self.drive_art: bool = True
    self.drive_shots: bool = True
    self.shot_watch = ShotWatch()
    self._was_on: bool = False
    self.home_welcome: bool = True
    self.home: Place | None = load_home(self.params.get(HOME_PARAM))
    self.whereabouts = Whereabouts()
    self._place_time: float = float("-inf")
    self._was_live: bool = False

    self.active_bundle = None
    self.model_runner_tinygrad: bool = False
    self.active_runner_tinygrad: bool = False
    self.blindspot: bool = False
    self.chevron_metrics = None
    self.custom_interactive_timeout: int = 0
    self.developer_ui = None
    self.hide_v_ego_ui: bool = False
    self.onroad_brightness: int = 0
    self.onroad_brightness_timer: int = 0
    self.onroad_brightness_timer_param: int = 0
    self.rainbow_path: bool = False
    self.road_name_toggle: bool = False
    self.rocket_fuel: bool = False
    self.speed_limit_mode = None
    self.standstill_timer: bool = False
    self.status_strip: bool = True
    self.sunnylink_enabled: bool = False
    self.torque_bar: bool = False
    self.enforce_torque_control: bool = False
    self.custom_torque_params: bool = False
    self.torque_override_enabled: bool = False
    self._sp_initialized: bool = False

  def update(self) -> None:
    if self.sunnylink_enabled:
      self.sunnylink_state.start()
    else:
      self.sunnylink_state.stop()
    self._track_drive()

  def _track_drive(self) -> None:
    live = self.started and self.received_since_started("carState")
    car_state, selfdrive_state = self.sm["carState"], self.sm["selfdriveState"]
    now, alert_type = time.monotonic(), selfdrive_state.alertType if live else ""
    self.parked = live and car_state.standstill and car_state.gearShifter == GearShifter.park
    self._watch_engine(now, live)
    if self.ignition and not self._was_on:
      self.shot_watch.start_drive()
    self._was_on = self.ignition
    # some cars do not report the speed on their dashboard
    self.drive_tracker.update(now, self.ignition, self.started,
                              speed=car_state.vEgo if live else 0.0, shown_speed=(car_state.vEgoCluster or car_state.vEgo) if live else 0.0,
                              steering=live and self.lateral_active(self),
                              alert_type=alert_type, alert_status=selfdrive_state.alertStatus.raw if live else 0,
                              accel=car_state.aEgo if live else 0.0,
                              car_ahead=self.sm["radarState"].leadOne.present, speed_limit=self._speed_limit() if live else 0.0,
                              parked=self.parked, electric=self.engine_watch.off is True)
    self._explain_speed(now, live)
    self._follow_place(now, live)

    # nobody counts the seconds in park, or while the cruise control holds the car
    waiting = live and car_state.standstill and car_state.gearShifter != GearShifter.park and not car_state.cruiseState.enabled
    self.stop_helper.update(now, waiting, alert_type, car_ahead=self.sm["radarState"].leadOne.present)

  def look_at_road(self, frame: Any) -> None:
    """The road camera's frame, each time it is on the screen. For the shot of the day."""
    if self.drive_shots and not self.parked and self.sm["carState"].vEgo > ON_THE_MOVE:
      self.shot_watch.look(time.monotonic(), frame, self.sun, self.drive_tracker.distance)

  def _watch_engine(self, now: float, live: bool) -> None:
    if live and not self._was_live:
      self.engine_watch.start_drive()
      self.rain_watch.start_drive()
    car = str(self.sm["carParams"].carFingerprint) if live and self.received_since_started("carParams") else ""
    self.engine_watch.update(now, car if self.electric_glow else "", moving=self.sm["carState"].vEgo > ON_THE_MOVE)
    self.rain_watch.update(now, car if self.drawn_road else "")
    self.map_roads.run(live and self.drawn_road and self.side_roads)
    self.road_camera.run(live and self.drawn_road and (self.real_lines or self.real_colors or self.real_sky))
    self.camera_cars.run(car in CAMERA_CARS and self.drawn_road and self.next_lanes)

  @property
  def sees_next_lanes(self) -> bool:
    """Whether this car tells about the cars in the lanes next to yours."""
    return self.CP is not None and (not self.CP.radarUnavailable or self.CP.carFingerprint in CAMERA_CARS)

  def _speed_limit(self) -> float:
    resolver = self.sm["longitudinalPlanSP"].speedLimit.resolver
    return resolver.speedLimit if self.received_since_started("longitudinalPlanSP") and resolver.speedLimitValid else 0.0

  def _explain_speed(self, now: float, live: bool) -> None:
    """The speed limit sign, and why the car slows down. Both only repeat what the planner says."""
    if not (live and self.received_since_started("longitudinalPlanSP")):
      self.speed_sign.clear()
      self.slowdown.clear()
      return
    plan, car_state = self.sm["longitudinalPlanSP"], self.sm["carState"]
    resolver, assist = plan.speedLimit.resolver, plan.speedLimit.assist
    self.speed_sign.update(self._speed_limit(), resolver.speedLimitLast if resolver.speedLimitLastValid else 0.0, resolver.speedLimitOffset,
                           car_state.vEgoCluster or car_state.vEgo, self.is_metric)
    # with your foot on the gas, or on a car whose speed sunnypilot does not set, it is not sunnypilot that slows down
    if not (self.has_longitudinal_control or self.has_icbm) or not self.sm["selfdriveState"].enabled or car_state.gasPressed:
      self.slowdown.clear()
      return
    self.slowdown.update(now, plan.longitudinalPlanSource in (PlanSource.sccVision, PlanSource.sccMap), plan.vTarget, car_state.vEgo,
                         car_state.vCruise * CV.KPH_TO_MS, resolver.speedLimitFinalLast if assist.active else None)

  def _follow_place(self, now: float, live: bool) -> None:
    """For the welcome to another state, for the line of the drive and for the welcome home. Only as long as those are on."""
    if live and not self._was_live:
      self.state_watch.start_drive()
      self.whereabouts.forget()
    self._was_live = live
    self.state_watch.update(now)
    if not live or not (self.state_lines or self.drive_art or self.home_welcome) or now - self._place_time < PLACE_PERIOD:
      return
    self._place_time = now
    source = latest_gps_source(self.sm)
    if source is None:
      return
    fix = self.sm[source]
    if self.home_welcome:
      self.whereabouts.add(now, self.drive_tracker.distance, fix.latitude, fix.longitude, fix.horizontalAccuracy)
    if self.drive_art:
      self.drive_tracker.add_place(now, fix.latitude, fix.longitude, fix.horizontalAccuracy)
    if self.state_lines:
      new = self.state_watch.look(now, fix.latitude, fix.longitude, fix.horizontalAccuracy)
      if new is not None:
        self.drive_tracker.add_new_state(new)
        self.params.put(STATES_PARAM, dump_visited(self.state_watch.visited))

  @property
  def here(self) -> Place | None:
    """Where the car is parked, None unless it is in park with GPS right now."""
    return self.whereabouts.right_now(time.monotonic()) if self.parked else None

  def set_home(self, place: Place | None) -> None:
    self.home = load_home(dump_home(place)) if place is not None else None
    if self.home is not None:
      self.params.put(HOME_PARAM, dump_home(self.home), block=True)
    else:
      self.params.remove(HOME_PARAM)

  def _update_sky(self) -> None:
    now = time.monotonic()
    if now - self._sky_time < SKY_PERIOD:
      return
    self._sky_time = now
    now_utc = datetime.datetime.now(datetime.UTC) if system_time_valid() else None
    position = last_position(self.params.get("LastGPSPositionFused"))
    self.darkness = darkness(now_utc, position)
    self.sun, self.sun_climbing = sun_height(now_utc, *position) if now_utc is not None and position is not None else (None, False)

  def onroad_brightness_handle_alerts(self, _ui_state, alert):
    if not _ui_state.received_since_started("carState"):
      return

    has_alert = _ui_state.started and self.onroad_brightness != OnroadBrightness.AUTO and alert is not None

    self.update_onroad_brightness(has_alert)
    if has_alert:
      self.reset_onroad_sleep_timer()

  def update_onroad_brightness(self, has_alert: bool) -> None:
    if has_alert:
      return

    if self.onroad_brightness_timer > 0:
      self.onroad_brightness_timer -= 1

  def reset_onroad_sleep_timer(self, timer_status: OnroadTimerStatus = OnroadTimerStatus.NONE) -> None:
    # Toggling from active state to inactive
    if timer_status == OnroadTimerStatus.PAUSE and self.onroad_brightness_timer != ONROAD_BRIGHTNESS_TIMER_PAUSED:
      self.onroad_brightness_timer = ONROAD_BRIGHTNESS_TIMER_PAUSED
    # Toggling from a previously inactive state or resetting an active timer
    elif (self.onroad_brightness_timer_param >= 0 and self.onroad_brightness != OnroadBrightness.AUTO and
          self.onroad_brightness_timer != ONROAD_BRIGHTNESS_TIMER_PAUSED) or timer_status == OnroadTimerStatus.RESUME:
      if self.onroad_brightness == OnroadBrightness.AUTO_DARK:
        self.onroad_brightness_timer = 15 * gui_app.target_fps
      else:
        self.onroad_brightness_timer = self.onroad_brightness_timer_param * gui_app.target_fps

  @property
  def onroad_brightness_timer_expired(self) -> bool:
    return self.onroad_brightness != OnroadBrightness.AUTO and self.onroad_brightness_timer == 0

  @property
  def auto_onroad_brightness(self) -> bool:
    return self.onroad_brightness in (OnroadBrightness.AUTO, OnroadBrightness.AUTO_DARK)

  @staticmethod
  def lateral_active(_ui_state) -> bool:
    if _ui_state.sm.valid["selfdriveStateSP"]:
      mads = _ui_state.sm["selfdriveStateSP"].mads
      if mads.available:
        return mads.enabled and mads.state != MADSState.paused
    return _ui_state.status.value in ("engaged", "lat_only")

  update_status = staticmethod(engagement_status)

  def update_params(self) -> None:
    CP_SP_bytes = self.params.get("CarParamsSPPersistent")
    if CP_SP_bytes is not None:
      self.CP_SP = messaging.log_from_bytes(CP_SP_bytes, custom.CarParamsSP)
      self.has_icbm = self.CP_SP.intelligentCruiseButtonManagementAvailable and self.params.get_bool("IntelligentCruiseButtonManagement")

    self._enforce_constraints()
    source = get_active_source(chestnut=self.chestnut_present, chestnut_active=self.chestnut_active,
                               chestnut_loading=self.chestnut_loading, offroad=self.is_offroad())
    self.active_bundle = self.params.get(ACTIVE_BUNDLE_KEYS[source])
    self.model_runner_tinygrad = self.active_bundle is not None and self.active_bundle.get("runner") == "tinygrad"
    # runner the manager launches (process_config.is_tinygrad_model); with a chestnut the big slot decides
    self.active_runner_tinygrad = self.params.get("ModelRunnerTypeCache") == custom.ModelManagerSP.Runner.tinygrad
    # stock only counts the default big model's compiled pkl. a downloaded big bundle runs on the
    # chestnut just the same, so ChestnutState has to see it as available too.
    self.chestnut_compiled = self.chestnut_compiled or self.model_runner_tinygrad
    self.blindspot = self.params.get_bool("BlindSpot")
    self.chevron_metrics = self.params.get("ChevronInfo")
    self.custom_interactive_timeout = self.params.get("InteractivityTimeout", return_default=True)
    self.car_looks = bool(self.params.get("CarLooks", return_default=True))
    self.car_on_road = bool(self.params.get("CarOnRoad", return_default=True))
    self.developer_ui = self.params.get("DevUIInfo")
    self.drawn_road = self.params.get_bool("DrawnRoad")
    self.drawn_road_world = self.params.get("DrawnRoadWorld", return_default=True)
    self.drawn_road_car = bool(self.params.get("DrawnRoadCar", return_default=True))
    self.drive_art = bool(self.params.get("DriveArt", return_default=True))
    self.drive_recap = bool(self.params.get("DriveRecap", return_default=True))
    self.drive_records = bool(self.params.get("DriveRecords", return_default=True))
    self.drive_shots = bool(self.params.get("DriveShots", return_default=True))
    self.electric_glow = bool(self.params.get("ElectricGlow", return_default=True))
    self.engage_glow = bool(self.params.get("EngageGlow", return_default=True))
    self.hide_v_ego_ui = self.params.get_bool("HideVEgoUI")
    self.home_welcome = bool(self.params.get("HomeWelcome", return_default=True))
    self.lane_change_light = bool(self.params.get("LaneChangeLight", return_default=True))
    self.next_lanes = bool(self.params.get("DrawnRoadNextLanes", return_default=True))
    self.night_strip = bool(self.params.get("NightStrip", return_default=True))
    self.onroad_brightness = int(float(self.params.get("OnroadScreenOffBrightness", return_default=True)))
    self.onroad_brightness_timer_param = self.params.get("OnroadScreenOffTimer", return_default=True)
    self.rainbow_path = self.params.get_bool("RainbowMode")
    self.real_colors = bool(self.params.get("DrawnRoadRealColors", return_default=True))
    self.real_lines = bool(self.params.get("DrawnRoadRealLines", return_default=True))
    self.real_sky = bool(self.params.get("DrawnRoadRealSky", return_default=True))
    self.road_name_toggle = self.params.get_bool("RoadNameToggle")
    self.rocket_fuel = self.params.get_bool("RocketFuel")
    self.season_scenes = bool(self.params.get("SeasonScenes", return_default=True))
    self.side_roads = bool(self.params.get("DrawnRoadSideRoads", return_default=True))
    self.slow_notes = bool(self.params.get("SlowdownNotes", return_default=True))
    self.smooth_score = bool(self.params.get("SmoothScore", return_default=True))
    self.speed_limit_mode = self.params.get("SpeedLimitMode", return_default=True)
    self.speed_limit_sign = bool(self.params.get("SpeedLimitSign", return_default=True))
    self.standstill_timer = self.params.get_bool("StandstillTimer")
    self.state_lines = bool(self.params.get("StateWelcome", return_default=True))
    self.status_strip = bool(self.params.get("StatusStrip", return_default=True))
    self.sunnylink_enabled = self.params.get_bool("SunnylinkEnabled")
    self.torque_bar = self.params.get_bool("TorqueBar")
    self.traffic_timer = bool(self.params.get("TrafficTimer", return_default=True))
    self.gap_meter = bool(self.params.get("GapMeter", return_default=True))
    self.enforce_torque_control = self.params.get_bool("EnforceTorqueControl")
    self.custom_torque_params = self.params.get_bool("CustomTorqueParams")
    self.torque_override_enabled = self.params.get_bool("TorqueParamsOverrideEnabled")
    self.torque_override_lat_accel_factor = float(self.params.get("TorqueParamsOverrideLatAccelFactor", return_default=True))
    self.torque_override_friction = float(self.params.get("TorqueParamsOverrideFriction", return_default=True))
    self.true_v_ego_ui = self.params.get_bool("TrueVEgoUI")
    self.turn_signals = self.params.get_bool("ShowTurnSignals")
    self.boot_offroad_mode = self.params.get("DeviceBootMode", return_default=True)
    self.always_offroad = self.params.get_bool("OffroadMode")
    self.screensaver_enabled = self.params.get_bool("ScreenSaverEnabled")
    self._update_sky()

    if not self._sp_initialized:
      self._sp_initialized = True
      self.reset_onroad_sleep_timer()

  def _enforce_constraints(self) -> None:
    has_long = self.has_longitudinal_control
    CP = self.CP

    if CP is not None:
      if self.params.get_bool("EnforceTorqueControl") and self.params.get_bool("NeuralNetworkLateralControl"):
        self.params.put_bool("EnforceTorqueControl", False, block=True)
        self.params.put_bool("NeuralNetworkLateralControl", False, block=True)

      if self.params.get_bool("LateralJerkTorqueController") and self.params.get_bool("NeuralNetworkLateralControl"):
        self.params.put_bool("LateralJerkTorqueController", False, block=True)
        self.params.put_bool("NeuralNetworkLateralControl", False, block=True)

      # Angle or curvature steering: no torque-based lateral controls
      if CP.steerControlType != car.CarParams.SteerControlType.torque:
        self.params.remove("EnforceTorqueControl")
        self.params.remove("NeuralNetworkLateralControl")
        self.params.remove("LateralJerkTorqueController")

      # Alpha longitudinal: clear if not available
      if not CP.alphaLongitudinalAvailable:
        self.params.remove("AlphaLongitudinalEnabled")

      # Honda enforce-stock-longitudinal is Nidec-only; Bosch selects stock vs. openpilot longitudinal
      # with the alpha longitudinal toggle. Only cleared offroad: the Bosch CarController watches this
      # param together with AlphaLongitudinalEnabled and applies a change through an onroad cycle, so
      # clearing it mid-drive would cycle card without the user touching a toggle.
      if CP.brand == "honda" and CP.flags & HondaFlags.BOSCH and self.is_offroad():
        self.params.remove("HondaEnforceStockLongitudinal")

      # BSM not available: clear BSM-dependent settings
      if not has_bsm(CP, self.CP_SP):
        self.params.remove("AutoLaneChangeBsmDelay")
    else:
      # No CarParams: clear all car-dependent params as safety default
      self.params.remove("EnforceTorqueControl")
      self.params.remove("NeuralNetworkLateralControl")
      self.params.remove("LateralJerkTorqueController")
      self.params.remove("AlphaLongitudinalEnabled")

    if not has_long:
      self.params.remove("ExperimentalMode")

    # ICBM: clear if not available or if full longitudinal control is active
    if self.CP_SP is not None:
      if not self.CP_SP.intelligentCruiseButtonManagementAvailable or has_long:
        self.params.remove("IntelligentCruiseButtonManagement")
        self.has_icbm = False
    else:
      self.params.remove("IntelligentCruiseButtonManagement")
      self.has_icbm = False

    # Cruise features requiring longitudinal or ICBM
    if not (has_long or self.has_icbm):
      self.params.remove("CustomAccIncrementsEnabled")
      self.params.remove("SmartCruiseControlVision")
      self.params.remove("SmartCruiseControlMap")


class DeviceSP:
  def __init__(self):
    self._blocked_by_screensaver: bool = False

  def _set_awake(self, on: bool, _ui_state):
    self._blocked_by_screensaver = False

    if not on and _ui_state.screensaver_enabled:
      if _ui_state.screensaver.was_dismissed:
        self.dismiss_screensaver(_ui_state)
      elif _ui_state.screensaver.is_active:
        self._blocked_by_screensaver = True
      else:
        _ui_state.screensaver.initialize()
        gui_app.push_widget(_ui_state.screensaver)
        self._blocked_by_screensaver = True
    else:
      self.dismiss_screensaver(_ui_state)

    # blocked runs every frame, so write only when actually sleeping
    if _ui_state.boot_offroad_mode == 1 and not on and not self._blocked_by_screensaver:
      _ui_state.params.put_bool("OffroadMode", True)

  def dismiss_screensaver(self, _ui_state) -> None:
    if gui_app.get_active_widget() == _ui_state.screensaver:
      gui_app.pop_widget()
    self._blocked_by_screensaver = False

  @staticmethod
  def set_onroad_brightness(_ui_state, awake: bool, cur_brightness: float, auto_floor: float, backlight_min: float) -> float:
    """The onroad brightness setting applied to the auto brightness. auto_floor is upstream's own lowest
    auto level: an alert never shows darker than that, whatever the setting or the timer."""
    if not awake or not _ui_state.started:
      return cur_brightness

    if _ui_state.sm['selfdriveState'].alertSize != log.SelfdriveState.AlertSize.none:
      return max(auto_floor, cur_brightness)

    if _ui_state.onroad_brightness_timer != 0:
      if _ui_state.onroad_brightness == OnroadBrightness.AUTO_DARK:
        return max(backlight_min, cur_brightness)
      return cur_brightness

    # 0: Auto (Default), 1: Auto (Dark), 2: Screen Off
    if _ui_state.onroad_brightness == OnroadBrightness.AUTO:
      return cur_brightness
    if _ui_state.onroad_brightness == OnroadBrightness.AUTO_DARK:
      return cur_brightness
    if _ui_state.onroad_brightness == OnroadBrightness.SCREEN_OFF:
      return 0.0

    # 3-22: 5% - 100%
    return float((_ui_state.onroad_brightness - 2) * 5)

  @staticmethod
  def backlight_and_dim(brightness: float, backlight_min: float, dims: bool) -> tuple[int, float]:
    """(backlight, UI dim) for a brightness. Where upstream dims the UI below the backlight's floor (mici,
    whose panel can't show a lower backlight), sunnypilot's darker settings do the same. Elsewhere (tizi,
    which upstream never dims) they drive the backlight itself, without drawing a full-screen overlay every
    frame. 0 is screen off: the backlight off, nothing to dim."""
    if brightness <= 0:
      return 0, 0.0
    if dims:
      return round(max(brightness, backlight_min)), max(0.0, 1 - brightness / backlight_min)
    return round(brightness), 0.0

  @staticmethod
  def set_min_onroad_brightness(_ui_state, min_brightness: float) -> float:
    if _ui_state.onroad_brightness == OnroadBrightness.AUTO_DARK:
      min_brightness = 10

    return min_brightness

  @staticmethod
  def wake_from_dimmed_onroad_brightness(_ui_state, evs) -> None:
    if _ui_state.started and (_ui_state.onroad_brightness_timer_expired or _ui_state.onroad_brightness == OnroadBrightness.AUTO_DARK):
      if any(ev.left_down for ev in evs):
        if _ui_state.onroad_brightness_timer_expired:
          gui_app.mouse_events.clear()
        _ui_state.reset_onroad_sleep_timer()
