"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from openpilot.common.spinner import Spinner
from openpilot.system.manager import build
from openpilot.system.ui.sunnypilot.lib import hand_over

# stands in for the loading screen: the same calls in the same order, without a window. "stuck" never answers
LOADING_SCREEN = """
import select, sys, time
from openpilot.system.ui.sunnypilot.lib import hand_over
hand_over.NOTE, hand_over.ON_ITS_OWN, hand_over.KEEP_PICTURE = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
mine = hand_over.HandOver()
print("up", flush=True)
while not mine.over or "stuck" in sys.argv:
  if select.select([sys.stdin], [], [], 0.0)[0] and sys.stdin.readline().strip() == hand_over.LEAVE:
    mine.start()
    print("left", flush=True)
  time.sleep(0.005)
print("last picture", flush=True)
mine.keep_picture()
"""


class TestHandOver(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.note = os.path.join(folder.name, "loading_screen")
    self.program = os.path.join(folder.name, "spinner.py")
    with open(self.program, "w") as f:
      f.write(LOADING_SCREEN)
    patch = mock.patch.object(hand_over, "NOTE", self.note)
    patch.start()
    self.addCleanup(patch.stop)

  def loading_screen(self, on_its_own: float = 20.0, keep_picture: float = 20.0, *extra: str) -> tuple[Spinner, subprocess.Popen]:
    proc = subprocess.Popen([sys.executable, self.program, self.note, str(on_its_own), str(keep_picture), *extra],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdout is not None
    self.said = proc.stdout
    self.addCleanup(self.said.close)
    self.addCleanup(proc.wait)
    self.addCleanup(proc.kill)
    self.assertEqual(self.said.readline(), b"up\n")
    spinner = Spinner.__new__(Spinner)
    spinner.spinner_proc = proc
    return spinner, proc

  def test_stays_until_the_next_screen_is_ready(self):
    spinner, proc = self.loading_screen()
    spinner.hand_over()
    spinner.close()  # the build is done with it, and must not end it anymore
    self.assertEqual(self.said.readline(), b"left\n")
    time.sleep(0.2)
    self.assertIsNone(proc.poll())

    pid = hand_over.take_over()
    self.assertEqual(pid, proc.pid)
    self.assertEqual(self.said.readline(), b"last picture\n")  # it stopped drawing before take_over was done
    self.assertFalse(os.path.exists(self.note))
    time.sleep(0.1)
    self.assertIsNone(proc.poll())  # but its last picture is still up

    hand_over.finish(pid)
    self.assertEqual(proc.wait(5), -signal.SIGKILL)
    self.assertIsNone(hand_over.take_over())  # only once

  def test_one_that_does_not_answer_is_ended_anyway(self):
    spinner, proc = self.loading_screen(20.0, 20.0, "stuck")
    spinner.hand_over()
    start = time.monotonic()
    pid = hand_over.take_over()
    self.assertLess(time.monotonic() - start, hand_over.ANSWER_WITHIN + 1.0)
    hand_over.finish(pid)
    self.assertEqual(proc.wait(5), -signal.SIGKILL)
    self.assertFalse(os.path.exists(self.note))

  def test_gives_up_when_nobody_comes(self):
    spinner, proc = self.loading_screen(on_its_own=0.3)
    spinner.hand_over()
    self.assertEqual(proc.wait(10), 0)
    self.assertFalse(os.path.exists(self.note))

  def test_does_not_stay_when_the_next_screen_goes_away(self):
    spinner, proc = self.loading_screen(keep_picture=0.2)
    spinner.hand_over()
    self.assertIsNotNone(hand_over.take_over())
    self.assertEqual(proc.wait(10), 0)

  def test_still_closes_the_old_way(self):
    spinner, proc = self.loading_screen()
    spinner.close()
    self.assertEqual(proc.wait(5), -signal.SIGTERM)

  def test_dead_loading_screen(self):
    spinner, proc = self.loading_screen()
    proc.kill()
    proc.wait()
    spinner.hand_over()
    self.assertFalse(os.path.exists(self.note))

  def test_never_ends_another_program(self):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    self.addCleanup(other.wait)
    self.addCleanup(other.kill)
    hand_over.leave(other.pid)  # an old note, and the number belongs to something else by now
    self.assertIsNone(hand_over.take_over())
    self.assertFalse(os.path.exists(self.note))
    self.assertIsNone(other.poll())

  def test_nothing_to_take_over(self):
    self.assertIsNone(hand_over.take_over())
    hand_over.finish(None)
    with open(self.note, "w") as f:
      f.write("not a number")
    self.assertIsNone(hand_over.take_over())

  def test_loading_screen_does_not_take_over_from_itself(self):
    hand_over.leave(os.getpid())
    self.assertIsNone(hand_over.take_over())
    self.assertTrue(os.path.exists(self.note))

  def test_trouble_never_reaches_the_next_screen(self):
    with mock.patch.object(hand_over, "_left_behind", side_effect=PermissionError), mock.patch.object(hand_over.traceback, "print_exc"):
      self.assertIsNone(hand_over.take_over())

  def test_only_the_comma_four_and_only_a_good_build(self):
    for device, agnos, code, left in (("mici", True, 0, True), ("tizi", True, 0, False), ("pc", False, 0, False), ("mici", True, 1, False)):
      with self.subTest(device=device, code=code):
        spinner = mock.Mock()
        with mock.patch.object(build, "Spinner", return_value=spinner), mock.patch.object(build, "AGNOS", agnos), \
             mock.patch.object(build, "HARDWARE") as hardware, mock.patch.object(build, "fetch_lfs_files", return_value=False), \
             mock.patch.object(build, "_run_scons", return_value=code), mock.patch.object(build, "_looks_like_link_failure", return_value=False), \
             mock.patch.object(build.os, "sched_setaffinity", create=True), mock.patch.object(build.os, "sync"), \
             mock.patch.object(build, "fail", side_effect=SystemExit):
          hardware.get_device_type.return_value = device
          try:
            build.build()
          except SystemExit:
            self.assertNotEqual(code, 0)
        self.assertEqual(spinner.hand_over.called, left)


if __name__ == "__main__":
  unittest.main()
