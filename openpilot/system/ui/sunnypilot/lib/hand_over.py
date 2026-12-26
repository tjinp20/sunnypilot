"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Keeps the loading screen of the comma four up until the next screen has something to show.

While no program has the screen, the comma puts its own startup picture on it. The loading screen used to end when the
build was done, seconds before the interface had its first picture. The startup picture came back in between, and it
looked as if the device had crashed and started over.

Now the build leaves the loading screen running, with a note that says which process it is (leave). Whichever program
draws next asks it to stop drawing right before its own first picture goes up (take_over), and ends it right after
(finish). Opening the screen does not change what is on it, only the first picture does, so nothing shows in between.

None of this may ever hold up the start: the loading screen gives up by itself after a while, a program that wants the
screen only waits a moment for it, and whatever goes wrong, the worst that happens is the startup picture.
"""
import os
import signal
import subprocess
import time
import traceback

NOTE = "/tmp/loading_screen"
LEAVE = "hand over"  # what the build says to the loading screen

ON_ITS_OWN = 25.0  # seconds the loading screen waits for the next screen
ANSWER_WITHIN = 0.5  # and the next screen for the loading screen to stop drawing
KEEP_PICTURE = 3.0  # and the last picture stays, if the next screen goes away before it shows one


def _forget() -> None:
  try:
    os.unlink(NOTE)
  except FileNotFoundError:
    pass


# ---- the build

def leave(pid: int) -> None:
  with open(NOTE, "w") as f:
    f.write(str(pid))


# ---- the loading screen

class HandOver:
  def __init__(self):
    self._asked = False
    self._until: float | None = None
    signal.signal(signal.SIGUSR1, self._ask)

  def _ask(self, sig, frame) -> None:
    self._asked = True

  def start(self) -> None:
    """From here on nobody else ends the loading screen."""
    if self._until is None:
      self._until = time.monotonic() + ON_ITS_OWN
      os.nice(10)  # everything else is starting now, and all of it matters more

  @property
  def over(self) -> bool:
    return self._asked or (self._until is not None and time.monotonic() > self._until)

  def keep_picture(self) -> None:
    """Call this after the last picture. It stays on the screen for as long as this process has the screen open."""
    if self._asked:
      signal.signal(signal.SIGTERM, signal.SIG_DFL)
      _forget()  # this is the answer
      time.sleep(KEEP_PICTURE)
    elif self._until is not None and time.monotonic() > self._until:
      _forget()


# ---- the program that draws next

def _command(pid: int) -> str:
  if not os.path.isdir("/proc"):  # a Mac
    return subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
  try:
    with open(f"/proc/{pid}/cmdline") as f:
      return f.read()
  except OSError:
    return ""


def _left_behind() -> int | None:
  """The loading screen that is still running, if there is one."""
  try:
    with open(NOTE) as f:
      pid = int(f.read())
  except (FileNotFoundError, ValueError):
    return None
  if pid == os.getpid():
    return None  # the loading screen itself

  if "spinner.py" in _command(pid):
    return pid
  _forget()
  return None


def take_over() -> int | None:
  """Right before the first picture. Gives the process to finish."""
  try:
    pid = _left_behind()
    if pid is None:
      return None
    os.kill(pid, signal.SIGUSR1)
    until = time.monotonic() + ANSWER_WITHIN
    while os.path.exists(NOTE) and time.monotonic() < until:
      time.sleep(0.002)
    _forget()
    return pid
  except Exception:
    traceback.print_exc()
    return None


def finish(pid: int | None) -> None:
  """Right after the first picture."""
  if pid is None:
    return
  try:
    os.kill(pid, signal.SIGKILL)  # it has nothing left to clean up, and may not have answered
  except ProcessLookupError:
    pass
  except Exception:
    traceback.print_exc()
