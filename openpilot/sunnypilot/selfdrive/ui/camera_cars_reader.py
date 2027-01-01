"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Listens for the cars that the car's own camera follows, next to the screen, see camera_cars.py.

It only listens: it never sends anything to the car, and only talks to the screen, through its own output.
"""
import os
import pickle
import select

from openpilot.cereal import messaging
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot.selfdrive.ui.camera_cars import WIRE, Rounds

LISTEN_EVERY = 0.03  # seconds. The list comes 15 times a second, and a few words at once take less work than each by itself


def main() -> None:
  out = os.fdopen(os.dup(1), "wb")
  os.dup2(2, 1)  # whatever else is printed does not end up in between
  rounds, wires = Rounds(), messaging.sub_sock("can")
  while not select.select([0], [], [], LISTEN_EVERY)[0]:  # the screen never says anything, so this is its end
    news = None
    for word in messaging.drain_sock(wires):
      for message in word.can:
        if message.src == WIRE:
          seen = rounds.add(message.address, message.dat)
          news = news if seen is None else seen
    if news is not None:
      pickle.dump(news, out, protocol=pickle.HIGHEST_PROTOCOL)
      out.flush()


if __name__ == "__main__":
  try:
    main()
  except (BrokenPipeError, KeyboardInterrupt):
    pass
  except Exception as e:
    cloudlog.error(f"camera cars reader: stopped, {type(e).__name__}")
