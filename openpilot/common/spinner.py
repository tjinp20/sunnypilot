import os
import subprocess
import traceback
from openpilot.common.basedir import BASEDIR


class Spinner:
  def __init__(self):
    try:
      self.spinner_proc = subprocess.Popen(["./spinner.py"],
                                           stdin=subprocess.PIPE,
                                           cwd=os.path.join(BASEDIR, "openpilot/system", "ui"),
                                           close_fds=True)
    except OSError:
      self.spinner_proc = None

  def __enter__(self):
    return self

  def update(self, spinner_text: str):
    if self.spinner_proc is not None and self.spinner_proc.stdin is not None:
      self.spinner_proc.stdin.write(spinner_text.encode('utf8') + b"\n")
      try:
        self.spinner_proc.stdin.flush()
      except BrokenPipeError:
        pass

  def update_progress(self, cur: float, total: float):
    self.update(str(round(100 * cur / total)))

  def hand_over(self):
    """sunnypilot: leaves it on the screen, and the program that draws next ends it. See hand_over.py"""
    if self.spinner_proc is None or self.spinner_proc.stdin is None or self.spinner_proc.poll() is not None:
      return
    try:
      from openpilot.system.ui.sunnypilot.lib import hand_over
      hand_over.leave(self.spinner_proc.pid)
      self.update(hand_over.LEAVE)
      self.spinner_proc = None
    except Exception:  # then it is closed as always
      traceback.print_exc()

  def close(self):
    if self.spinner_proc is not None:
      self.spinner_proc.terminate()  # lets it restore the display
      try:
        self.spinner_proc.communicate(timeout=2.)
      except subprocess.TimeoutExpired:
        self.spinner_proc.kill()
        print("WARNING: failed to stop spinner")
      self.spinner_proc = None

  def __del__(self):
    self.close()

  def __exit__(self, exc_type, exc_value, traceback):
    self.close()


if __name__ == "__main__":
  import time
  with Spinner() as s:
    s.update("Spinner text")
    time.sleep(5.0)
  print("gone")
  time.sleep(5.0)
