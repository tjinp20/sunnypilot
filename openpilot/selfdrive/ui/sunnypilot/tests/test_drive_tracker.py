"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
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

  def run_for(self, seconds: float, *, ignition=True, started=True, speed=0.0, shown=None, steering=False, alert="", status=AlertStatus.normal):
    for _ in range(round(seconds / STEP)):
      self.now += STEP
      self.tracker.update(self.now, ignition, started, speed, speed if shown is None else shown, steering, alert, status)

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
