"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from typing import Any
from unittest import mock

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import rain_watch
from openpilot.sunnypilot.selfdrive.ui.rain_watch import WIPERS, RainWatch, read_wipers

CRV, COROLLA = "HONDA_CRV_6G", "TOYOTA_COROLLA_TSS2"
OFF, NOW_AND_THEN, SLOW, FAST = range(4)


def frames(stalk: int, motor: int) -> list[Any]:
  """What the CR-V sends, with a few other bits around the ones that count, as in a recorded drive."""
  return [SimpleNamespace(address=0x17C, src=0, dat=bytes(8)),
          SimpleNamespace(address=884, src=0, dat=bytes([0x39, 0x40, 0, 0, 0, 0x40, 0x40 | stalk << 4, 0])),
          SimpleNamespace(address=891, src=0, dat=bytes([0x40, 0, 0x04 | motor, 0, 0x18, 0, 0, 0])),
          SimpleNamespace(address=891, src=2, dat=bytes([0, 0, 0x03, 0, 0, 0, 0, 0]))]  # the same number on another bus means nothing


class TestRainWatch(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.now, self.stalk, self.motor = 100.0, OFF, 0
    self.watch = RainWatch(lambda: None)
    self.reads = 0
    patcher = mock.patch.object(rain_watch.messaging, "recv_one_or_none", self.receive)
    patcher.start()
    self.addCleanup(patcher.stop)

  def receive(self, socket):
    self.reads += 1
    return SimpleNamespace(can=frames(self.stalk, self.motor))

  def run_for(self, seconds: float, car: str = CRV) -> None:
    for _ in range(round(seconds * 60)):
      self.now += 1 / 60
      self.watch.update(self.now, car)

  def wipe(self, seconds: float = 2.0, rest: float = 8.8) -> None:
    self.motor = 1
    self.run_for(seconds)
    self.motor = 0
    self.run_for(rest)

  def test_reads_the_two_numbers(self):
    for stalk in range(4):
      for motor in range(4):
        assert read_wipers(frames(stalk, motor), WIPERS[CRV]) == (stalk, motor)
    assert read_wipers([], WIPERS[CRV]) == (None, None)
    assert read_wipers([SimpleNamespace(address=891, src=0, dat=b"\x01")], WIPERS[CRV]) == (None, None)  # too short

  def test_dry(self):
    self.run_for(30)
    self.stalk = NOW_AND_THEN  # on automatic, and nothing to wipe
    self.run_for(120)
    assert self.watch.amount == 0

  def test_now_and_then(self):
    self.stalk = NOW_AND_THEN
    self.run_for(5)
    self.wipe()
    assert self.watch.amount == 0  # one wipe can be a bug on the glass
    for _ in range(6):
      self.wipe()
      assert self.watch.amount == RainWatch.AMOUNT[NOW_AND_THEN]
    self.run_for(30)
    assert self.watch.amount > 0
    self.run_for(20)
    assert self.watch.amount == 0

  def test_cleaning_the_glass_is_not_rain(self):
    self.run_for(2)
    self.motor = 1
    self.run_for(5)
    self.motor = 0
    self.run_for(60)
    self.wipe()
    assert self.watch.amount == 0

  def test_the_harder_they_work_the_more_it_rains(self):
    self.stalk, self.motor = SLOW, 1
    self.run_for(6)
    assert self.watch.amount == 0
    self.run_for(4)
    assert self.watch.amount == RainWatch.AMOUNT[SLOW]
    self.stalk, self.motor = FAST, 2
    self.run_for(1)
    assert self.watch.amount == 1
    self.stalk = self.motor = OFF
    self.run_for(3)
    assert self.watch.amount == 1
    self.run_for(2)
    assert self.watch.amount == 0  # soon after they are turned off

  def test_only_the_cars_it_knows_and_only_when_asked(self):
    self.stalk, self.motor = FAST, 2
    for car in (COROLLA, ""):
      self.run_for(20, car)
      assert self.watch.amount == 0 and self.reads == 0
    self.run_for(20)
    assert self.watch.amount == 1 and 8 < self.reads / 20 < 13  # looks a second
    self.run_for(0.1, "")
    assert self.watch.amount == 0

  def test_a_new_drive_begins_dry(self):
    self.stalk, self.motor = FAST, 2
    self.run_for(20)
    self.watch.start_drive()
    assert self.watch.amount == 0

  def test_the_messages_stop(self):
    self.stalk, self.motor = SLOW, 1
    self.run_for(20)
    with mock.patch.object(rain_watch.messaging, "recv_one_or_none", return_value=None):
      self.run_for(50)
    assert self.watch.amount == 0

  def test_an_error_is_logged_once(self):
    with mock.patch.object(rain_watch.messaging, "recv_one_or_none", side_effect=ValueError), mock.patch.object(rain_watch.cloudlog, "exception") as log:
      self.run_for(5)
    assert log.call_count == 1 and self.watch.amount == 0
    self.run_for(5)
    assert self.reads == 0
