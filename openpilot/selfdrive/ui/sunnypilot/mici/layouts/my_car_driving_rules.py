"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from dataclasses import dataclass
from enum import Enum

from opendbc.sunnypilot.car.interfaces import has_bsm
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_rules import car_known
from openpilot.sunnypilot.mads.helpers import MadsSteeringModeOnBrake, get_mads_limited_brands
from openpilot.sunnypilot.selfdrive.controls.lib.auto_lane_change import AutoLaneChangeMode

# Rules for the driving options behind the comma four "my car" page: sunnypilot settings that the
# small screen had no switch for. Which ones a car gets, when each may be changed, and what a
# change writes. No UI in here, so it can be tested without a window.
#
# Nothing here is a new feature. Every setting is sunnypilot's own, and every rule mirrors the big
# screen menu, or is stricter than it:
#   MadsSteeringMode, MadsUnifiedEngagementMode, MadsMainCruiseAllowed
#       layouts/settings/steering_sub_layouts/mads_settings.py, opened from steering.py
#   AutoLaneChangeTimer, AutoLaneChangeBsmDelay, RoadEdgeLaneChangeEnabled
#       layouts/settings/steering_sub_layouts/lane_change_settings.py
#   BlinkerPauseLateralControl, BlinkerMinLateralControlSpeed
#       layouts/settings/steering.py
#   CustomAccIncrementsEnabled, CustomAccShortPressIncrement, CustomAccLongPressIncrement
#       layouts/settings/cruise.py

MADS = "Mads"
MADS_STEERING_MODE = "MadsSteeringMode"
MADS_UNIFIED = "MadsUnifiedEngagementMode"
MADS_MAIN_CRUISE = "MadsMainCruiseAllowed"
LANE_CHANGE_MODE = "AutoLaneChangeTimer"
LANE_CHANGE_BSM = "AutoLaneChangeBsmDelay"
ROAD_EDGE = "RoadEdgeLaneChangeEnabled"
BLINKER_PAUSE = "BlinkerPauseLateralControl"
BLINKER_SPEED = "BlinkerMinLateralControlSpeed"
ACC_STEPS = "CustomAccIncrementsEnabled"
ACC_SHORT = "CustomAccShortPressIncrement"
ACC_LONG = "CustomAccLongPressIncrement"


class Group(Enum):
  """One sub-page each."""
  MADS = "mads"
  LANE_CHANGE = "lane_change"
  CRUISE_STEPS = "cruise_steps"


# the order of the cards on each sub-page
GROUP_KEYS = {
  Group.MADS: (MADS_STEERING_MODE, MADS_UNIFIED, MADS_MAIN_CRUISE),
  Group.LANE_CHANGE: (LANE_CHANGE_MODE, LANE_CHANGE_BSM, ROAD_EDGE, BLINKER_PAUSE, BLINKER_SPEED),
  Group.CRUISE_STEPS: (ACC_STEPS, ACC_SHORT, ACC_LONG),
}

# on or off
TOGGLE_KEYS = (MADS_UNIFIED, MADS_MAIN_CRUISE, LANE_CHANGE_BSM, ROAD_EDGE, BLINKER_PAUSE, ACC_STEPS)

# one of a few values. Each list is the big screen's own list, or a part of it.
STEERING_MODES = (MadsSteeringModeOnBrake.REMAIN_ACTIVE, MadsSteeringModeOnBrake.PAUSE, MadsSteeringModeOnBrake.DISENGAGE)
LANE_CHANGE_MODES = (AutoLaneChangeMode.OFF, AutoLaneChangeMode.NUDGE, AutoLaneChangeMode.NUDGELESS, AutoLaneChangeMode.HALF_SECOND,
                     AutoLaneChangeMode.ONE_SECOND, AutoLaneChangeMode.TWO_SECONDS, AutoLaneChangeMode.THREE_SECONDS)
BLINKER_SPEEDS_MPH = (10, 15, 20, 25, 30, 35, 40, 45, 50)  # the big screen takes any multiple of 5 up to 255
BLINKER_SPEEDS_KPH = (20, 30, 40, 50, 60, 70, 80)
ACC_SHORT_STEPS = (1, 2, 3, 5, 10)  # the big screen takes 1 to 10
ACC_LONG_STEPS = (1, 5, 10)
CHOICE_KEYS = (MADS_STEERING_MODE, LANE_CHANGE_MODE, BLINKER_SPEED, ACC_SHORT, ACC_LONG)


class Lock(Enum):
  """Why a setting that is on the page cannot be changed right now."""
  NONE = "none"
  CAR_ON = "car_on"      # only while the car is off
  ENGAGED = "engaged"    # only while sunnypilot is not engaged
  MADS_OFF = "mads_off"  # needs MADS turned on
  NO_TIMER = "no_timer"  # needs an auto lane change mode that does not wait for a nudge


@dataclass(frozen=True)
class Offer:
  key: str
  lock: Lock = Lock.NONE

  @property
  def enabled(self) -> bool:
    return self.lock == Lock.NONE


@dataclass(frozen=True)
class Facts:
  """Everything the rules look at, read once."""
  has_long: bool           # ui_state.has_longitudinal_control
  has_icbm: bool           # ui_state.has_icbm
  has_bsm: bool            # the car reports blind spots
  mads_limited: bool       # the car supports only the fixed MADS settings (Rivian, most Tesla)
  mads_on: bool
  lane_change_mode: int
  blinker_pause_on: bool
  acc_steps_on: bool
  engaged: bool
  offroad: bool


def current(params, key: str) -> bool | int:
  """A setting's value, with sunnypilot's default when it was never set."""
  value = params.get(key, return_default=True)
  return bool(value) if key in TOGGLE_KEYS else int(value or 0)


def read_facts(params, CP, CP_SP, *, has_long: bool, has_icbm: bool, engaged: bool, offroad: bool) -> Facts:
  known = car_known(CP)
  return Facts(
    has_long=has_long,
    has_icbm=has_icbm,
    has_bsm=known and has_bsm(CP, CP_SP),
    mads_limited=known and CP_SP is not None and get_mads_limited_brands(CP, CP_SP, params),
    mads_on=bool(params.get(MADS, return_default=True)),
    lane_change_mode=int(current(params, LANE_CHANGE_MODE)),
    blinker_pause_on=bool(current(params, BLINKER_PAUSE)),
    acc_steps_on=bool(current(params, ACC_STEPS)),
    engaged=engaged,
    offroad=offroad,
  )


def offered_options(CP, facts: Facts) -> dict[Group, list[Offer]]:
  """The settings for this car, by sub-page, in card order. A group the car does not get is left out."""
  if not car_known(CP):
    return {}

  groups: dict[Group, list[Offer]] = {}

  # steering.py opens the MADS settings only while the car is off and MADS is on. On a car with limited
  # MADS support the big screen shows them fixed, so here they are left out.
  if not facts.mads_limited:
    lock = Lock.CAR_ON if not facts.offroad else (Lock.NONE if facts.mads_on else Lock.MADS_OFF)
    groups[Group.MADS] = [Offer(key, lock) for key in GROUP_KEYS[Group.MADS]]

  # lane_change_settings.py: always open. Stricter here: the mode does not change while engaged.
  lane = [Offer(LANE_CHANGE_MODE, Lock.ENGAGED if facts.engaged else Lock.NONE)]
  if facts.has_bsm:  # only with blind spot monitoring, and only once a lane change can start without a nudge
    lane.append(Offer(LANE_CHANGE_BSM, Lock.NONE if facts.lane_change_mode > AutoLaneChangeMode.NUDGE else Lock.NO_TIMER))
  lane.append(Offer(ROAD_EDGE))
  # steering.py: the speed shows once the toggle is on
  lane.append(Offer(BLINKER_PAUSE))
  if facts.blinker_pause_on:
    lane.append(Offer(BLINKER_SPEED))
  groups[Group.LANE_CHANGE] = lane

  # cruise.py: sunnypilot has to own the set speed, either with its own speed control on a car whose
  # cruise computer does not keep the speed, or with ICBM. Only while the car is off.
  if (facts.has_long and not CP.pcmCruise) or facts.has_icbm:
    lock = Lock.NONE if facts.offroad else Lock.CAR_ON
    steps = [Offer(ACC_STEPS, lock)]
    if facts.acc_steps_on:
      steps += [Offer(ACC_SHORT, lock), Offer(ACC_LONG, lock)]
    groups[Group.CRUISE_STEPS] = steps

  return groups


def group_lock(offers: list[Offer]) -> Lock:
  """The lock on a whole sub-page: set when every setting on it is locked for the same reason."""
  locks = {offer.lock for offer in offers}
  return locks.pop() if len(locks) == 1 else Lock.NONE


def choices(key: str, is_metric: bool = False) -> tuple[int, ...]:
  assert key in CHOICE_KEYS, key
  if key == MADS_STEERING_MODE:
    return STEERING_MODES
  if key == LANE_CHANGE_MODE:
    return LANE_CHANGE_MODES
  if key == BLINKER_SPEED:
    return BLINKER_SPEEDS_KPH if is_metric else BLINKER_SPEEDS_MPH
  return ACC_SHORT_STEPS if key == ACC_SHORT else ACC_LONG_STEPS


def needs_confirm(key: str, value: int, now: int) -> bool:
  """Going from a lane change you start with a nudge to one that starts by itself asks for a slide to confirm first."""
  return key == LANE_CHANGE_MODE and value > AutoLaneChangeMode.NUDGE >= now


def apply_toggle(params, key: str, state: bool) -> None:
  assert key in TOGGLE_KEYS, key
  params.put_bool(key, state, block=True)


def apply_choice(params, key: str, value: int, is_metric: bool = False) -> None:
  assert value in choices(key, is_metric), (key, value)
  params.put(key, int(value), block=True)
