"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Small buttons for pages with many settings: two rows of them, so four fit on the small screen at once instead of one. They are the device's own
buttons with another look. One that is a switch lights up while it is on, and a long press still tells what it does.
"""
from collections.abc import Callable

import raylib_nb as rl

from openpilot.selfdrive.ui.mici.widgets.button import BigButton, BigToggle
from openpilot.system.ui.lib.application import gui_app, FontWeight, MousePos
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets.nav_widget import NavWidget
from openpilot.system.ui.widgets.scroller import _Scroller

TILE_WIDE, TILE_TALL = 242, 102  # px. Two next to each other, and a bit of the third, so you see that there are more
THIRD = 165  # px, for three next to each other that fill the screen
GAP, PAD, TOP = 10, 10, 18  # the top one leaves room for the bar that says you can swipe down
FULL_TALL = 2 * TILE_TALL + GAP  # px, for something that takes both rows

TITLE_SIZES, HINT_SIZES = (34, 31, 28), (26, 24, 22)
ROUND = 0.34
LAMP_ROOM = 12  # px, that a title leaves for the light of a switch
ON, ON_PRESSED, ON_RIM, LAMP = rl.Color(20, 86, 54, 255), rl.Color(28, 112, 70, 255), rl.Color(52, 168, 108, 255), rl.Color(96, 240, 160, 255)
OFF, OFF_PRESSED, OFF_RIM = rl.Color(42, 44, 52, 255), rl.Color(64, 67, 78, 255), rl.Color(66, 69, 80, 255)
LOCKED, LOCKED_RIM = rl.Color(24, 25, 30, 255), rl.Color(40, 42, 50, 255)
HINT, HINT_ON = rl.Color(176, 180, 190, 255), rl.Color(190, 230, 208, 255)


def text_width(text: str, size: int, weight: FontWeight) -> float:
  return measure_text_cached(gui_app.font(weight), text, size).x


class Tile(BigButton):
  """The look. It goes before the button it changes: class SwitchTile(Tile, BigToggle)."""
  LABEL_HORIZONTAL_PADDING = 15
  LABEL_VERTICAL_PADDING = 9

  def __init__(self, *args, wide: int = TILE_WIDE, **kwargs):
    super().__init__(*args, **kwargs)
    self.set_rect(rl.Rectangle(0, 0, wide, TILE_TALL))
    self._label.set_line_height(0.9)
    self._sub_label.set_line_height(0.9)
    self._update_label_layout()

  @property
  def lit(self) -> bool | None:
    """Whether it is on, None when it is not a switch."""
    return self._checked if isinstance(self, BigToggle) else None

  def _load_images(self):
    pass  # it is drawn

  def _title_width_hint(self) -> int:
    return self._subtitle_width_hint() - (LAMP_ROOM if isinstance(self, BigToggle) else 0)

  def _update_label_layout(self):
    """As large as it can be with all of it to read: a title of one or two lines, and the hint below it, on one line if it can be."""
    super()._update_label_layout()
    title_room, hint_room = self._title_width_hint(), self._subtitle_width_hint()
    room = self._rect.height - 2 * self.LABEL_VERTICAL_PADDING
    fits = [size for size in HINT_SIZES if text_width(self.value, size, FontWeight.ROMAN) <= hint_room]
    hints = fits or (HINT_SIZES if self._rect.height > TILE_TALL else HINT_SIZES[-1:])
    for title in TITLE_SIZES:
      self._label.set_font_size(title)
      if max((text_width(word, title, FontWeight.BOLD) for word in self.text.split()), default=0) > title_room:
        continue
      for hint in hints:
        self._sub_label.set_font_size(hint)
        tall = self._label.get_content_height(title_room) + (self._sub_label.get_content_height(hint_room) if self.value else 0)
        if tall <= room:
          return

  def _draw_content(self, btn_y: float):
    self._sub_label.set_text_color(rl.Color(130, 134, 144, 255) if not self.enabled else HINT_ON if self.lit else HINT)
    BigButton._draw_content(self, btn_y)

  def _render(self, _):
    scale = self._scale_filter.update(1.03 if self.is_pressed or self._grow_animation_until is not None else 1.0)
    if self._grow_animation_until is not None and rl.get_time() >= self._grow_animation_until:
      self._grow_animation_until = None
    wide, tall = self._rect.width * scale, self._rect.height * scale
    place = rl.Rectangle(self._rect.x - (wide - self._rect.width) / 2, self._rect.y - (tall - self._rect.height) / 2, wide, tall)
    if isinstance(self, InfoTile):
      fill, rim = rl.BLACK, LOCKED_RIM
    elif not self.enabled:
      fill, rim = LOCKED, LOCKED_RIM
    elif self.lit:
      fill, rim = ON_PRESSED if self.is_pressed else ON, ON_RIM
    else:
      fill, rim = OFF_PRESSED if self.is_pressed else OFF, OFF_RIM
    corner = ROUND * TILE_TALL / self._rect.height  # as round as the others
    rl.draw_rectangle_rounded(place, corner, 8, fill)
    rl.draw_rectangle_rounded_lines_ex(rl.Rectangle(place.x + 1, place.y + 1, place.width - 2, place.height - 2), corner, 8, 2, rim)
    if self.lit is not None:
      lamp = rl.Vector2(place.x + place.width - 17, place.y + 17)
      rl.draw_circle_v(lamp, 6, LAMP if self.lit and self.enabled else rl.Color(92, 96, 108, 255))
      if not self.lit:
        rl.draw_circle_v(lamp, 3.5, fill)
    self._draw_content(place.y)


class SwitchTile(Tile, BigToggle):
  """Flips when you tap it."""


class TapTile(Tile, BigToggle):
  """A switch that asks before it flips: the page decides what a tap does."""

  def __init__(self, title: str, hint: str, on_tap: Callable[[], None], description: str = "", wide: int = TILE_WIDE):
    super().__init__(title, hint, description=description, wide=wide)
    self._on_tap = on_tap

  def _handle_mouse_release(self, mouse_pos: MousePos):
    super(BigToggle, self)._handle_mouse_release(mouse_pos)  # the tap itself. BigToggle would flip it right away
    self._on_tap()


class ValueTile(Tile):
  """A title with the current value under it. A tap opens something."""

  def __init__(self, title: str, value: str, on_tap: Callable[[], None], description: str = "", wide: int = TILE_WIDE):
    super().__init__(title, value, description=description, wide=wide)
    self.set_click_callback(on_tap)


class InfoTile(Tile):
  """Something to read, over both rows. It takes no taps."""

  def __init__(self, title: str, line: str):
    super().__init__(title, line)
    self.set_rect(rl.Rectangle(0, 0, TILE_WIDE, FULL_TALL))
    self.set_info(title, line)
    self.set_touch_valid_callback(lambda: False)

  def set_info(self, title: str, line: str):
    if (title, line) != (self.text, self.value):
      self.set_text(title)
      self.set_value(line)


class TileScroller(_Scroller):
  """Two rows, filled from the top down and then to the right. Something higher than a tile takes both."""

  def __init__(self):
    super().__init__([], spacing=GAP, pad=PAD)

  def _layout(self):
    self._visible_items = [item for item in self._items if item.is_visible]
    columns: list[list] = []
    for item in self._visible_items:
      if columns and len(columns[-1]) == 1 and max(item.rect.height, columns[-1][0].rect.height) <= TILE_TALL:
        columns[-1].append(item)
      else:
        columns.append([item])
    widths = [max(item.rect.width for item in column) for column in columns]
    self._content_size = sum(widths) + self._spacing * (len(columns) - 1) + 2 * self._pad
    self._scroll_offset = self._get_scroll(self._visible_items, self._content_size)

    x = self._rect.x + self._pad + self._scroll_offset
    for column, wide in zip(columns, widths, strict=True):
      y = self._rect.y + TOP
      for item in column:
        item.set_position(x, y)
        item.set_parent_rect(self._rect)
        y += item.rect.height + self._spacing
      x += wide + self._spacing


class TilePage(NavWidget):
  """A page of them. Swipe down to go back, as on all the others."""

  def __init__(self):
    super().__init__()
    self._scroller = self._child(TileScroller())
    self._scroller.set_enabled(lambda: self.enabled and not self.is_dismissing)

  def set_touch_valid_callback(self, touch_callback: Callable[[], bool]) -> None:
    super().set_touch_valid_callback(touch_callback)
    self._scroller.set_touch_valid_callback(touch_callback)

  def _render(self, _, /):
    self._scroller.render(self._rect)
