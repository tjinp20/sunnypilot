"""
Driving screen mockups for the comma four (536x240).

Each screen subclasses sunnypilot's real driving view, so the lane lines, path, steering
bar, confidence dot, driver monitoring icon, and side panel icons are the real widgets
reading sample messages. Only the layout and the extra readouts are new. Alerts and
driver monitoring are left exactly as they are.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.mici.onroad.augmented_road_view import DEFAULT_DEVICE_CAMERA, AugmentedRoadView
from openpilot.selfdrive.ui.mici.onroad.hud_renderer import _draw_text as hud_text  # white text with the stock soft shadow
from openpilot.system.ui.lib.application import FontWeight, gui_app

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "home"))
from variants import draw_text, text_width

import scene

WHITE = rl.Color(255, 255, 255, 255)
SOFT = rl.Color(255, 255, 255, 166)
DIM = rl.Color(255, 255, 255, 90)
GREEN = rl.Color(0, 255, 64, 255)  # the stock engaged green
GLASS = rl.Color(10, 10, 12, 205)
GLASS_EDGE = rl.Color(255, 255, 255, 38)


def make_texture(rgba: np.ndarray, width: int, height: int) -> rl.Texture:
  """A texture from pixels painted at the screen's real resolution, drawn at its logical size."""
  h, w = rgba.shape[:2]
  texture = rl.load_texture_from_image(rl.Image(None, w, h, 1, rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8))
  rl.update_texture(texture, np.ascontiguousarray(rgba))
  rl.set_texture_filter(texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
  texture.width, texture.height = width, height
  return texture


def scissor(rect: rl.Rectangle) -> None:
  rl.begin_scissor_mode(int(rect.x), int(rect.y), int(rect.width), int(rect.height))


class RoadView(AugmentedRoadView):
  """Today's driving screen, with a painted road where the live camera would be."""
  paint = staticmethod(scene.paint_road)

  def __init__(self, drive: scene.Drive):
    super().__init__(bookmark_callback=lambda: None)
    self.drive = drive
    self._backdrop: rl.Texture | None = None
    self._backdrop_key: tuple | None = None
    self._display = gui_app.font(FontWeight.DISPLAY)
    self._bold = gui_app.font(FontWeight.BOLD)
    self._semi = gui_app.font(FontWeight.SEMI_BOLD)
    self._medium = gui_app.font(FontWeight.MEDIUM)

  # the base camera view calls this whenever it has no frame, which on the Mac is always
  def _draw_placeholder(self, rect: rl.Rectangle) -> None:
    self._calc_frame_matrix(rect)  # also hands the projection to the path renderer
    transform = self._model_renderer._car_space_transform
    w, h = round(rect.width), round(rect.height)
    key = (w, h, transform.tobytes())
    if key != self._backdrop_key:
      if self._backdrop is not None:
        rl.unload_texture(self._backdrop)
      k = rl.cpu.screen().shape[1] // gui_app.width
      self._backdrop = make_texture(self.paint(transform, w, h, self.drive, k), w, h)
      self._backdrop_key = key
    rl.draw_texture_pro(self._backdrop, rl.Rectangle(0, 0, w, h), rl.Rectangle(rect.x, rect.y, w, h), rl.Vector2(0, 0), 0.0, rl.WHITE)

  def _camera(self, content: rl.Rectangle, hud: rl.Rectangle | None = None, fade: bool = True) -> None:
    """The stock camera stack inside any rectangle: road, lane lines and path, steering bar, confidence dot."""
    hud = hud or content
    self._content_rect = content
    self._update_calibration()  # also picks the comma four's camera, as the stock screen does
    scissor(content)
    self._draw_placeholder(content)
    self._model_renderer.render(content)
    if fade:
      tex = self._fade_texture
      rl.draw_texture_pro(tex, rl.Rectangle(0, 0, tex.width, tex.height), content, rl.Vector2(0, 0), 0.0, rl.WHITE)
    self._hud_renderer.set_can_draw_top_icons(False)  # these layouts show the set speed themselves
    self._hud_renderer.set_torque_bar_hidden(False)
    self._hud_renderer.set_wheel_critical_icon(False)
    self._hud_renderer.render(hud)
    self._confidence_ball.set_hidden(False)
    self._confidence_ball.render(hud)
    rl.draw_rectangle_rounded_lines_ex(content, 0.2 * 1.02, 10, 50, rl.BLACK)
    rl.end_scissor_mode()

  @property
  def speed(self) -> str:
    return str(round(self.drive.speed_mph))

  @property
  def set_speed(self) -> str:
    return str(round(self.drive.set_speed_mph))


class DriveToday(RoadView):
  """Unchanged: exactly what sunnypilot draws today."""


class DriveSpeed(RoadView):
  """Option 1. Today's layout, plus your speed and the set speed, always on."""

  def _render(self, rect: rl.Rectangle) -> None:
    super()._render(rect)
    c = self._content_rect
    scissor(c)
    # the slot where the set speed flashes today now always shows your speed
    hud_text(self._display, self.speed, rl.Vector2(c.x + 17, c.y - 2), 100, 1.0, c)
    number_w = text_width(self._display, self.speed, 100)
    hud_text(self._semi, "mph", rl.Vector2(c.x + 17 + number_w + 8, c.y + 62), 30, 0.75, c)
    hud_text(self._semi, "MAX", rl.Vector2(c.x + 21, c.y + 100), 30, 0.75, c)
    max_w = text_width(self._semi, "MAX", 30)
    hud_text(self._bold, self.set_speed, rl.Vector2(c.x + 21 + max_w + 10, c.y + 96), 36, 1.0, c)
    rl.end_scissor_mode()


class DriveNight(RoadView):
  """Option 2. No camera: only the lane, the path, and the car ahead, on a black OLED background."""
  paint = staticmethod(scene.paint_night)
  COLUMN = 168
  ZOOM = 0.6  # wider than the camera view, since there is no camera picture to match
  HORIZON = 0.34  # of the height

  def __init__(self, drive: scene.Drive):
    super().__init__(drive)
    self._view_key: tuple | None = None

  def _calc_frame_matrix(self, rect: rl.Rectangle) -> np.ndarray:
    camera = (self.device_camera or DEFAULT_DEVICE_CAMERA).narrow_road
    key = (camera.width, round(rect.width), round(rect.height), self.view_from_calib.tobytes())
    if key != self._view_key:
      self._view_key = key
      cx, cy = camera.intrinsics[0, 2], camera.intrinsics[1, 2]
      view = np.array([[self.ZOOM, 0.0, rect.width / 2 - cx * self.ZOOM],
                       [0.0, self.ZOOM, rect.height * self.HORIZON - cy * self.ZOOM],
                       [0.0, 0.0, 1.0]])
      self._model_renderer.set_transform(view @ camera.intrinsics @ self.view_from_calib)
    return np.eye(3)

  def _render(self, rect: rl.Rectangle) -> None:
    rl.draw_rectangle_rec(rect, rl.BLACK)
    road = rl.Rectangle(rect.x + self.COLUMN, rect.y, rect.width - self.COLUMN, rect.height)
    self._camera(road, fade=False)
    # soften the seam between the readout column and the road
    rl.draw_rectangle_gradient_h(int(road.x), int(road.y), 70, int(road.height), rl.BLACK, rl.Color(0, 0, 0, 0))

    column = rl.Rectangle(rect.x, rect.y, self.COLUMN, rect.height)
    cx = column.x + column.width / 2 + 4
    draw_text(self._display, self.speed, cx, column.y - 2, 104, WHITE, align="center")
    draw_text(self._semi, "mph", cx, column.y + 100, 22, SOFT, align="center")

    # set speed, with the engaged green as the only color on screen
    label_w = text_width(self._semi, "MAX", 24)
    value_w = text_width(self._bold, self.set_speed, 32)
    x = cx - (label_w + 10 + value_w) / 2
    draw_text(self._semi, "MAX", x, column.y + 135, 24, DIM)
    draw_text(self._bold, self.set_speed, x + label_w + 10, column.y + 129, 32, GREEN)

    # driver monitoring stays, small, in the corner
    self._driver_state_renderer.set_should_draw(True)
    self._driver_state_renderer.set_dimmed(0.0)
    self._driver_state_renderer.set_show_under_alerts(True)
    size = self._driver_state_renderer.rect.width
    self._driver_state_renderer.set_position(column.x + 12, column.y + column.height - size - 2)
    self._driver_state_renderer.render()
    self._hud_renderer.render_steering_wheel(rl.Rectangle(column.x + column.width - 70, column.y, 64, column.height))


class DriveStrip(RoadView):
  """Option 3. Full width camera and one strip that says what sunnypilot is controlling in this car."""
  STRIP_H = 54
  INSET = 6

  def __init__(self, drive: scene.Drive):
    super().__init__(drive)
    self._wheel = gui_app.texture("icons_mici/wheel.png", 30, 30)
    self._dial = gui_app.texture("icons_mici/longitudinal/speed_dial.png", 35, 30, keep_aspect_ratio=False)

  def _control_item(self, x_right: float, y_mid: float, icon: rl.Texture, label: str, active: bool) -> float:
    """Icon and word, right aligned. Green when sunnypilot does it, gray when the car does."""
    color = GREEN if active else rl.Color(170, 170, 176, 255)
    label_w = text_width(self._semi, label, 23)
    x = x_right - label_w
    draw_text(self._semi, label, x, y_mid - 14, 23, WHITE if active else color)
    x -= icon.width + 8
    rl.draw_texture_ex(icon, rl.Vector2(x, y_mid - icon.height / 2), 0.0, 1.0, color)
    return x

  def _render(self, rect: rl.Rectangle) -> None:
    strip = rl.Rectangle(rect.x + self.INSET, rect.y + rect.height - self.STRIP_H - self.INSET, rect.width - 2 * self.INSET, self.STRIP_H)
    above = rl.Rectangle(rect.x, rect.y, rect.width, strip.y - rect.y + 4)
    self._camera(rect, hud=above)

    # driver monitoring floats on the camera, where the stock UI puts it when navigation is showing
    self._driver_state_renderer.set_should_draw(True)
    self._driver_state_renderer.set_dimmed(0.0)
    self._driver_state_renderer.set_show_under_alerts(True)
    size = self._driver_state_renderer.rect.width
    self._driver_state_renderer.set_position(rect.x + 46 - size / 2, rect.y + 36 - size / 2)
    self._driver_state_renderer.render()

    rl.draw_rectangle_rounded(strip, 1.0, 16, GLASS)
    rl.draw_rectangle_rounded_lines_ex(strip, 1.0, 16, 1.5, GLASS_EDGE)
    mid = strip.y + strip.height / 2

    x = strip.x + 24
    x += draw_text(self._bold, self.speed, x, mid - 25, 42, WHITE) + 15
    rl.draw_rectangle(int(x), int(mid - 14), 2, 28, rl.Color(255, 255, 255, 40))
    x += 15
    x += draw_text(self._semi, "MAX", x, mid - 6, 22, SOFT) + 8
    left_end = x + draw_text(self._bold, self.set_speed, x, mid - 19, 32, WHITE)

    drive = self.drive
    # the word names who has it: "Speed" when sunnypilot does, the car's brand when its own cruise does
    speed_label = "Speed" if drive.sp_controls_speed else drive.cruise_brand
    x = self._control_item(strip.x + strip.width - 24, mid, self._dial, speed_label, drive.sp_controls_speed)
    x = self._control_item(x - 18, mid, self._wheel, "Steering", True)
    if x < left_end + 10:
      print(f"WARNING strip overlap: left ends {left_end:.0f}, right starts {x:.0f}")


SCREENS = {
  # name: (class, drive, status strip on)
  # the design mockups, drawn over the stock layout
  "today": (DriveToday, scene.COROLLA, False),
  "today-crv": (DriveToday, scene.CRV, False),
  "speed": (DriveSpeed, scene.COROLLA, False),
  "night": (DriveNight, scene.COROLLA, False),
  "strip": (DriveStrip, scene.COROLLA, False),
  "strip-crv": (DriveStrip, scene.CRV, False),
  # the status strip as built: the real driving screen, in the states that change it
  "real": (RoadView, scene.COROLLA, True),
  "real-crv": (RoadView, scene.CRV, True),
  "real-disengaged": (RoadView, scene.DISENGAGED, True),
  "real-overriding": (RoadView, scene.OVERRIDING, True),
  "real-crv-steering-only": (RoadView, scene.CRV_STEERING_ONLY, True),
  "real-alert": (RoadView, scene.ALERT, True),
  "real-lane-change": (RoadView, scene.LANE_CHANGE, True),
  "real-navigation": (RoadView, scene.NAVIGATION, True),
  "real-metric": (RoadView, scene.METRIC, True),
}
