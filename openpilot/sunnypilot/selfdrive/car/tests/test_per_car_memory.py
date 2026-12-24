"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import base64
import inspect
import json
from unittest import mock

import numpy as np

import openpilot.cereal.messaging as messaging
from opendbc.car.car_helpers import interfaces
from opendbc.car.structs import car
from openpilot.common.params import ParamKeyFlag, Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.car.card import Car
from openpilot.selfdrive.locationd import lagd, paramsd, torqued
from openpilot.selfdrive.locationd.calibrationd import Calibrator
from openpilot.sunnypilot.selfdrive.car import per_car_memory
from openpilot.sunnypilot.selfdrive.car.per_car_memory import LEARNED_PARAMS, MAX_CARS, MEMORY_PARAM, swap_per_car_memory

COROLLA = "TOYOTA_COROLLA_TSS2"
CRV = "HONDA_CRV_6G"
DONT_LOG = 0x20  # ParamKeyFlag in openpilot/common/params.h, the python enum does not carry it


class Vehicle:
  """CarParams the way card holds them: a builder that is serialized exactly once."""
  def __init__(self, platform: str, fingerprint: str | None = None, dashcam_only: bool = False):
    self.CP = interfaces[platform].get_non_essential_params(platform)
    if fingerprint is not None:
      self.CP.carFingerprint = fingerprint
    if dashcam_only:
      self.CP.dashcamOnly = True
    self.cp_bytes = self.CP.to_bytes()


def learned(tag: str, without: tuple[str, ...] = ()) -> dict[str, bytes]:
  """Stand-ins for the learned values. The swap must move them as opaque bytes, so they are not valid text."""
  return {key: f"{tag}:{key}".encode() + b"\x00\xff\xfe" for key in LEARNED_PARAMS if key not in without}


def set_live(params: Params, values: dict[str, bytes]) -> None:
  for key in LEARNED_PARAMS:
    if key in values:
      params.put(key, values[key], block=True)
    else:
      params.remove(key)


def get_live(params: Params) -> dict[str, bytes]:
  return {key: val for key in LEARNED_PARAMS if (val := params.get(key)) is not None}


def start_car(params: Params, vehicle: Vehicle) -> None:
  """What card.py does around the hook, in the same order."""
  prev_cp = params.get("CarParamsPersistent")
  if prev_cp is not None:
    params.put("CarParamsPrevRoute", prev_cp, block=True)

  swap_per_car_memory(params, vehicle.CP)

  params.put("CarParams", vehicle.cp_bytes, block=True)
  params.put("CarParamsPersistent", vehicle.cp_bytes, block=True)


def drive(params: Params, vehicle: Vehicle, values: dict[str, bytes]) -> None:
  """One route: card starts, then the daemons leave these learned values behind."""
  start_car(params, vehicle)
  set_live(params, values)


def prev_route(params: Params) -> str | None:
  cp_bytes = params.get("CarParamsPrevRoute")
  if cp_bytes is None:
    return None
  with car.CarParams.from_bytes(cp_bytes) as CP:
    return str(CP.carFingerprint)


def stashes(params: Params) -> dict[str, dict[str, bytes]]:
  """The stored learned values per car, in stored order."""
  memory = params.get(MEMORY_PARAM)
  return {fingerprint: {key: base64.b64decode(val) for key, val in entry["values"].items()} for fingerprint, entry in memory["cars"].items()}


def write_raw_memory(params: Params, raw: bytes) -> None:
  with open(params.get_param_path(MEMORY_PARAM), "wb") as f:
    f.write(raw)


class PowerLoss(BaseException):
  pass


class DyingParams:
  """Real params that lose power right after the first learned value is written back."""
  def __init__(self, params: Params):
    self._params = params

  def __getattr__(self, name):
    return getattr(self._params, name)

  def put(self, key, dat, block=False):
    self._params.put(key, dat, block=block)
    if key in LEARNED_PARAMS:
      raise PowerLoss


class TestPerCarMemory(OpenpilotTestCase):
  def setup_method(self):
    self.params = Params()
    self.corolla = Vehicle(COROLLA)
    self.crv = Vehicle(CRV)

  def test_first_run_is_a_noop(self):
    set_live(self.params, learned("unknown"))
    start_car(self.params, self.corolla)

    assert get_live(self.params) == learned("unknown")
    assert self.params.get(MEMORY_PARAM) is None
    assert self.params.get("CarParamsPrevRoute") is None

  def test_same_car_is_a_noop(self):
    drive(self.params, self.corolla, learned("corolla"))
    start_car(self.params, self.corolla)

    assert get_live(self.params) == learned("corolla")
    assert self.params.get(MEMORY_PARAM) is None
    assert prev_route(self.params) == COROLLA

  def test_new_car_without_a_stash_is_left_to_the_stock_reset(self):
    drive(self.params, self.corolla, learned("corolla"))
    start_car(self.params, self.crv)

    # nothing live is touched and the previous route still names the other car, so the daemons reset as stock
    assert get_live(self.params) == learned("corolla")
    assert prev_route(self.params) == COROLLA
    # and the corolla is kept for later
    assert stashes(self.params) == {COROLLA: learned("corolla")}
    assert base64.b64decode(self.params.get(MEMORY_PARAM)["cars"][COROLLA]["carParams"]) == self.corolla.cp_bytes

  def test_swapping_back_restores_the_car(self):
    drive(self.params, self.corolla, learned("corolla"))
    drive(self.params, self.crv, learned("crv"))
    start_car(self.params, self.corolla)

    assert get_live(self.params) == learned("corolla")
    assert self.params.get("CarParamsPrevRoute") == self.corolla.cp_bytes
    assert stashes(self.params)[CRV] == learned("crv")
    assert "pending" not in self.params.get(MEMORY_PARAM)

    # the corolla keeps learning, then the device goes back to the cr-v
    set_live(self.params, learned("corolla, later"))
    start_car(self.params, self.crv)

    assert get_live(self.params) == learned("crv")
    assert self.params.get("CarParamsPrevRoute") == self.crv.cp_bytes
    assert stashes(self.params)[COROLLA] == learned("corolla, later")

  def test_key_missing_from_the_stash_is_removed(self):
    corolla_values = learned("corolla", without=("LiveDelay", "LiveTorqueParameters"))
    drive(self.params, self.corolla, corolla_values)
    drive(self.params, self.crv, learned("crv"))
    start_car(self.params, self.corolla)

    # the cr-v's delay and torque values must not stay behind for the corolla
    assert get_live(self.params) == corolla_values
    assert stashes(self.params)[CRV] == learned("crv")

  def test_car_with_nothing_learned_is_restored_to_nothing(self):
    drive(self.params, self.corolla, {})
    drive(self.params, self.crv, learned("crv"))
    start_car(self.params, self.corolla)

    assert get_live(self.params) == {}
    assert prev_route(self.params) == COROLLA

  def test_mock_and_dashcam_cars_are_a_noop(self):
    for name, other in (("mock", Vehicle("MOCK")), ("dashcam", Vehicle(CRV, dashcam_only=True))):
      with self.subTest(name), mock.patch.object(per_car_memory, "_load", side_effect=AssertionError("must not get this far")):
        self.params.clear_all()
        drive(self.params, self.corolla, learned("corolla"))

        start_car(self.params, other)
        assert get_live(self.params) == learned("corolla")
        assert self.params.get(MEMORY_PARAM) is None

        start_car(self.params, self.corolla)
        assert get_live(self.params) == learned("corolla")
        assert self.params.get(MEMORY_PARAM) is None

  def test_mock_car_leaves_existing_stashes_alone(self):
    drive(self.params, self.corolla, learned("corolla"))
    drive(self.params, self.crv, learned("crv"))
    before = self.params.get(MEMORY_PARAM)

    start_car(self.params, Vehicle("MOCK"))
    start_car(self.params, self.corolla)

    assert get_live(self.params) == learned("crv")
    assert self.params.get(MEMORY_PARAM) == before

  def test_corrupt_memory_is_ignored_and_replaced(self):
    good_values = {key: base64.b64encode(val).decode() for key, val in learned("crv").items()}
    cases = {
      "not json": b"\xff\xfe{ definitely not json",
      "wrong type": b"[1, 2, 3]",
      "wrong version": json.dumps({"version": 99, "cars": {CRV: {"carParams": "", "values": {}}}}).encode(),
      "cars is a list": json.dumps({"version": 1, "cars": [CRV]}).encode(),
      "stash is text": json.dumps({"version": 1, "cars": {CRV: "junk"}}).encode(),
      "values is a list": json.dumps({"version": 1, "cars": {CRV: {"carParams": "", "values": [1]}}}).encode(),
      "bad base64": json.dumps({"version": 1, "cars": {CRV: {"carParams": "!!!", "values": good_values}}}).encode(),
      "bad base64 value": json.dumps({"version": 1, "cars": {CRV: {"carParams": "", "values": {"LiveDelay": 5}}}}).encode(),
      "no car params": json.dumps({"version": 1, "cars": {CRV: {"values": good_values}}}).encode(),
      "garbage car params": json.dumps({"version": 1, "cars": {CRV: {"carParams": base64.b64encode(b"garbage" * 9).decode(),
                                                                       "values": good_values}}}).encode(),
      "car params of another car": json.dumps({"version": 1, "cars": {CRV: {"carParams": base64.b64encode(self.corolla.cp_bytes).decode(),
                                                                              "values": good_values}}}).encode(),
    }
    for name, raw in cases.items():
      with self.subTest(name):
        self.params.clear_all()
        drive(self.params, self.corolla, learned("corolla"))
        write_raw_memory(self.params, raw)

        with mock.patch.object(per_car_memory.cloudlog, "exception") as log_exception:
          start_car(self.params, self.crv)

        # no stash that can be trusted for the cr-v: same as a first visit
        assert get_live(self.params) == learned("corolla")
        assert prev_route(self.params) == COROLLA
        assert stashes(self.params) == {COROLLA: learned("corolla")}
        # only the unparseable CarParams case is allowed to log a traceback, none may fail the swap itself
        assert all("swap failed" not in call.args[0] for call in log_exception.call_args_list)

  def test_at_most_max_cars_are_kept(self):
    cars = [Vehicle(COROLLA, f"CAR_{i}") for i in range(MAX_CARS + 2)]
    for i, vehicle in enumerate(cars):
      drive(self.params, vehicle, learned(f"car {i}"))

    # the car in use is not stashed, of the others the oldest was dropped
    assert list(stashes(self.params)) == [f"CAR_{i}" for i in range(1, MAX_CARS + 1)]

    # going to the oldest one that is left must not push it out before it is restored
    start_car(self.params, cars[1])
    assert get_live(self.params) == learned("car 1")
    assert list(stashes(self.params)) == [f"CAR_{i}" for i in (3, 4, MAX_CARS + 1, 1)]

    # a dropped car starts over like a new one
    set_live(self.params, learned("car 1"))
    start_car(self.params, cars[0])
    assert get_live(self.params) == learned("car 1")
    assert prev_route(self.params) == "CAR_1"
    assert len(stashes(self.params)) == MAX_CARS

  def test_interrupted_restore_does_not_pollute_the_stash(self):
    drive(self.params, self.corolla, learned("corolla"))
    drive(self.params, self.crv, learned("crv"))

    # power is lost in the middle of bringing the corolla back, before card stores the new car
    self.params.put("CarParamsPrevRoute", self.params.get("CarParamsPersistent"), block=True)
    with self.assertRaises(PowerLoss):
      swap_per_car_memory(DyingParams(self.params), self.corolla.CP)

    mixed = get_live(self.params)
    assert mixed["CalibrationParams"] == learned("corolla")["CalibrationParams"]
    assert mixed["LiveDelay"] == learned("crv")["LiveDelay"]

    # next start: the mixed values must not be stashed as the cr-v's
    start_car(self.params, self.corolla)

    assert get_live(self.params) == learned("corolla")
    assert prev_route(self.params) == COROLLA
    assert stashes(self.params) == {CRV: learned("crv"), COROLLA: learned("corolla")}
    assert "pending" not in self.params.get(MEMORY_PARAM)

  def test_never_raises(self):
    drive(self.params, self.corolla, learned("corolla"))

    with mock.patch.object(per_car_memory, "_swap", side_effect=RuntimeError("boom")) as swap, \
         mock.patch.object(per_car_memory.cloudlog, "exception") as log_exception:
      start_car(self.params, self.crv)

    swap.assert_called_once()
    log_exception.assert_called_once()
    assert get_live(self.params) == learned("corolla")
    assert prev_route(self.params) == COROLLA

  def test_unreadable_previous_car_is_a_noop(self):
    set_live(self.params, learned("unknown"))
    self.params.put("CarParamsPersistent", b"\x00\x01 not a capnp message", block=True)

    with mock.patch.object(per_car_memory.cloudlog, "exception"):
      swap_per_car_memory(self.params, self.crv.CP)

    assert get_live(self.params) == learned("unknown")
    assert self.params.get(MEMORY_PARAM) is None

  def test_memory_param_is_kept_but_not_logged_or_backed_up(self):
    # it can hold a few hundred kB, loggerd must not copy it into every route (logger.cc skips DONT_LOG values)
    key = MEMORY_PARAM.encode()
    assert key in self.params.all_keys(ParamKeyFlag.PERSISTENT)
    assert key in self.params.all_keys(DONT_LOG)
    assert key not in self.params.all_keys(ParamKeyFlag.BACKUP)

  def test_card_calls_the_hook_between_prev_route_and_car_params(self):
    source = inspect.getsource(Car.__init__)
    prev_route_write = source.index('self.params.put("CarParamsPrevRoute"')
    hook = source.index("swap_per_car_memory(self.params, self.CP)")
    car_params_write = source.index('self.params.put("CarParams"')
    assert prev_route_write < hook < car_params_write


def new_car(platform: str) -> Car:
  """A real card instance, the way card builds it once the car is identified."""
  CarInterface = interfaces[platform]
  CP = CarInterface.get_non_essential_params(platform)
  CP_SP = CarInterface.get_non_essential_params_sp(CP, platform)
  CI = CarInterface(CP, CP_SP)
  return Car(CI=CI, RI=CarInterface.RadarInterface(CI.CP, CI.CP_SP))


def calibration_bytes(rpy: list[float], valid_blocks: int) -> bytes:
  calibrator = Calibrator(param_put=False)
  calibrator.reset(np.array(rpy), valid_blocks)
  calibrator.update_status()
  return calibrator.get_msg(True).to_bytes()


def vehicle_parameters_bytes(steer_ratio: float, angle_offset_deg: float) -> bytes:
  msg = messaging.new_message('vehicleParameters')
  msg.vehicleParameters.steerRatio = steer_ratio
  msg.vehicleParameters.stiffnessFactor = 1.0
  msg.vehicleParameters.angleOffsetAverageDeg = angle_offset_deg
  return msg.to_bytes()


def lateral_delay_bytes(lag: float, valid_blocks: int) -> bytes:
  msg = messaging.new_message('lateralDelay')
  msg.lateralDelay.lateralDelayEstimate = lag
  msg.lateralDelay.validBlocks = valid_blocks
  msg.lateralDelay.status = 'estimated'
  msg.lateralDelay.version = lagd.VERSION
  return msg.to_bytes()


def torque_bytes(lat_accel_factor: float, friction: float) -> bytes:
  msg = messaging.new_message('lateralTorqueParameters')
  ltp = msg.lateralTorqueParameters
  ltp.valid = True
  ltp.version = torqued.VERSION
  ltp.latAccelFactorFiltered = lat_accel_factor
  ltp.latAccelOffsetFiltered = 0.0
  ltp.frictionCoefficientFiltered = friction
  ltp.decay = 123.0
  ltp.points = [[0.2, 0.5], [-0.2, -0.5]]
  return msg.to_bytes()


class TestPerCarMemoryWithDaemons(OpenpilotTestCase):
  """
  The real card startup followed by the real code the daemons run when they come up.
  paramsd, lagd and torqued go through their own loaders. calibrationd decides inside main(),
  which never returns, so those few lines are repeated in calibrationd_startup below.
  """

  def setup_method(self):
    self.params = Params()

  def daemon_cp(self) -> car.CarParams:
    return messaging.log_from_bytes(self.params.get("CarParams", block=True), car.CarParams)

  def calibrationd_startup(self, CP: car.CarParams) -> Calibrator:
    last_carparams_data = self.params.get("CarParamsPrevRoute")
    if last_carparams_data is not None:
      with car.CarParams.from_bytes(last_carparams_data) as last_CP:
        if last_CP.carFingerprint != CP.carFingerprint and "mock" not in (last_CP.brand, CP.brand):
          self.params.remove("CalibrationParams")
    return Calibrator(param_put=True)

  def daemons_come_up(self) -> dict:
    """Returns what each daemon starts from. Like the daemons, this removes whatever they refuse."""
    CP = self.daemon_cp()
    calibrator = self.calibrationd_startup(CP)
    steer_ratio, _, angle_offset_deg, _ = paramsd.retrieve_initial_vehicle_params(self.params, CP, False, False)
    initial_lag = lagd.retrieve_initial_lag(self.params, CP)
    estimator = torqued.TorqueEstimator(CP)
    return {
      "fingerprint": CP.carFingerprint,
      "rpy": [round(float(x), 4) for x in calibrator.rpy],
      "calibration_blocks": calibrator.valid_blocks,
      "steer_ratio": round(float(steer_ratio), 3),
      "angle_offset_deg": round(float(angle_offset_deg), 3),
      "lag": None if initial_lag is None else (round(float(initial_lag[0]), 3), initial_lag[1]),
      "lat_accel_factor": round(float(estimator.filtered_params['latAccelFactor'].x), 3),
      "friction": round(float(estimator.filtered_params['frictionCoefficient'].x), 3),
      "torque_decay": estimator.decay,
    }

  def learn(self, rpy, steer_ratio, angle_offset_deg, lag, lat_accel_factor, friction) -> dict:
    """Leaves values on disk the way a long drive would, and returns what a daemon must load from them."""
    self.params.put("CalibrationParams", calibration_bytes(rpy, 20), block=True)
    self.params.put("LiveParametersV2", vehicle_parameters_bytes(steer_ratio, angle_offset_deg), block=True)
    self.params.put("LiveDelay", lateral_delay_bytes(lag, 30), block=True)
    self.params.put("LiveTorqueParameters", torque_bytes(lat_accel_factor, friction), block=True)
    return {
      "rpy": rpy, "calibration_blocks": 20, "steer_ratio": steer_ratio, "angle_offset_deg": angle_offset_deg,
      "lag": (lag, 30), "lat_accel_factor": lat_accel_factor, "friction": friction, "torque_decay": 123.0,
    }

  def test_daemons_keep_restored_values_and_still_reset_for_a_new_car(self):
    corolla_cp, crv_cp = Vehicle(COROLLA).CP, Vehicle(CRV).CP
    fresh_corolla = {
      "rpy": [0.0, 0.0, 0.0], "calibration_blocks": 0, "steer_ratio": round(corolla_cp.steerRatio, 3), "angle_offset_deg": 0.0, "lag": None,
      "lat_accel_factor": round(corolla_cp.lateralTuning.torque.latAccelFactor, 3), "friction": round(corolla_cp.lateralTuning.torque.friction, 3),
      "torque_decay": torqued.MIN_FILTER_DECAY,
    }
    fresh_crv = {
      "rpy": [0.0, 0.0, 0.0], "calibration_blocks": 0, "steer_ratio": round(crv_cp.steerRatio, 3), "angle_offset_deg": 0.0, "lag": None,
      "lat_accel_factor": round(crv_cp.lateralTuning.torque.latAccelFactor, 3), "friction": round(crv_cp.lateralTuning.torque.friction, 3),
      "torque_decay": torqued.MIN_FILTER_DECAY,
    }

    # first ever drive, in the corolla
    new_car(COROLLA)
    assert self.daemons_come_up() == {"fingerprint": COROLLA, **fresh_corolla}
    corolla = self.learn([0.0, 0.021, -0.012], 14.6, 0.7, 0.31, round(corolla_cp.lateralTuning.torque.latAccelFactor * 1.08, 3), 0.111)

    # first drive in the cr-v: nothing stored for it, so the daemons must throw the corolla's values away as stock
    new_car(CRV)
    assert self.daemons_come_up() == {"fingerprint": CRV, **fresh_crv}
    assert self.params.get("CalibrationParams") is None
    assert self.params.get("LiveParametersV2") is None
    assert self.params.get("LiveDelay") is None
    crv = self.learn([0.0, -0.033, 0.018], 15.4, -0.4, 0.22, round(crv_cp.lateralTuning.torque.latAccelFactor * 0.93, 3), 0.142)

    # back to the corolla: every daemon starts from what the corolla learned
    new_car(COROLLA)
    assert self.daemons_come_up() == {"fingerprint": COROLLA, **corolla}

    # and back to the cr-v
    new_car(CRV)
    assert self.daemons_come_up() == {"fingerprint": CRV, **crv}

    # same car again: untouched
    new_car(CRV)
    assert self.daemons_come_up() == {"fingerprint": CRV, **crv}

  def test_without_the_hook_the_daemons_start_over(self):
    """The stock behavior this feature exists for, as a control for the test above."""
    new_car(COROLLA)
    self.learn([0.0, 0.021, -0.012], 14.6, 0.7, 0.31, 2.0, 0.111)

    with mock.patch("openpilot.selfdrive.car.card.swap_per_car_memory") as hook:
      new_car(CRV)
      self.daemons_come_up()
      self.learn([0.0, -0.033, 0.018], 15.4, -0.4, 0.22, 1.5, 0.142)
      new_car(COROLLA)
      came_up = self.daemons_come_up()
    assert hook.call_count == 2

    assert came_up["fingerprint"] == COROLLA
    assert came_up["calibration_blocks"] == 0
    assert came_up["lag"] is None
    assert came_up["steer_ratio"] == round(Vehicle(COROLLA).CP.steerRatio, 3)
