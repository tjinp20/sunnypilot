"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Looks at the camera picture, and tells the screen which lane lines are solid, what color the cars ahead are and how cloudy it is. See
road_camera.py, which starts it.

It only reads the camera's pictures, and only talks to the screen: through its own output, never through anything that is recorded. It keeps
no picture, just a few numbers about what it saw in the last ones.
"""
import os
import pickle
import select
import time

import numpy as np
from msgq.visionipc import VisionBuf, VisionIpcClient

from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.car_colors import ColorBook, hidden, look_at
from openpilot.sunnypilot.selfdrive.ui.drive_shot import SCREEN_HEIGHT, SCREEN_WIDTH
from openpilot.sunnypilot.selfdrive.ui.lane_paint import PaintMemory, measure
from openpilot.sunnypilot.selfdrive.ui.real_sky import SkyMemory
from openpilot.sunnypilot.selfdrive.ui.road_camera import Answer, Ask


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


class Reader:
  """Everything it remembers."""

  def __init__(self):
    self._lines, self._cars, self._sky = PaintMemory(), ColorBook(), SkyMemory()

  def answer(self, frame: VisionBuf | None, ask: Ask) -> Answer | None:
    if frame is None:
      return None
    picture = np.frombuffer(frame.data, np.uint8), frame.width, frame.height, frame.stride, frame.uv_offset
    lines = measure(*picture, ask.lines) if ask.lines is not None else None
    cars = None
    if ask.cars is not None:
      places = ask.cars.places
      cars = [None if behind else look_at(*picture, ask.picture_from_road, place) for place, behind in zip(places, hidden(places), strict=True)]
    sky = self._top_of(frame) if ask.sky else None
    if frame.frame_id != ask.frame:  # the camera was faster
      return None
    return Answer(self._lines.add(ask.lines, *lines) if ask.lines is not None and lines is not None else None,
                  self._cars.add(ask.cars, cars, ask.sun) if ask.cars is not None and cars is not None else None,
                  self._sky.add(*sky, ask.sun) if sky is not None else None)

  @staticmethod
  def _top_of(frame: VisionBuf) -> tuple[np.ndarray, np.ndarray]:
    """Without the hood, the same part as the shot of the day."""
    rows = min(round(frame.width * SCREEN_HEIGHT / SCREEN_WIDTH), frame.height) // 2 * 2
    data = np.frombuffer(frame.data, np.uint8)
    y = data[:rows * frame.stride].reshape(rows, frame.stride)[:, :frame.width]
    uv = data[frame.uv_offset:frame.uv_offset + rows // 2 * frame.stride].reshape(rows // 2, frame.stride)[:, :frame.width]
    return y.copy(), uv.copy().reshape(rows // 2, frame.width // 2, 2)


def main() -> None:
  out = os.fdopen(os.dup(1), "wb")
  os.dup2(2, 1)  # whatever else is printed does not end up in between
  asks = os.fdopen(os.dup(0), "rb")
  camera, reader = Camera(), Reader()
  while True:
    camera.take()
    if select.select([asks], [], [], 0)[0]:
      try:
        ask = pickle.load(asks)  # one at a time, so there is never more in there than this
      except EOFError:  # the screen is gone, or does not need it any more
        return
      pickle.dump(reader.answer(camera.find(ask.frame), ask), out, protocol=pickle.HIGHEST_PROTOCOL)
      out.flush()


if __name__ == "__main__":
  try:
    main()
  except (BrokenPipeError, KeyboardInterrupt):
    pass
  except Exception as e:
    cloudlog.error(f"road camera reader: stopped, {type(e).__name__}")
