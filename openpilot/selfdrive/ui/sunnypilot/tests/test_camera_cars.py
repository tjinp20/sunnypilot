"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import os
import random
import sys
import time

from openpilot.cereal import messaging
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.camera_cars import LONG, PLACES, WIRE, CameraCars, Rounds, Seen, read

EMPTY = bytes.fromhex("00002000000000000000ff1fe402fe010000409c").ljust(LONG, b"\0")


def place(seen: Seen | None, count: int = 0, number: int = 7) -> bytes:
  """One message, the way the camera sends it."""
  if seen is None:
    return EMPTY[:2] + count.to_bytes(2, "little") + EMPTY[4:]
  ahead, left, speed = seen
  numbers = round(ahead / 0.0565 + 4170) | 0b101 << 13 | round(left * 100 + 24576) << 16 | round(speed * 10 + 1536) << 32 | 0xf << 44
  return bytes(2) + count.to_bytes(2, "little") + bytes([number, 0]) + numbers.to_bytes(6, "little") + bytes([0xff] * (LONG - 12))


def round_of(*cars: Seen, count: int = 0) -> list[tuple[int, bytes]]:
  return [(address, place(cars[i] if i < len(cars) else None, count, i + 1)) for i, address in enumerate(PLACES)]


def near(seen: list[Seen] | None, *cars: Seen) -> bool:
  return seen is not None and len(seen) == len(cars) and all(abs(a - b) < 0.06 for one, other in zip(sorted(seen), sorted(cars), strict=True)
                                                             for a, b in zip(one, other, strict=True))


class TestTheList(OpenpilotTestCase):
  def test_one_recorded_by_a_real_car(self):
    data = bytes.fromhex("9e9f20002700b9146d611f0600260062769c0c000200020801fc0f9474027fa6").ljust(LONG, b"\0")
    seen = read(data)
    assert seen is not None and near([seen], (64.1, 3.65, 3.1))

  def test_every_place_and_its_limits(self):
    assert read(EMPTY) is None
    for car in ((0.0, 0.0, 0.0), (5.0, -3.7, -40.0), (150.0, 7.4, 12.5), (-3.0, -7.2, 0.0), (220.0, 60.0, 100.0)):
      with self.subTest(car):
        seen = read(place(car))
        assert seen is not None and near([seen], car)

  def test_in_any_order(self):
    rng, rounds = random.Random(1), Rounds()
    for count in range(50):
      cars = [(rng.uniform(5, 120), rng.uniform(-8, 8), rng.uniform(-5, 5)) for _ in range(rng.randrange(17))]
      messages = round_of(*cars, count=count)
      rng.shuffle(messages)
      said = [rounds.add(*message) for message in messages]
      assert said[:-1] == [None] * 15 and near(said[-1], *cars)

  def test_a_lost_message_costs_one_round(self):
    rounds, car = Rounds(), (30.0, 3.6, 1.0)
    for count in range(5):
      assert not any(rounds.add(*message) is not None for message in round_of(car, count=count)[1:])
    assert len(rounds._rounds) <= 2
    assert near([rounds.add(*message) for message in round_of(car, count=9)][-1], car)

  def test_rounds_that_overlap(self):
    rounds, first, second = Rounds(), round_of((30.0, 3.6, 1.0), count=1), round_of((40.0, 3.6, 1.0), count=2)
    said = [rounds.add(*message) for message in (*first[:15], second[0], first[15], *second[1:])]
    assert near(next(seen for seen in said if seen is not None), (30.0, 3.6, 1.0))

  def test_anything_else_on_that_wire(self):
    rounds = Rounds()
    for address, data in ((0x60, bytes(16)), (0x63, bytes(64)), (0x82, bytes(64)), (0x62, bytes(8)), (0x62, b"")):
      assert rounds.add(address, data) is None and not rounds._rounds


TALK = "import os, pickle, sys; pickle.dump([(float(os.getpid()), 0.0, 0.0)], sys.stdout.buffer); sys.stdout.buffer.flush(); sys.stdin.read()"


class TestCameraCars(OpenpilotTestCase):
  def cars(self, *command: str) -> CameraCars:
    cars = CameraCars(list(command)) if command else CameraCars()
    self.addCleanup(cars.run, False)
    return cars

  def wait(self, condition) -> None:
    until = time.monotonic() + 30
    while not condition():
      assert time.monotonic() < until
      time.sleep(0.01)

  def test_it_only_runs_while_it_is_needed(self):
    cars = self.cars(sys.executable, "-c", TALK)
    assert not cars.on and cars.take() is None
    for _ in range(2):
      cars.run(True)
      cars.run(True)
      said: list = []
      self.wait(lambda said=said: said.append(cars.take()) or said[-1])
      assert cars.on and cars.take() is None  # the same is not new twice
      pid = int(said[-1][0][0])
      cars.run(False)
      assert not cars.on and cars.take() is None

      def gone(pid=pid) -> bool:
        try:
          os.kill(pid, 0)
        except ProcessLookupError:
          return True
        return False
      self.wait(gone)

  def test_when_it_stops_by_itself(self):
    for command in ((sys.executable, "-c", "print('hello')"), (sys.executable, "-c", "import sys; sys.exit(1)"), ("/no/such/program",)):
      cars = self.cars(*command)
      cars.run(True)
      listener = cars._listener
      time.sleep(0.4)
      cars.run(True)
      assert cars._listener is listener and cars.take() is None  # it is not started over and over

  def test_the_real_one(self):
    wires, cars, car = messaging.PubMaster(["can"]), self.cars(), (30.0, -3.6, 1.0)
    cars.run(True)
    count, said = 0, []

    def drive() -> bool:
      nonlocal count
      count += 1
      messages, others = round_of(car, count=count), round_of((50.0, 3.6, 0.0), (60.0, 3.6, 0.0), count=count)
      for part in (messages[9:], messages[:9]):
        word = messaging.new_message("can", len(part) * 2)
        for i, (address, data) in enumerate(part):
          word.can[2 * i] = {"address": address, "dat": data, "src": WIRE}
          word.can[2 * i + 1] = {"address": address, "dat": others[i][1], "src": WIRE + 128}  # what the comma sent itself
        wires.send("can", word)
        time.sleep(0.01)
      said.append(cars.take())
      return said[-1] is not None
    self.wait(drive)
    assert near(said[-1], car)
