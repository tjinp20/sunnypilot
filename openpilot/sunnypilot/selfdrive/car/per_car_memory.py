"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import base64
from dataclasses import dataclass

from opendbc.car.structs import car
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

# What the locationd daemons learn while driving. calibrationd, paramsd, lagd and torqued each
# throw their value away when the car in CarParamsPrevRoute is not the car in CarParams.
LEARNED_PARAMS = ("CalibrationParams", "LiveParametersV2", "LiveDelay", "LiveTorqueParameters")

MEMORY_PARAM = "PerCarMemory"
MEMORY_VERSION = 1
MAX_CARS = 4  # past this the car that was used longest ago is dropped


@dataclass
class Stash:
  car_params: bytes  # CarParams of the car when it was last driven, what CarParamsPrevRoute would hold
  values: dict[str, bytes]  # the LEARNED_PARAMS that existed at that time


def _real_fingerprint(CP: car.CarParams) -> str | None:
  """The fingerprint of a car worth remembering, or None for a mock, unrecognized, dashcam only or non-car platform."""
  if CP.brand == "mock" or CP.notCar or CP.dashcamOnly or not CP.carFingerprint:
    return None
  return str(CP.carFingerprint)


def _fingerprint_from_bytes(cp_bytes: bytes | None) -> str | None:
  if not cp_bytes:
    return None
  try:
    with car.CarParams.from_bytes(cp_bytes) as CP:
      return _real_fingerprint(CP)
  except Exception:
    cloudlog.exception("per-car memory: unreadable CarParams")
    return None


def _encode(data: bytes) -> str:
  return base64.b64encode(data).decode("ascii")


def _decode(text: str) -> bytes:
  if not isinstance(text, str):
    raise ValueError("expected base64 text")
  return base64.b64decode(text, validate=True)


def _parse_stash(entry: dict) -> Stash:
  if not isinstance(entry, dict) or not isinstance(entry.get("values"), dict):
    raise ValueError("unexpected stash shape")
  values = {key: _decode(text) for key, text in entry["values"].items() if key in LEARNED_PARAMS}
  return Stash(_decode(entry.get("carParams")), values)


def _load(params: Params) -> tuple[dict[str, Stash], list | None]:
  """
  Returns the stashes, least recently used first, and the swap that was in flight if the last one never finished.
  Anything unreadable is dropped: a bad stash may only ever cost a relearn.
  """
  raw = params.get(MEMORY_PARAM)
  if not isinstance(raw, dict) or raw.get("version") != MEMORY_VERSION or not isinstance(raw.get("cars"), dict):
    return {}, None

  cars: dict[str, Stash] = {}
  for fingerprint, entry in raw["cars"].items():
    try:
      cars[fingerprint] = _parse_stash(entry)
    except ValueError:
      cloudlog.warning(f"per-car memory: dropping unreadable stash for {fingerprint}")
  return cars, raw.get("pending")


def _save(params: Params, cars: dict[str, Stash], pending: list[str] | None = None) -> None:
  data: dict = {
    "version": MEMORY_VERSION,
    "cars": {
      fingerprint: {"carParams": _encode(stash.car_params), "values": {key: _encode(val) for key, val in stash.values.items()}}
      for fingerprint, stash in cars.items()
    },
  }
  if pending is not None:
    data["pending"] = pending
  params.put(MEMORY_PARAM, data, block=True)


def _swap(params: Params, CP: car.CarParams) -> None:
  prev_cp_bytes = params.get("CarParamsPersistent")
  prev_fingerprint = _fingerprint_from_bytes(prev_cp_bytes)
  fingerprint = _real_fingerprint(CP)
  if prev_fingerprint is None or fingerprint is None or prev_fingerprint == fingerprint:
    return

  cars, pending = _load(params)

  # A swap that lost power halfway already stashed the previous car and left the live values mixed.
  # Do not stash them again in that case, only finish the restore.
  resuming = pending == [prev_fingerprint, fingerprint] and prev_fingerprint in cars and fingerprint in cars
  if not resuming:
    values = {key: val for key in LEARNED_PARAMS if (val := params.get(key)) is not None}
    cars.pop(prev_fingerprint, None)
    cars[prev_fingerprint] = Stash(prev_cp_bytes, values)

  stash = cars.pop(fingerprint, None)
  if stash is not None and _fingerprint_from_bytes(stash.car_params) != fingerprint:
    # calibrationd parses CarParamsPrevRoute without a guard, never hand it bytes that do not parse
    cloudlog.warning(f"per-car memory: stash for {fingerprint} does not hold its CarParams, ignoring it")
    stash = None
  if stash is not None:
    cars[fingerprint] = stash  # most recently used goes last

  while len(cars) > MAX_CARS:
    del cars[next(iter(cars))]

  if stash is None:
    # First time in this car: touch nothing, the daemons reset the learned values as stock.
    _save(params, cars)
    cloudlog.warning(f"per-car memory: stashed {prev_fingerprint}, nothing stored for {fingerprint} yet")
    return

  _save(params, cars, pending=[prev_fingerprint, fingerprint])
  for key in LEARNED_PARAMS:
    if key in stash.values:
      params.put(key, stash.values[key], block=True)
    else:
      # never leave the previous car's value in place for this car
      params.remove(key)
  # Last: with this the daemons see that the previous route was this same car and keep the values.
  # It is the CarParams from that route, so every check they run on the cache still applies.
  params.put("CarParamsPrevRoute", stash.car_params, block=True)
  _save(params, cars)
  cloudlog.warning(f"per-car memory: stashed {prev_fingerprint}, restored {sorted(stash.values)} for {fingerprint}")


def swap_per_car_memory(params: Params, CP: car.CarParams) -> None:
  """
  Keeps the learned calibration and steering values of each car a device is moved between.

  When the car changed since the last route, the live values are stashed under the previous car. If a stash
  exists for this car, it is written back together with the CarParamsPrevRoute it was learned with, so
  calibrationd, paramsd, lagd and torqued keep the values instead of starting over.

  card must call this after it wrote CarParamsPrevRoute and before it writes CarParams: the daemons block on
  CarParams, so everything here is on disk before they read anything.

  Never raises. Any failure is logged and leaves the stock behavior, a reset by the daemons.
  """
  try:
    _swap(params, CP)
  except Exception:
    cloudlog.exception("per-car memory: swap failed, learned values are left to the stock reset")
