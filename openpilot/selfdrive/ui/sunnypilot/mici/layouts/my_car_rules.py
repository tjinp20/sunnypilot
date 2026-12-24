"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import json
import os
from dataclasses import dataclass
from enum import Enum

from opendbc.car.toyota.values import ToyotaFlags
from openpilot.common.basedir import BASEDIR

# Rules for the comma four "my car" page: which driving settings a car gets, when each one may be
# changed, and what changing it writes. No UI in here, so it can be tested without a window.
#
# Every rule mirrors the big screen menu, so both menus always agree:
#   Mads                               layouts/settings/steering.py
#   IntelligentCruiseButtonManagement  layouts/settings/cruise.py
#   SmartCruiseControlVision           layouts/settings/cruise.py
#   Toyota*                            layouts/settings/vehicle/brands/toyota.py

MADS = "Mads"
ICBM = "IntelligentCruiseButtonManagement"
SCC_VISION = "SmartCruiseControlVision"
TOYOTA_STOCK_LONG = "ToyotaEnforceStockLongitudinal"
TOYOTA_SNG = "ToyotaStopAndGoHack"
TOYOTA_BSM = "ToyotaEnhancedBsm"
TOYOTA_TSS2_SMOOTH = "ToyotaTSS2Smooth"

# the order of the toggles on the page
SETTING_KEYS = (MADS, SCC_VISION, ICBM, TOYOTA_STOCK_LONG, TOYOTA_SNG, TOYOTA_TSS2_SMOOTH, TOYOTA_BSM)
TOYOTA_KEYS = (TOYOTA_STOCK_LONG, TOYOTA_SNG, TOYOTA_BSM, TOYOTA_TSS2_SMOOTH)

# sunnypilot's list of supported cars, the same file the big screen vehicle menu reads
CAR_LIST_JSON = os.path.join(BASEDIR, "openpilot", "sunnypilot", "selfdrive", "car", "car_list.json")

# turning these on asks for a slide to confirm first: the alpha features, and the Toyota toggles,
# which all ask for a confirmation in the big screen menu too
CONFIRM_KEYS = (ICBM, *TOYOTA_KEYS)


class Control(Enum):
  """What sunnypilot controls in the detected car."""
  UNKNOWN = "unknown"                # no car detected yet
  STEERING_AND_SPEED = "steering_and_speed"
  STEERING_AND_BUTTONS = "steering_and_buttons"  # steers, and presses the car's own cruise buttons (ICBM)
  STEERING_ONLY = "steering_only"    # the car's own cruise keeps the speed


class Lock(Enum):
  """Why a setting that is on the page cannot be changed right now."""
  NONE = "none"
  CAR_ON = "car_on"                  # only while the car is off
  ENGAGED = "engaged"                # only while sunnypilot is not engaged
  NO_SP_LONG = "no_sp_long"          # needs sunnypilot to control speed, and the car's own cruise is in charge


@dataclass(frozen=True)
class Offer:
  key: str                           # the param this toggle is bound to
  lock: Lock = Lock.NONE
  shown_off: bool = False            # draw the toggle as off whatever the param says, like the big screen does
  redundant: bool = False            # works, but this car does not need it

  @property
  def enabled(self) -> bool:
    return self.lock == Lock.NONE


def car_known(CP) -> bool:
  return CP is not None and CP.carFingerprint not in ("", "MOCK") and not CP.notCar


def control_mode(CP, has_long: bool, has_icbm: bool) -> Control:
  if not car_known(CP):
    return Control.UNKNOWN
  if has_long:
    return Control.STEERING_AND_SPEED
  if has_icbm:
    return Control.STEERING_AND_BUTTONS
  return Control.STEERING_ONLY


def offered_settings(CP, CP_SP, *, has_long: bool, has_icbm: bool, enforce_stock: bool, engaged: bool, offroad: bool) -> list[Offer]:
  """
  The toggles for this car, in page order.

  has_long and has_icbm are ui_state.has_longitudinal_control and ui_state.has_icbm.
  enforce_stock is the ToyotaEnforceStockLongitudinal param.
  """
  if not car_known(CP):
    return []

  offers: dict[str, Offer] = {}
  car_off = Lock.NONE if offroad else Lock.CAR_ON
  not_engaged = Lock.ENGAGED if engaged else Lock.NONE

  # steering.py: every car, only while the car is off
  offers[MADS] = Offer(MADS, car_off)

  # cruise.py: the car supports it and sunnypilot is not already controlling speed, only while the car is off
  if CP_SP is not None and CP_SP.intelligentCruiseButtonManagementAvailable and not has_long:
    offers[ICBM] = Offer(ICBM, car_off)

  # cruise.py: needs a way to set the speed, either sunnypilot longitudinal or ICBM
  if has_long or has_icbm:
    offers[SCC_VISION] = Offer(SCC_VISION)

  if CP.brand == "toyota":
    longitudinal = bool(CP.openpilotLongitudinalControl)
    tss2 = bool(CP.flags & ToyotaFlags.TSS2)
    secoc = bool(CP.flags & ToyotaFlags.SECOC)

    # toyota.py: every Toyota, only while not engaged
    offers[TOYOTA_STOCK_LONG] = Offer(TOYOTA_STOCK_LONG, not_engaged)

    # toyota.py: these two need sunnypilot longitudinal, and factory longitudinal not enforced. They stay
    # on the page while locked, because the toggle above is what locks and unlocks them.
    long_lock = not_engaged if (longitudinal and not enforce_stock) else Lock.NO_SP_LONG
    no_long = long_lock == Lock.NO_SP_LONG
    offers[TOYOTA_SNG] = Offer(TOYOTA_SNG, long_lock, shown_off=no_long)
    if tss2:  # never on a car without TSS2, so it is left off the page there
      offers[TOYOTA_TSS2_SMOOTH] = Offer(TOYOTA_TSS2_SMOOTH, long_lock, shown_off=no_long)

    # toyota.py: not on SecOC cars. Cars that already report blind spots can turn it on, but do not need it.
    if not secoc:
      offers[TOYOTA_BSM] = Offer(TOYOTA_BSM, not_engaged, redundant=bool(CP.flags & ToyotaFlags.HAS_BSM))

  return [offers[key] for key in SETTING_KEYS if key in offers]


def apply_setting(params, key: str, state: bool) -> None:
  """Write a setting the same way the big screen menu does, side effects included."""
  assert key in SETTING_KEYS, key
  params.put_bool(key, state, block=True)

  if key == TOYOTA_STOCK_LONG and state:
    # factory longitudinal rules out everything that needs sunnypilot longitudinal
    if params.get_bool("AlphaLongitudinalEnabled"):
      params.put_bool("AlphaLongitudinalEnabled", False, block=True)
    params.put_bool(TOYOTA_SNG, False, block=True)
    params.put_bool(TOYOTA_TSS2_SMOOTH, False, block=True)

  # the Toyota settings are read when the car starts, so ask for a restart of the driving processes
  if key in TOYOTA_KEYS:
    params.put_bool("OnroadCycleRequested", True, block=True)


def load_platforms() -> dict[str, dict]:
  try:
    with open(CAR_LIST_JSON) as f:
      return json.load(f)
  except (OSError, ValueError):
    return {}


def car_name(fingerprint: str, brand: str, platforms: dict[str, dict], bundle: dict | None = None) -> str:
  """
  A readable name for a detected platform, such as "Toyota Corolla" for TOYOTA_COROLLA_TSS2.

  platforms is sunnypilot's car_list.json. One platform covers several models, so this picks the
  plainest one of the car's own make. bundle is the CarPlatformBundle param: a car picked by hand
  names itself.
  """
  if bundle and bundle.get("platform") == fingerprint and bundle.get("make") and bundle.get("model"):
    return f"{bundle['make']} {bundle['model']}"

  models = [car for car in platforms.values() if car.get("platform") == fingerprint and car.get("make") and car.get("model")]
  own_make = [car for car in models if car["make"].lower() == brand.lower()]
  models = own_make or models
  if not models:
    return fingerprint.replace("_", " ").title()

  best = min(models, key=lambda car: (len(car["model"]), car["model"]))
  return f"{best['make']} {best['model']}"
