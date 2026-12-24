"""
Home screen mockups for the comma four (536x240).

Each variant subclasses sunnypilot's real home widget, so the status icons and
alerts pill are the real ones. The clock, car, and stats use SAMPLE data: nothing
here is wired to live values yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import as_file

import raylib_nb as rl

from openpilot.cereal import log
from openpilot.selfdrive.ui.mici.layouts.home import HOME_PADDING, NetworkIcon
from openpilot.selfdrive.ui.sunnypilot.mici.layouts.home import MiciHomeLayoutSP
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FONT_DIR, FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached

WHITE = rl.Color(255, 255, 255, 255)
SOFT_WHITE = rl.Color(255, 255, 255, 230)
GRAY = rl.Color(150, 150, 155, 255)
DIM = rl.Color(255, 255, 255, 70)
TILE_BG = rl.Color(24, 24, 27, 255)
ACCENT_BLUE = rl.Color(64, 156, 255, 255)
GREEN = rl.Color(48, 209, 88, 255)
AMBER = rl.Color(255, 159, 10, 255)

FOOTER_H = 48


@dataclass
class HomeSample:
  time: str = "6:42"
  ampm: str = "PM"
  weekday: str = "Wednesday"
  date: str = "December 23"
  greeting: str = "Good evening"
  car: str = "Honda CR-V Hybrid"
  week_miles: int = 212
  week_drives: int = 14
  storage_free: int = 62
  version: str = "2026.003.000"


_extra_fonts: dict[str, rl.Font] = {}


def extra_font(filename: str) -> rl.Font:
  """Load a font weight that ships in assets/fonts but isn't in FontWeight (e.g. Inter-Light)."""
  if filename not in _extra_fonts:
    codepoints = sorted(map(ord, gui_app.font_chars))
    with as_file(FONT_DIR) as fspath:
      font = rl.load_font_ex((fspath / filename).as_posix(), 200, codepoints, len(codepoints))
    rl.set_texture_filter(font.texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
    _extra_fonts[filename] = font
  return _extra_fonts[filename]


def text_width(font: rl.Font, text: str, size: int, spacing: float = 0.0) -> float:
  return measure_text_cached(font, text, size, spacing).x


def draw_text(font: rl.Font, text: str, x: float, y: float, size: int, color: rl.Color,
              align: str = "left", spacing: float = 0.0) -> float:
  width = text_width(font, text, size, spacing)
  if align == "center":
    x -= width / 2
  elif align == "right":
    x -= width
  rl.draw_text_ex(font, text, rl.Vector2(round(x), round(y)), size, spacing, color)
  return width


class MockHome(MiciHomeLayoutSP):
  """Shared pieces: sample data and the real footer (status icons left, alerts pill right)."""
  TITLE = ""

  def __init__(self):
    super().__init__()
    self.sample = HomeSample()

    # stills show a connected Wi-Fi icon instead of the offline one
    network_icon = next(w for w in self._status_bar_layout.widgets if isinstance(w, NetworkIcon))
    network_icon._update_state = lambda: None
    network_icon._net_type = log.DeviceState.NetworkType.wifi
    network_icon._net_strength = 4

  def _render_footer(self, center_text: str | None = None, center_font: rl.Font | None = None,
                     center_size: int = 22, center_color: rl.Color = DIM):
    self._set_chestnut_visibility()
    self._mic_icon.set_visible(ui_state.recording_audio)
    self._body_icon.set_visible(bool(ui_state.is_body))

    top = self.rect.y + self.rect.height - FOOTER_H
    self._status_bar_layout.render(rl.Rectangle(self.rect.x + HOME_PADDING, top, self.rect.width - HOME_PADDING, FOOTER_H))

    self._alerts_pill.set_position(self.rect.x + self.rect.width - self._alerts_pill.rect.width - HOME_PADDING,
                                   self.rect.y + self.rect.height - self._alerts_pill.rect.height)
    self._alerts_pill.render()

    if center_text:
      font = center_font or gui_app.font(FontWeight.ROMAN)
      line_h = measure_text_cached(font, center_text, center_size).y
      draw_text(font, center_text, self.rect.x + self.rect.width / 2, top + (FOOTER_H - line_h) / 2,
                center_size, center_color, align="center")


class HomeClock(MockHome):
  """Option 1: a calm, time-first screen. Reads like a watch face."""
  TITLE = "Clock"

  def _render(self, _):
    r, s = self.rect, self.sample
    center_x = r.x + r.width / 2

    time_font = extra_font("Inter-Light.ttf")
    time_size = 132
    time_w = text_width(time_font, s.time, time_size)
    time_x = center_x - time_w / 2
    time_y = r.y - 20
    draw_text(time_font, s.time, time_x, time_y, time_size, WHITE)

    # AM/PM hangs off the top right of the digits
    draw_text(gui_app.font(FontWeight.MEDIUM), s.ampm, time_x + time_w + 10, time_y + 22, 28, GRAY)

    draw_text(gui_app.font(FontWeight.ROMAN), f"{s.weekday}, {s.date}", center_x, r.y + 130, 30, GRAY, align="center")

    self._render_footer("sunnypilot", gui_app.font(FontWeight.AUDIOWIDE), center_size=22, center_color=DIM)


class HomeDashboard(MockHome):
  """Option 2: information first. Your car, your week, and device health at a glance."""
  TITLE = "Dashboard"

  def _render(self, _):
    r, s = self.rect, self.sample
    pad = 10
    semi = gui_app.font(FontWeight.SEMI_BOLD)
    medium = gui_app.font(FontWeight.MEDIUM)
    regular = gui_app.font(FontWeight.ROMAN)

    # header: car on the left, time on the right
    draw_text(semi, s.car, r.x + pad + 4, r.y + 2, 34, WHITE)
    draw_text(regular, f"{s.time} {s.ampm}", r.x + r.width - pad - 4, r.y + 5, 30, GRAY, align="right")

    # three tiles
    top, height, gap = r.y + 52, 130, 10
    width = (r.width - 2 * pad - 2 * gap) / 3
    tiles = [
      ("MILES", f"{s.week_miles}", "this week", None),
      ("DRIVES", f"{s.week_drives}", "this week", None),
      ("FREE SPACE", f"{s.storage_free}%", None, s.storage_free / 100),
    ]
    for i, (label, value, sub, bar) in enumerate(tiles):
      x = r.x + pad + i * (width + gap)
      rl.draw_rectangle_rounded(rl.Rectangle(x, top, width, height), 0.3, 16, TILE_BG)
      draw_text(medium, label, x + 16, top + 12, 19, GRAY, spacing=1.6)
      draw_text(semi, value, x + 15, top + 32, 58, WHITE)
      if sub is not None:
        draw_text(regular, sub, x + 16, top + 95, 22, GRAY)
      if bar is not None:
        track = rl.Rectangle(x + 16, top + 106, width - 32, 8)
        rl.draw_rectangle_rounded(track, 1.0, 8, rl.Color(255, 255, 255, 30))
        rl.draw_rectangle_rounded(rl.Rectangle(track.x, track.y, track.width * bar, track.height), 1.0, 8, ACCENT_BLUE)

    self._render_footer(s.version, regular, center_size=22, center_color=rl.Color(255, 255, 255, 90))


class HomeGreeting(MockHome):
  """Option 3: warm and personal. Greets you and says in plain words whether the car is ready."""
  TITLE = "Greeting"

  def __init__(self, needs_attention: bool = False):
    super().__init__()
    self._needs_attention = needs_attention

  def _render(self, _):
    r, s = self.rect, self.sample

    # soft warm glow, clipped to the screen so it doesn't bleed while swiping to the driving view
    rl.begin_scissor_mode(int(r.x), int(r.y), int(r.width), int(r.height))
    rl.draw_circle_gradient(rl.Vector2(r.x + r.width - 40, r.y - 30), 330, rl.Color(255, 94, 58, 120), rl.Color(255, 94, 58, 0))
    rl.draw_circle_gradient(rl.Vector2(r.x + r.width + 20, r.y + r.height + 10), 260, rl.Color(190, 60, 200, 80), rl.Color(190, 60, 200, 0))
    rl.end_scissor_mode()

    x = r.x + 16
    draw_text(gui_app.font(FontWeight.SEMI_BOLD), s.greeting, x, r.y + 6, 62, WHITE)
    draw_text(gui_app.font(FontWeight.ROMAN), s.car, x + 2, r.y + 80, 30, rl.Color(255, 255, 255, 170))

    # status chip: green when ready, amber when something needs a look
    chip_text = "1 thing needs a look" if self._needs_attention else "Ready to drive"
    dot = AMBER if self._needs_attention else GREEN
    chip_font, chip_size = gui_app.font(FontWeight.MEDIUM), 26
    chip_w = text_width(chip_font, chip_text, chip_size) + 62
    chip = rl.Rectangle(x, r.y + 128, chip_w, 46)
    rl.draw_rectangle_rounded(chip, 1.0, 16, rl.Color(255, 255, 255, 28))
    rl.draw_circle_v(rl.Vector2(chip.x + 24, chip.y + chip.height / 2), 8, dot)
    line_h = measure_text_cached(chip_font, chip_text, chip_size).y
    draw_text(chip_font, chip_text, chip.x + 44, chip.y + (chip.height - line_h) / 2, chip_size, SOFT_WHITE)

    self._render_footer()
