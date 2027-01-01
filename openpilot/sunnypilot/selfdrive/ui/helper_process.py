"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Runs a small program next to the screen, for what takes too long to do while drawing, and hears what it says.

It is not one of the manager's processes on purpose: when one of those stops, sunnypilot can not be turned on, and these are only for the
picture. If one stops, the screen looks as it does without it.
"""
import pickle
import subprocess
import sys
import threading
from typing import Any

from openpilot.common.basedir import BASEDIR
from openpilot.common.hardware import COMMA_HARDWARE
from openpilot.common.swaglog import cloudlog


def command_for(module: str) -> list[str]:
  """On the slow cores, behind everything else that runs there."""
  return [*(["taskset", "-c", "0-3", "nice", "-n", "10"] if COMMA_HARDWARE else []), sys.executable, "-m", module]


class HelperProcess:
  """The other program, from its start to its end."""
  NAME = "helper"
  LOSS = "the screen goes on without it"

  def __init__(self, command: list[str]):
    self._process: subprocess.Popen | None = None
    self._over = False
    threading.Thread(target=self._listen, args=(command,), daemon=True).start()

  def hear(self, news: Any) -> None:
    """Something it said. This is not on the thread that draws."""
    raise NotImplementedError

  def forget(self) -> None:
    """It has stopped."""
    raise NotImplementedError

  def send(self, data: bytes) -> bool:
    """Returns whether it got through. Never send more than it has answered: the pipe is small, and the screen would have to wait."""
    if self._process is None or self._process.stdin is None:
      return False
    try:
      self._process.stdin.write(data)
      self._process.stdin.flush()
    except (OSError, ValueError):  # it has stopped
      return False
    return True

  def stop(self) -> None:
    """It stops when nobody talks to it any more, so it does too when the screen itself stops."""
    self._over = True
    if self._process is not None and self._process.stdin is not None:
      try:
        self._process.stdin.close()
      except OSError:
        pass

  def _listen(self, command: list[str]) -> None:
    reason = "it stopped"
    try:
      with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=BASEDIR) as process:
        assert process.stdout is not None
        self._process = process
        while not self._over:
          self.hear(pickle.load(process.stdout))
    except EOFError:
      pass
    except Exception as e:
      reason = type(e).__name__
    self.forget()
    if not self._over:
      cloudlog.warning(f"{self.NAME}: {self.LOSS}, {reason}")
