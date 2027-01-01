"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Looks at the lane lines on the camera picture, and tells the screen which are solid. See lane_lines.py, which starts it.

It only reads the camera's pictures, and only talks to the screen: through its own output, never through anything that is recorded. It keeps
no picture, just how bright the road was where the lines are.
"""
import os
import pickle
import select
import time

import numpy as np
from msgq.visionipc import VisionBuf, VisionIpcClient

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.lane_paint import Look, Paint, PaintMemory, measure


class Camera:
  """The last frames. The camera writes over them again after a while, all but their number."""

  def __init__(self):
    self._client = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_NARROW_ROAD, False)
    self._frames: dict[int, VisionBuf] = {}  # by their place in the camera's memory

  def take(self) -> None:
    """Waits for the next one, but not for long."""
    if not self._client.is_connected():
      self._frames.clear()  # they are gone once it connects again
      if not self._client.connect(False):
        time.sleep(0.1)
        return
    wait = 50
    while (frame := self._client.recv(timeout_ms=wait)) is not None:
      self._frames[frame.idx] = frame
      wait = 0

  def find(self, number: int) -> VisionBuf | None:
    return next((frame for frame in self._frames.values() if frame.frame_id == number), None)


def answer(camera: Camera, memory: PaintMemory, look: Look) -> Paint | None:
  frame = camera.find(look.frame)
  if frame is None:
    return None
  seen = measure(np.frombuffer(frame.data, np.uint8), frame.width, frame.height, frame.stride, frame.uv_offset, look)
  if frame.frame_id != look.frame:  # the camera was faster
    return None
  return memory.add(look, *seen)


def main() -> None:
  out = os.fdopen(os.dup(1), "wb")
  os.dup2(2, 1)  # whatever else is printed does not end up in between
  asks = os.fdopen(os.dup(0), "rb")
  camera, memory = Camera(), PaintMemory()
  while True:
    camera.take()
    if select.select([asks], [], [], 0)[0]:
      try:
        look = pickle.load(asks)  # one at a time, so there is never more in there than this
      except EOFError:  # the screen is gone, or does not need it any more
        return
      pickle.dump(answer(camera, memory, look), out, protocol=pickle.HIGHEST_PROTOCOL)
      out.flush()


if __name__ == "__main__":
  try:
    main()
  except (BrokenPipeError, KeyboardInterrupt):
    pass
  except Exception as e:
    cloudlog.error(f"lane reader: stopped, {type(e).__name__}")
