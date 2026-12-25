"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A picture of your own house for the welcome home, instead of the drawn one.

There is none here and there should not be: a picture of somebody's home belongs on their device only. It is one file, made
somewhere else and copied to FOLDER. That is outside of the software, so an update leaves it alone, and outside of the folders
that are uploaded. In it are numpy arrays, all of them optional but the first four:

  picture        the house at night with its lights off, height x width x RGB
  lit            the same with all of its lights on
  views          x, y and width in pixels of the picture: where it starts when you come in the car of the picture, where it
                 starts in another car, and where it ends
  when           seconds until each light comes on
  car            the platform of the car in the picture
  light_0...     what each light changes, as a part of the picture in RGBA with everything before it on as well
  light_at_0...  where that part goes, x and y
  bulbs_0...     colored lights in the same way. They take turns being bright
"""
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from openpilot.common.hardware import PC
from openpilot.common.hardware.hw import Paths

NIGHT, DECEMBER = "night.npz", "december.npz"
MOST_PIXELS = 1200 * 900
MOST_LIGHTS = 12


def folder() -> Path:
  return Path(Paths.comma_home()) / "home_picture" if PC else Path("/data/home_picture")


def find(december: bool) -> Path | None:
  """The file to show, None when there is no picture of the house."""
  for name in (DECEMBER, NIGHT) if december else (NIGHT,):
    if (path := folder() / name).is_file():
      return path
  return None


@dataclass
class Part:
  pixels: np.ndarray
  at: tuple[float, float]
  when: float = 0.0


@dataclass
class HomePicture:
  picture: np.ndarray
  lit: np.ndarray
  views: list[tuple[float, float, float]]
  car: str = ""
  lights: list[Part] = field(default_factory=list)
  bulbs: list[Part] = field(default_factory=list)


def _pixels(data: np.ndarray) -> np.ndarray:
  if data.dtype != np.uint8 or data.ndim != 3 or data.shape[2] not in (3, 4) or not 0 < data.shape[0] * data.shape[1] <= MOST_PIXELS:
    raise ValueError("not a picture")
  if data.shape[2] == 4:
    return data
  return np.dstack([data, np.full(data.shape[:2], 255, np.uint8)])


def load(path: Path) -> HomePicture:
  """Raises when there is anything wrong with it."""
  with np.load(path, allow_pickle=False) as data:
    names = set(data.files)
    picture, lit = _pixels(data["picture"]), _pixels(data["lit"])
    views = [(float(x), float(y), float(w)) for x, y, w in data["views"]]
    when = [float(t) for t in data["when"]]
    if picture.shape != lit.shape or len(views) != 3 or min(w for _, _, w in views) < 1 or not np.isfinite(views).all() or not np.isfinite(when).all():
      raise ValueError("pictures and views do not fit together")

    def parts(name: str) -> list[Part]:
      out = []
      for i in range(MOST_LIGHTS):
        if f"{name}_{i}" in names:
          x, y = data[f"{name}_at_{i}"]
          out.append(Part(_pixels(data[f"{name}_{i}"]), (float(x), float(y)), when[i] if i < len(when) else 0.0))
      return out

    return HomePicture(picture, lit, views, str(data["car"]) if "car" in names else "", parts("light"), parts("bulbs"))
