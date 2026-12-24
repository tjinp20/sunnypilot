"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from opendbc.car.car_helpers import interfaces
from opendbc.car.structs import car
from opendbc.car.toyota.values import ToyotaFlags
from opendbc.sunnypilot.car.interfaces import setup_interfaces

from openpilot.cereal import custom, messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.car.helpers import convert_to_capnp
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import my_car_rules as rules
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.my_car_rules import Control, Lock

# Nothing here imports the UI, so these run without a window.

COROLLA = "TOYOTA_COROLLA_TSS2"  # sunnypilot controls steering and speed
CRV = "HONDA_CRV_6G"             # steering only, Honda's cruise keeps the speed

TOYOTA_PAGE = [rules.MADS, rules.SCC_VISION, rules.TOYOTA_STOCK_LONG, rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH, rules.TOYOTA_BSM]


def car_params(platform: str, settings: dict[str, bool] | None = None, flags: int = 0):
  """
  CarParams and CarParamsSP built the way card.py builds them, then read back the way the UI reads them.
  flags stands in for what a real car's CAN fingerprint would add.
  """
  CI = interfaces[platform]
  CP = CI.get_non_essential_params(platform)
  CP.flags |= flags
  CP_SP = CI.get_non_essential_params_sp(CP, platform)
  setup_interfaces(CI, CP, CP_SP, [{key: "1" if on else "0"} for key, on in (settings or {}).items()])
  return (messaging.log_from_bytes(CP.to_bytes(), car.CarParams),
          messaging.log_from_bytes(convert_to_capnp(CP_SP).to_bytes(), custom.CarParamsSP))


def ui_flags(CP, CP_SP, settings: dict[str, bool]) -> tuple[bool, bool]:
  """has_longitudinal_control and has_icbm, the way ui_state works them out."""
  has_long = settings.get("AlphaLongitudinalEnabled", False) if CP.alphaLongitudinalAvailable else CP.openpilotLongitudinalControl
  has_icbm = CP_SP.intelligentCruiseButtonManagementAvailable and settings.get(rules.ICBM, False) and not has_long
  return bool(has_long), bool(has_icbm)


def page(platform: str, settings: dict[str, bool] | None = None, *, engaged: bool = False, offroad: bool = True,
         flags: int = 0) -> dict[str, rules.Offer]:
  settings = settings or {}
  CP, CP_SP = car_params(platform, settings, flags)
  has_long, has_icbm = ui_flags(CP, CP_SP, settings)
  offers = rules.offered_settings(CP, CP_SP, has_long=has_long, has_icbm=has_icbm,
                                  enforce_stock=settings.get(rules.TOYOTA_STOCK_LONG, False), engaged=engaged, offroad=offroad)
  return {offer.key: offer for offer in offers}


class TestMyCarRules(OpenpilotTestCase):
  def test_corolla_gets_speed_and_toyota_settings(self):
    offers = page(COROLLA)
    assert list(offers) == TOYOTA_PAGE
    assert all(offer.enabled and not offer.shown_off for offer in offers.values())
    assert rules.ICBM not in offers  # sunnypilot already controls speed

    CP, CP_SP = car_params(COROLLA)
    assert rules.control_mode(CP, *ui_flags(CP, CP_SP, {})) == Control.STEERING_AND_SPEED

  def test_crv_gets_cruise_buttons_and_no_toyota_settings(self):
    offers = page(CRV)
    assert list(offers) == [rules.MADS, rules.ICBM]
    assert all(offer.enabled for offer in offers.values())

    CP, CP_SP = car_params(CRV)
    assert rules.control_mode(CP, *ui_flags(CP, CP_SP, {})) == Control.STEERING_ONLY

  def test_crv_with_icbm_gets_smart_cruise(self):
    settings = {rules.ICBM: True}
    assert list(page(CRV, settings)) == [rules.MADS, rules.SCC_VISION, rules.ICBM]

    CP, CP_SP = car_params(CRV, settings)
    assert rules.control_mode(CP, *ui_flags(CP, CP_SP, settings)) == Control.STEERING_AND_BUTTONS

  def test_no_car_gets_nothing(self):
    flags = {"has_long": False, "has_icbm": False, "enforce_stock": False, "engaged": False, "offroad": True}
    assert rules.offered_settings(None, None, **flags) == []
    assert rules.control_mode(None, False, False) == Control.UNKNOWN

    CP, CP_SP = car_params("MOCK")  # what a car that matches no fingerprint is given
    assert rules.offered_settings(CP, CP_SP, **flags) == []
    assert rules.control_mode(CP, False, False) == Control.UNKNOWN

  def test_factory_cruise_locks_what_needs_sunnypilot_speed_control(self):
    settings = {rules.TOYOTA_STOCK_LONG: True}
    offers = page(COROLLA, settings)
    assert list(offers) == [rules.MADS, rules.TOYOTA_STOCK_LONG, rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH, rules.TOYOTA_BSM]
    assert offers[rules.TOYOTA_STOCK_LONG].enabled  # the way back
    assert offers[rules.TOYOTA_BSM].enabled
    for key in (rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH):
      assert offers[key].lock == Lock.NO_SP_LONG
      assert offers[key].shown_off

    CP, CP_SP = car_params(COROLLA, settings)
    assert rules.control_mode(CP, *ui_flags(CP, CP_SP, settings)) == Control.STEERING_ONLY

  def test_factory_cruise_locks_before_the_car_restarts(self):
    # the param is on, but the stored CarParams are from before it was
    CP, CP_SP = car_params(COROLLA)
    offers = {o.key: o for o in rules.offered_settings(CP, CP_SP, has_long=True, has_icbm=False, enforce_stock=True, engaged=False, offroad=True)}
    assert offers[rules.TOYOTA_SNG].lock == Lock.NO_SP_LONG
    assert offers[rules.TOYOTA_TSS2_SMOOTH].lock == Lock.NO_SP_LONG

  def test_car_on_and_engaged_lock_settings(self):
    parked = page(COROLLA, offroad=False)
    assert parked[rules.MADS].lock == Lock.CAR_ON
    assert all(parked[key].enabled for key in rules.TOYOTA_KEYS)

    driving = page(COROLLA, engaged=True, offroad=False)
    assert driving[rules.MADS].lock == Lock.CAR_ON
    assert driving[rules.SCC_VISION].enabled
    assert all(driving[key].lock == Lock.ENGAGED for key in rules.TOYOTA_KEYS)

    assert page(CRV, engaged=True, offroad=False)[rules.ICBM].lock == Lock.CAR_ON

  def test_other_toyotas_only_get_what_their_platform_supports(self):
    # SecOC car: no enhanced blind spot
    assert list(page("TOYOTA_RAV4_PRIME")) == [rules.MADS, rules.SCC_VISION, rules.TOYOTA_STOCK_LONG, rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH]

    # older car without TSS2 or sunnypilot speed control: no smart cruise, no TSS2 smooth, stop and go locked
    old = page("TOYOTA_COROLLA")
    assert list(old) == [rules.MADS, rules.TOYOTA_STOCK_LONG, rules.TOYOTA_SNG, rules.TOYOTA_BSM]
    assert old[rules.TOYOTA_SNG].lock == Lock.NO_SP_LONG
    assert old[rules.TOYOTA_SNG].shown_off

  def test_blind_spot_is_marked_when_the_car_reports_it_already(self):
    assert not page(COROLLA)[rules.TOYOTA_BSM].redundant
    reports_it = page(COROLLA, flags=ToyotaFlags.HAS_BSM.value)[rules.TOYOTA_BSM]
    assert reports_it.redundant
    assert reports_it.enabled  # still a choice, as in the big screen menu

  def test_apply_setting_side_effects(self):
    params = Params()
    for key in ("AlphaLongitudinalEnabled", rules.TOYOTA_SNG, rules.TOYOTA_TSS2_SMOOTH):
      params.put_bool(key, True, block=True)

    rules.apply_setting(params, rules.TOYOTA_STOCK_LONG, True)
    assert params.get_bool(rules.TOYOTA_STOCK_LONG)
    assert not params.get_bool("AlphaLongitudinalEnabled")
    assert not params.get_bool(rules.TOYOTA_SNG)
    assert not params.get_bool(rules.TOYOTA_TSS2_SMOOTH)
    assert params.get_bool("OnroadCycleRequested")

    for key in (rules.TOYOTA_STOCK_LONG, rules.TOYOTA_SNG, rules.TOYOTA_BSM, rules.TOYOTA_TSS2_SMOOTH):
      for state in (True, False):
        params.remove("OnroadCycleRequested")
        rules.apply_setting(params, key, state)
        assert params.get_bool(key) == state
        assert params.get_bool("OnroadCycleRequested")

    # the rest are plain toggles
    params.remove("OnroadCycleRequested")
    for key in (rules.MADS, rules.ICBM, rules.SCC_VISION):
      for state in (True, False):
        rules.apply_setting(params, key, state)
        assert params.get_bool(key) == state
    assert not params.get_bool("OnroadCycleRequested")

  def test_car_name(self):
    platforms = rules.load_platforms()
    assert platforms
    assert rules.car_name(COROLLA, "toyota", platforms) == "Toyota Corolla"
    assert rules.car_name(CRV, "honda", platforms) == "Honda CR-V"
    assert rules.car_name("SOME_NEW_CAR", "acme", platforms) == "Some New Car"
    picked = {"platform": CRV, "make": "Honda", "model": "CR-V Hybrid"}
    assert rules.car_name(CRV, "honda", platforms, picked) == "Honda CR-V Hybrid"
    assert rules.car_name(COROLLA, "toyota", platforms, picked) == "Toyota Corolla"  # picked for another car
