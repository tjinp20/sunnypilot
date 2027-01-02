"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace
from typing import Any
from unittest import mock

import raylib_nb as rl

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.mici.layouts import tiles
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.tiles import FULL_TALL, GAP, PAD, THIRD, TILE_TALL, TILE_WIDE, TileScroller

SCREEN = rl.Rectangle(0, 0, 536, 240)


class Item:
  def __init__(self, wide: int = TILE_WIDE, tall: int = TILE_TALL, shown: bool = True):
    self.rect, self.is_visible = rl.Rectangle(0, 0, wide, tall), shown

  def set_position(self, x: float, y: float) -> None:
    self.rect.x, self.rect.y = x, y

  def set_parent_rect(self, rect: rl.Rectangle) -> None:
    pass


class TestTiles(OpenpilotTestCase):
  def lay(self, *items: Item, moved: float = 0.0) -> Any:
    scroller: Any = object.__new__(TileScroller)
    scroller._items, scroller._spacing, scroller._pad, scroller._rect = list(items), GAP, PAD, SCREEN
    scroller._get_scroll = lambda visible, size: moved
    scroller._layout()
    return scroller

  def test_six_tiles_fill_the_screen_and_no_more(self):
    items = [Item(THIRD) for _ in range(6)]
    assert self.lay(*items)._content_size <= SCREEN.width
    for i, one in enumerate(items):
      assert one.rect.x >= 0 and one.rect.x + one.rect.width <= SCREEN.width and one.rect.y >= 14 and one.rect.y + one.rect.height <= SCREEN.height
      assert not any(rl.check_collision_recs(one.rect, other.rect) for other in items[:i])
    assert [item.rect.y for item in items[:2]] == [item.rect.y for item in items[2:4]] and items[0].rect.x == items[1].rect.x < items[2].rect.x

  def test_hidden_and_large_ones(self):
    large, hidden, first, second, last = Item(tall=FULL_TALL), Item(shown=False), Item(), Item(), Item()
    scroller = self.lay(large, hidden, first, second, last, moved=-30.0)
    assert hidden not in scroller._visible_items
    assert large.rect.x == PAD - 30 and first.rect.x == second.rect.x == large.rect.x + TILE_WIDE + GAP and last.rect.x == first.rect.x + TILE_WIDE + GAP
    assert large.rect.y == first.rect.y and second.rect.y + TILE_TALL == large.rect.y + FULL_TALL
    assert scroller._content_size == 3 * TILE_WIDE + 2 * GAP + 2 * PAD
    assert self.lay(Item(shown=False))._visible_items == []

  def test_a_tap_asks_first_and_a_switch_flips(self):
    tap: Any = object.__new__(tiles.TapTile)
    tap._on_tap, tap._checked, tap._click_callback = mock.Mock(), False, None
    with mock.patch.object(tiles.BigButton, "_handle_mouse_release"):
      tap._handle_mouse_release(SimpleNamespace(x=0, y=0))
      assert tap._on_tap.call_count == 1 and not tap._checked and tap.lit is False
      switch: Any = object.__new__(tiles.SwitchTile)
      switch._checked, switch._toggle_callback = False, mock.Mock()
      switch._handle_mouse_release(SimpleNamespace(x=0, y=0))
      switch._toggle_callback.assert_called_once_with(True)
      assert switch.lit is True
    assert object.__new__(tiles.ValueTile).lit is None

