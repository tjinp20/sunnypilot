"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

import numpy as np

from openpilot.cereal import log
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui.drive_tracker import AlertStatus, Drive, DriveTracker

EventName = log.OnroadEvent.EventName
STEP = 0.05


class TestDriveTracker(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.tracker = DriveTracker()
    self.now = 1000.0

  def run_for(self, seconds: float, *, ignition=True, started=True, speed=0.0, shown=None, steering=False, alert="", status=AlertStatus.normal,
              accel=0.0, parked=False, electric=False):
    for _ in range(round(seconds / STEP)):
      self.now += STEP
      self.tracker.update(self.now, ignition, started, speed, speed if shown is None else shown, steering, alert, status, accel,
                          parked=parked, electric=electric)

  def park(self) -> Drive | None:
    self.run_for(0.5, ignition=False, started=False)
    return self.tracker.take_finished()

  def test_adds_up_a_drive(self):
    self.run_for(5, started=False)  # ignition on, openpilot not up yet
    self.run_for(60)  # standing still
    self.run_for(100, speed=10.0, shown=10.5)
    self.run_for(300, speed=20.0, shown=21.0, steering=True)
    drive = self.park()
    assert drive is not None
    np.testing.assert_allclose((drive.duration, drive.distance, drive.top_speed), (460, 7000, 21.0), rtol=0.01)
    np.testing.assert_allclose(drive.steered_share, 0.75, atol=0.01)  # of the time the car was moving
    assert drive.alerts == 0

  def test_each_drive_is_handed_over_once(self):
    self.run_for(10, speed=10.0)
    assert self.tracker.take_finished() is None  # not while it is going on
    assert self.park() is not None
    assert self.park() is None

  def test_electric_miles(self):
    self.run_for(100, speed=10.0, electric=True)
    self.run_for(50, speed=20.0)
    self.run_for(60, electric=True)  # at a light
    self.run_for(1.5, parked=True, electric=True)
    first = self.tracker.take_finished()
    self.run_for(100, speed=10.0, electric=True)
    drive = self.park()
    assert first is not None and drive is not None
    np.testing.assert_allclose((first.electric, first.distance), (1000, 2000), rtol=0.01)
    np.testing.assert_allclose((drive.electric, drive.distance), (2000, 3000), rtol=0.01)

  def test_distance_so_far(self):
    assert self.tracker.distance == 0
    self.run_for(100, speed=10.0)
    np.testing.assert_allclose(self.tracker.distance, 1000, rtol=0.01)
    self.park()
    assert self.tracker.distance == 0

  def test_handed_over_in_park_with_the_car_still_on(self):
    self.run_for(100, speed=10.0)
    self.run_for(0.5, parked=True)
    assert self.tracker.take_finished() is None  # the lever only went past it
    self.run_for(1.0, parked=True)
    drive = self.tracker.take_finished()
    assert drive is not None and not drive.again
    np.testing.assert_allclose(drive.distance, 1000, rtol=0.01)
    self.run_for(60, parked=True)
    assert self.tracker.take_finished() is None  # once
    assert self.park() is None  # and not again when the car goes off

  def test_driving_on_after_park_is_the_same_drive(self):
    self.run_for(100, speed=10.0)
    self.run_for(5, parked=True)
    first = self.tracker.take_finished()
    self.run_for(50, speed=10.0)
    assert self.tracker.take_finished() is None
    self.run_for(5, parked=True)
    second = self.tracker.take_finished()
    assert first is not None and second is not None and second.again
    np.testing.assert_allclose((first.distance, second.distance), (1000, 1500), rtol=0.01)  # the first one is not touched
    self.run_for(50, speed=10.0)
    third = self.park()  # off without ever being in park
    assert third is not None and third.again
    np.testing.assert_allclose(third.distance, 2000, rtol=0.01)

  def test_sitting_in_park_is_no_drive(self):
    self.run_for(30, parked=True)
    assert self.tracker.take_finished() is None
    self.run_for(100, speed=10.0)
    self.run_for(2, parked=True)
    drive = self.tracker.take_finished()
    assert drive is not None and not drive.again
    self.run_for(3, speed=2.0)  # a few meters to a better spot
    self.run_for(5, parked=True)
    assert self.tracker.take_finished() is None and self.park() is None

  def test_the_next_drive_after_park_is_a_new_one(self):
    self.run_for(100, speed=10.0)
    self.run_for(5, parked=True)
    self.tracker.take_finished()
    self.park()
    self.run_for(50, speed=10.0)
    drive = self.park()
    assert drive is not None and not drive.again
    np.testing.assert_allclose(drive.distance, 500, rtol=0.01)

  def test_where_you_went_is_gone_when_the_car_is_off(self):
    self.run_for(5, speed=10.0)
    for i in range(20):
      self.tracker.add_place(self.now + i, 39.74 + 0.001 * i, -104.99, 5.0)
    self.run_for(2, parked=True)
    in_park = self.tracker.take_finished()
    assert in_park is not None and len(in_park.places) == 20
    in_park.places.clear()  # what the recap does with it
    assert self.tracker._drive is not None and len(self.tracker._drive.places) == 20  # you may drive on
    self.park()
    assert self.tracker._drive is None and self.tracker._route._places == []

  def test_a_new_drive_starts_from_zero(self):
    self.run_for(100, speed=30.0, steering=True)
    self.park()
    self.run_for(10, speed=5.0)
    drive = self.park()
    assert drive is not None and drive.top_speed == 5.0 and drive.steered == 0
    np.testing.assert_allclose(drive.distance, 50, rtol=0.02)

  def test_restart_of_the_driving_processes_is_the_same_drive(self):
    self.run_for(50, speed=10.0)
    self.run_for(5, started=False)
    self.run_for(50, speed=10.0)
    drive = self.park()
    assert drive is not None
    np.testing.assert_allclose(drive.distance, 1000, rtol=0.02)

  def test_ignition_without_openpilot_is_no_drive(self):
    self.run_for(60, started=False)
    assert self.park() is None

  def test_a_gap_is_not_filled_in(self):
    self.run_for(10, speed=10.0)
    self.now += 600  # the process was held up
    self.run_for(10, speed=10.0)
    drive = self.park()
    assert drive is not None and drive.distance < 220 and drive.duration < 22

  def test_counts_what_asked_for_something(self):
    self.run_for(3, alert="startupMaster/permanent", status=AlertStatus.userPrompt)  # the orange greeting on a development branch
    self.run_for(3, alert="laneChange/warning")
    self.run_for(3, alert="steerSaturated/warning", status=AlertStatus.userPrompt)
    self.run_for(1)
    self.run_for(1, alert="steerSaturated/warning", status=AlertStatus.userPrompt)  # still the same one
    self.run_for(10)
    self.run_for(3, alert="steerSaturated/warning", status=AlertStatus.userPrompt)
    self.run_for(3, alert="driverDistracted3/permanent", status=AlertStatus.critical)
    drive = self.park()
    assert drive is not None and drive.alerts == 3

  def test_never_moved(self):
    self.run_for(30, steering=True)
    drive = self.park()
    assert drive is not None and drive.steered_share == 0

  def test_longest_steered_stretch(self):
    self.run_for(60, speed=20.0, steering=True)
    self.run_for(30, steering=True)  # a red light does not end it, and does not count
    self.run_for(120, speed=20.0, steering=True)
    self.run_for(5, speed=20.0)
    self.run_for(100, speed=20.0, steering=True)
    drive = self.park()
    assert drive is not None
    np.testing.assert_allclose(drive.longest_steered, 180, atol=0.2)

  def test_smooth_drive_is_a_hundred(self):
    for accel in (1.5, -1.5, 0.0):
      self.run_for(120, speed=15.0, accel=accel)
    drive = self.park()
    assert drive is not None and drive.smoothness == 100 and drive.hard_brakes == 0

  def test_a_hard_brake_is_counted_once_and_felt(self):
    self.run_for(300, speed=15.0)
    for push in (-2.5, -3.5, -2.6, -3.4, -2.2):  # the foot is never flat on the pedal
      self.run_for(0.4, speed=12.0, accel=push)
    self.run_for(300, speed=15.0)
    once = self.park()
    assert once is not None and once.hard_brakes == 1 and 85 < once.smoothness < 97
    self.run_for(300, speed=15.0)
    for _ in range(3):
      self.run_for(1.5, speed=12.0, accel=-4.0)
      self.run_for(60, speed=12.0)
    often = self.park()
    assert often is not None and often.hard_brakes == 3 and often.smoothness < once.smoothness - 8

  def test_score_never_leaves_the_scale(self):
    self.run_for(600, speed=10.0, accel=-50.0)
    for _ in range(40):
      self.run_for(1, speed=10.0, accel=-8.0)
      self.run_for(1, speed=10.0)
    drive = self.park()
    assert drive is not None and drive.smoothness == 0 and math.isfinite(drive.roughness)

  def test_standing_still_is_not_felt(self):
    self.run_for(60, speed=0.0, accel=-5.0)  # some cars report a push while the brake holds them
    drive = self.park()
    assert drive is not None and drive.hard_brakes == 0 and drive.roughness == 0

  def test_line_keeps_the_shape_however_long_the_drive(self):
    for minutes in (3, 40, 300):
      tracker = DriveTracker()
      for i in range(minutes * 60 * 2):
        at = i / (minutes * 120)
        tracker.update(i / 2, True, True, 30 * math.sin(math.pi * at), 0, False, accel=-4.0 if 0.7 < at < 0.72 else 0.0)
      tracker.update(1e6, False, False, 0, 0, False)
      drive = tracker.take_finished()
      assert drive is not None and 50 <= len(drive.line) <= 120
      speeds, brakes = np.array(drive.line).T
      assert abs(speeds.argmax() / len(speeds) - 0.5) < 0.05 and 29 < speeds.max() <= 30
      hard = np.flatnonzero(brakes > 3) / len(brakes)
      assert len(hard) and hard.min() > 0.66 and hard.max() < 0.76

  def test_the_line_and_new_states_belong_to_one_drive(self):
    self.run_for(5, speed=10.0)
    for i in range(20):
      self.tracker.add_place(self.now + i, 39.74 + 0.001 * i, -104.99, 5.0)
    self.tracker.add_new_state("CO")
    drive = self.park()
    assert drive is not None and len(drive.places) == 20 and drive.new_states == ["CO"]
    self.run_for(5, speed=10.0)
    again = self.park()
    assert again is not None and again.places == [] and again.new_states == []

  def test_nothing_is_kept_without_a_drive(self):
    self.tracker.add_place(self.now, 39.74, -104.99, 5.0)
    self.tracker.add_new_state("CO")
    self.run_for(5, speed=10.0)
    drive = self.park()
    assert drive is not None and drive.places == [] and drive.new_states == []

  def test_places_are_never_printed(self):
    assert "39.74" not in repr(Drive(places=[(39.74, -104.99)]))

  def test_minutes_in_traffic(self):
    def go(seconds: float, speed: float):
      for _ in range(round(seconds / STEP)):
        self.now += STEP
        self.tracker.update(self.now, True, True, speed, speed, False, car_ahead=True)
    go(60, 29.0)
    go(300, 2.5)
    go(20, 29.0)
    drive = self.park()
    assert drive is not None
    np.testing.assert_allclose(drive.traffic, 300, atol=3)
    assert self.tracker.traffic.seconds is None and self.tracker.traffic.cleared is None  # nothing left for the next drive
