"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from typing import Any
from unittest import mock

from openpilot.cereal import messaging
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import engine_watch
from openpilot.sunnypilot.selfdrive.ui.engine_watch import ENGINE_SPEED, EngineWatch, engine_speed

CRV = "HONDA_CRV_6G"
SOURCE = ENGINE_SPEED[CRV]


def frame(rpm: int, address: int = SOURCE.address, bus: int = SOURCE.bus) -> SimpleNamespace:
  return SimpleNamespace(address=address, src=bus, dat=bytes([1, 2]) + rpm.to_bytes(2, "big") + bytes(4))


class TestEngineWatch(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.now, self.connected = 100.0, 0
    self.frames: list[Any] | None = []
    self.watch = EngineWatch(self.connect)
    patcher = mock.patch.object(engine_watch.messaging, "recv_one_or_none", lambda socket: self.receive(socket))
    patcher.start()
    self.addCleanup(patcher.stop)

  def connect(self):
    self.connected += 1
    return "socket"

  def receive(self, socket):
    return SimpleNamespace(can=self.frames) if self.frames is not None else None

  def run_for(self, seconds: float, rpm: int | None, moving: bool = True, car: str = CRV):
    self.frames = [frame(9000, 0x158), frame(rpm)] if rpm is not None else None
    for _ in range(round(seconds * 20)):
      self.now += 0.05
      self.watch.update(self.now, car, moving)

  def test_finds_the_right_message(self):
    assert engine_speed([frame(700, 0x158), frame(800, bus=2), frame(1250)], SOURCE) == 1250
    assert engine_speed([frame(0)], SOURCE) == 0
    assert engine_speed([], SOURCE) is None
    assert engine_speed([SimpleNamespace(address=SOURCE.address, src=SOURCE.bus, dat=b"\0\0")], SOURCE) is None  # cut short

  def test_a_real_can_message(self):
    message = messaging.new_message("can", 2)
    message.can[0].address, message.can[0].dat, message.can[0].src = 0x158, bytes(8), 0
    message.can[1].address, message.can[1].dat, message.can[1].src = 0x17C, bytes([0, 0, 0x05, 0xDC, 0, 0, 0, 0]), 0
    assert engine_speed(messaging.log_from_bytes(message.to_bytes()).can, SOURCE) == 1500

  def test_engine_off_and_on(self):
    self.run_for(1, 0)
    assert self.watch.off is True
    self.run_for(1, 1300)
    assert self.watch.off is False
    self.run_for(1, 0)
    assert self.watch.off is True

  def test_a_moment_is_not_enough(self):
    self.run_for(1, 1300)
    self.run_for(1, 0)
    self.run_for(0.15, 1300)
    assert self.watch.off is True
    self.run_for(1, 0)
    assert self.watch.off is True

  def test_an_engine_that_stops_at_lights_is_not_a_hybrid(self):
    self.run_for(5, 1300)
    self.run_for(20, 0, moving=False)
    assert self.watch.off is None
    self.run_for(5, 1300)
    assert self.watch.off is None

  def test_a_hybrid_stays_one_when_it_stops(self):
    self.run_for(2, 0)
    self.run_for(20, 0, moving=False)
    assert self.watch.off is True
    self.watch.start_drive()
    assert self.watch.off is None

  def test_unknown_again_when_the_messages_stop(self):
    self.run_for(1, 0)
    self.run_for(0.5, None)
    assert self.watch.off is True
    self.run_for(1, None)
    assert self.watch.off is None

  def test_other_cars_are_never_looked_at(self):
    self.run_for(5, 0, car="TOYOTA_COROLLA_TSS2")
    self.run_for(5, 0, car="")
    assert self.watch.off is None and self.connected == 0
    self.run_for(5, 0)
    assert self.connected == 1

  def test_trouble_with_the_messages_only_costs_the_glow(self):
    self.run_for(1, 0)
    with mock.patch.object(self, "receive", side_effect=RuntimeError):
      self.run_for(1, 0)
    assert self.watch.off is None
    self.run_for(1, 0)
    assert self.watch.off is None
