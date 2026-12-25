"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import tempfile
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.ui import home_picture

CAR = "HONDA_CRV_6G"


def made_up_house(**changes: Any) -> dict[str, Any]:
  """Changes to None are left out."""
  data: dict[str, Any] = {
    "picture": np.zeros((60, 80, 3), np.uint8), "lit": np.full((60, 80, 3), 200, np.uint8),
    "views": np.array([(0, 20, 70), (5, 10, 70), (0, 0, 80)], np.float32),
    "when": np.array([1.0, 2.0], np.float32), "car": np.array(CAR),
    "light_0": np.full((10, 12, 4), 255, np.uint8), "light_at_0": np.array([4, 6]),
    "light_1": np.full((8, 8, 4), 255, np.uint8), "light_at_1": np.array([40, 6]),
    "bulbs_0": np.full((3, 80, 4), 255, np.uint8), "bulbs_at_0": np.array([0, 2]),
  }
  data.update(changes)
  return {name: value for name, value in data.items() if value is not None}


class TestHomePicture(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.folder = Path(folder.name)
    patcher = mock.patch.object(home_picture, "folder", lambda: self.folder)
    patcher.start()
    self.addCleanup(patcher.stop)

  def save(self, name: str = home_picture.NIGHT, **changes: Any) -> Path:
    np.savez_compressed(self.folder / name, **made_up_house(**changes))
    return self.folder / name

  def test_none_unless_you_put_one_there(self):
    assert home_picture.find(False) is None and home_picture.find(True) is None

  def test_december_has_its_own_and_can_do_without(self):
    night = self.save()
    assert home_picture.find(True) == night
    december = self.save(home_picture.DECEMBER)
    assert home_picture.find(True) == december and home_picture.find(False) == night

  def test_reads_what_is_in_it(self):
    home = home_picture.load(self.save())
    assert home.picture.shape == home.lit.shape == (60, 80, 4) and (home.picture[..., 3] == 255).all()
    assert home.car == CAR and len(home.views) == 3
    assert [(part.at, part.when) for part in home.lights] == [((4, 6), 1.0), ((40, 6), 2.0)]
    assert len(home.bulbs) == 1

  def test_plainest_one(self):
    home = home_picture.load(self.save(car=None, light_0=None, light_1=None, bulbs_0=None, when=np.zeros(0)))
    assert home.car == "" and home.lights == [] and home.bulbs == []

  def test_nonsense_is_turned_down(self):
    for changes in ({"lit": np.zeros((50, 80, 3), np.uint8)}, {"picture": np.zeros((60, 80), np.uint8)}, {"picture": np.zeros((60, 80, 3))},
                    {"views": np.zeros((3, 3))}, {"views": np.array([(0, 0, np.nan)] * 3)}, {"lit": None}, {"car": np.array({"a": 1}, dtype=object)},
                    {"light_0": np.zeros((2000, 2000, 4), np.uint8)}):
      with self.assertRaises((ValueError, KeyError)):
        home_picture.load(self.save(**changes))
    (self.folder / home_picture.NIGHT).write_bytes(b"not a picture")
    with self.assertRaises(ValueError):
      home_picture.load(self.folder / home_picture.NIGHT)

  def test_there_is_none_in_the_software(self):
    # somebody's home has no place in a public repository
    root = Path(home_picture.__file__).parents[3]
    assert not [path for name in (home_picture.NIGHT, home_picture.DECEMBER) for path in root.rglob(name)]
