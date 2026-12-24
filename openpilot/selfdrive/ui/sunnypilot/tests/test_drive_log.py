"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import datetime
import json

from openpilot.common.params import ParamKeyFlag, Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.drive_log import KEEP_DAYS, PARAM, RECORDS_AFTER, Best, DriveLog
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import Drive
from openpilot.sunnypilot.sunnylink.athena.params_guard import is_local_param

THURSDAY = datetime.date(2026, 12, 24)
DAY = datetime.timedelta(days=1)
DONT_LOG = 0x20  # ParamKeyFlag in openpilot/common/params.h, the python enum does not carry it


def drive(miles: float = 5, minutes: float = 10, steered: float = 0.8, longest: float = 5, roughness: float = 0.0) -> Drive:
  moving = 60 * minutes
  return Drive(duration=moving, distance=1609 * miles, top_speed=20, moving=moving, steered=steered * moving, longest_steered=60 * longest, roughness=roughness)


class TestDriveLog(OpenpilotTestCase):
  def test_the_week_so_far(self):
    log = DriveLog()
    log.add(drive(100), THURSDAY - 4 * DAY)  # Sunday, last week
    log.add(drive(10), THURSDAY - 3 * DAY)
    log.add(drive(5, steered=0.4), THURSDAY)
    week = log.add(drive(5, steered=0.4), THURSDAY).week
    assert week is not None
    assert [round(meters / 1609) for meters in week.distances] == [10, 0, 0, 10, 0, 0, 0]
    assert week.today == 3 and week.drives == 3
    self.assertAlmostEqual(week.steered_share, (0.8 + 0.4 + 0.4) / 3)

  def test_no_records_until_there_is_something_to_beat(self):
    log = DriveLog()
    for i in range(RECORDS_AFTER):
      assert log.add(drive(5 + 5 * i, longest=5 + 5 * i), THURSDAY).record is None
    record = log.add(drive(50, longest=40), THURSDAY).record
    assert record is not None and record.best == Best.STEERED and record.value == 40 * 60  # the one worth telling first
    record = log.add(drive(80, longest=10), THURSDAY).record
    assert record is not None and record.best == Best.DISTANCE
    assert log.add(drive(80.05, longest=40.5), THURSDAY).record is None  # not worth a word
    assert log.add(drive(5), THURSDAY).record is None

  def test_best_score(self):
    log = DriveLog()
    first = log.add(drive(roughness=10), THURSDAY)
    assert first.smooth_before is None
    score = drive(roughness=10).smoothness
    assert log.add(drive(roughness=30), THURSDAY).smooth_before == score
    assert log.add(drive(), THURSDAY).smooth_before == score
    assert log.add(drive(), THURSDAY).smooth_before == 100

  def test_around_the_block_is_no_best(self):
    log = DriveLog()
    log.add(drive(1, minutes=3), THURSDAY)
    assert log.add(drive(), THURSDAY).smooth_before is None

  def test_each_part_can_be_off(self):
    log = DriveLog()
    saved = log.add(drive(), THURSDAY, records=False, smooth=False)
    assert saved.record is saved.week is saved.smooth_before is None
    assert log.dump() == DriveLog().dump()

  def test_without_a_clock(self):
    log = DriveLog()
    saved = log.add(drive(), None)
    assert saved.week is None and not log.days and log.bests[Best.DISTANCE] == 5 * 1609

  def test_forgets_old_days_and_ones_that_have_not_been(self):
    log = DriveLog()
    log.add(drive(), THURSDAY + 400 * DAY)  # the clock was wrong
    for i in range(60):
      log.add(drive(), THURSDAY - (60 - i) * DAY)
    log.add(drive(), THURSDAY)
    assert len(log.days) == KEEP_DAYS and max(log.days) == THURSDAY
    assert len(json.dumps(log.dump())) < 2000

  def test_what_is_saved_can_be_read_back(self):
    log = DriveLog()
    for i in range(5):
      log.add(drive(5 + i, longest=i), THURSDAY - i * DAY)
    again = DriveLog.load(json.loads(json.dumps(log.dump())))
    assert again.dump() == log.dump() and again.drives == 5

  def test_a_broken_file_is_an_empty_log(self):
    for data in (None, [], "x", 5, {}, {"days": []}, {"days": {"x": [1, 2, 3, 4], "2026-12-24": [1, 2]}, "bests": 3, "drives": "many"},
                 {"days": {"2026-12-24": None}, "bests": {"steered": "x", "distance": -5, "smooth": float("nan"), "other": 1}, "drives": None}):
      with self.subTest(data=data):
        log = DriveLog.load(data)
        assert not log.days and not log.bests and log.drives == 0
        assert log.add(drive(), THURSDAY).week is not None

  def test_stays_on_the_device(self):
    params = Params()
    assert PARAM.encode() in params.all_keys(DONT_LOG)  # not in the driving logs
    assert PARAM.encode() not in params.all_keys(ParamKeyFlag.BACKUP)
    assert is_local_param(PARAM)
