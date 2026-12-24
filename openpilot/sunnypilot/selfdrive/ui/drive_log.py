"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the comma four remembers about your drives: the totals of each day for five weeks, and your bests. No places, no
times of day and no routes. It is kept in one param that stays on the device: it is not copied into the driving logs, not
part of the sunnylink backup, and sunnylink cannot read it (see LOCAL_PARAMS in params_guard.py).
"""
import datetime
import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from openpilot.sunnypilot.selfdrive.ui.drive_tracker import SHORTEST_SCORED, Drive

PARAM = "DriveLog"
KEEP_DAYS = 35
RECORDS_AFTER = 3  # drives. Before that nearly every drive would be a record


class Best(StrEnum):
  STEERED = "steered"  # seconds, the longest stretch on the move without steering turning off
  DISTANCE = "distance"  # meters
  SMOOTH = "smooth"  # points


# what this drive can set a record in, the one worth telling first, and by how much it has to beat the last one
RECORDS = ((Best.STEERED, 60.0), (Best.DISTANCE, 200.0))


@dataclass
class Day:
  distance: float = 0.0  # meters
  moving: float = 0.0  # seconds
  steered: float = 0.0  # seconds of those with openpilot steering
  drives: int = 0


@dataclass(frozen=True)
class Week:
  distances: tuple[float, ...]  # meters, Monday first
  today: int  # 0 is Monday
  drives: int
  steered_share: float

  @property
  def distance(self) -> float:
    return sum(self.distances)


@dataclass(frozen=True)
class Record:
  best: Best
  value: float


@dataclass(frozen=True)
class Saved:
  """What the end of a drive has to tell, besides the drive itself."""
  record: Record | None = None
  week: Week | None = None
  smooth_before: int | None = None  # your best score until this drive


def _number(value: Any) -> float:
  """Anything that is not a sensible amount counts as nothing. This file can have been cut short, or come from another version."""
  usable = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
  return float(value) if usable else 0.0


@dataclass
class DriveLog:
  days: dict[datetime.date, Day] = field(default_factory=dict)
  bests: dict[Best, float] = field(default_factory=dict)
  drives: int = 0

  @classmethod
  def load(cls, data: Any) -> "DriveLog":
    log = cls()
    if not isinstance(data, dict):
      return log
    days, bests = data.get("days"), data.get("bests")
    for name, day in (days.items() if isinstance(days, dict) else ()):
      try:
        date = datetime.date.fromisoformat(name)
      except ValueError:
        continue
      if isinstance(day, list) and len(day) == 4:
        distance, moving, steered, drives = map(_number, day)
        log.days[date] = Day(distance, moving, min(steered, moving), int(drives))
    for best in Best:
      if isinstance(bests, dict) and _number(bests.get(best)) > 0:
        log.bests[best] = _number(bests[best])
    log.drives = int(_number(data.get("drives")))
    return log

  def dump(self) -> dict:
    return {
      "days": {date.isoformat(): [round(day.distance), round(day.moving), round(day.steered), day.drives] for date, day in sorted(self.days.items())},
      "bests": {str(best): round(value) for best, value in self.bests.items()},
      "drives": self.drives,
    }

  def add(self, drive: Drive, today: datetime.date | None, *, records: bool = True, smooth: bool = True) -> Saved:
    """Adds a finished drive. today is None while the device does not know the day: the drive still counts for your bests."""
    record, week, smooth_before = None, None, None
    if records:
      record = self._new_record(drive)
      if today is not None:
        self._add_to_day(drive, today)
        week = self.week(today)
      self.drives += 1
    if smooth:
      before = self.bests.get(Best.SMOOTH)
      smooth_before = round(before) if before is not None else None
      if drive.moving >= 60 * SHORTEST_SCORED:  # around the block without braking hard is no feat
        self.bests[Best.SMOOTH] = max(before or 0.0, float(drive.smoothness))
    return Saved(record, week, smooth_before)

  def _new_record(self, drive: Drive) -> Record | None:
    found = None
    for best, margin in RECORDS:
      value = drive.longest_steered if best == Best.STEERED else drive.distance
      before = self.bests.get(best, 0.0)
      if found is None and self.drives >= RECORDS_AFTER and value >= before + margin:
        found = Record(best, value)
      self.bests[best] = max(before, value)
    return found

  def _add_to_day(self, drive: Drive, today: datetime.date) -> None:
    # a day in the future is from when the clock was wrong
    self.days = {date: day for date, day in self.days.items() if 0 <= (today - date).days < KEEP_DAYS}
    day = self.days.setdefault(today, Day())
    day.distance += drive.distance
    day.moving += drive.moving
    day.steered += drive.steered
    day.drives += 1

  def week(self, today: datetime.date) -> Week:
    monday = today - datetime.timedelta(days=today.weekday())
    days = [self.days.get(monday + datetime.timedelta(days=i), Day()) for i in range(7)]
    moving = sum(day.moving for day in days)
    return Week(tuple(day.distance for day in days), today.weekday(), sum(day.drives for day in days),
                sum(day.steered for day in days) / moving if moving > 0 else 0.0)
