"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Your car from behind, for the comma four's home screen: both of them white, in simple shapes and without badges.

The pictures are worked out here instead of loaded, so there is no image file that can go missing. Shapes are in meters:
x from the middle of the car, y up from the road. Everything is mirrored.
"""
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

RGB = tuple[int, int, int]
Points = list[tuple[float, float]]

WIDE, TALL = 2.5, 2.0  # meters in the picture
BELOW = 0.08  # of those are below the road's surface

BODY, BODY_TOP = (186, 190, 199), (247, 248, 251)  # white, with the shade low on the car
RECESS, SEAM = (150, 154, 164), (128, 132, 142)
BLACK, GLASS, GLASS_TOP = (9, 9, 12), (14, 17, 24), (52, 62, 78)
RED, REFLECTOR, PLATE = (214, 22, 30), (150, 18, 24), (226, 228, 232)


def _blur(mask: np.ndarray, sigma: float) -> np.ndarray:
  reach = max(1, round(3 * sigma))
  kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
  kernel /= kernel.sum()
  for axis in (0, 1):
    padded = np.pad(mask, [(reach, reach) if i == axis else (0, 0) for i in (0, 1)])
    total = np.zeros_like(mask)
    for i, weight in enumerate(kernel):
      total += weight * (padded[i:i + mask.shape[0]] if axis == 0 else padded[:, i:i + mask.shape[1]])
    mask = total
  return mask


class Pen:
  """Paints shapes on a transparent picture."""

  def __init__(self, scale: int):
    self.scale = scale  # pixels per meter
    self.h, self.w = round(TALL * scale), round(WIDE * scale)
    self._rgb = np.zeros((self.h, self.w, 3), np.float32)
    self._alpha = np.zeros((self.h, self.w), np.float32)

  def shape(self, half: Points, tint: RGB, soft: float = 0.02, both: bool = True, shade: RGB | None = None) -> None:
    """half is the right side. both joins it with its mirror image to one shape, otherwise it is drawn once on each side. soft rounds the corners."""
    mirror = [(-x, y) for x, y in half]
    for points in ([half + mirror[::-1]] if both else [half, mirror]):
      self._fill(points, tint, soft, shade)

  def _fill(self, points: Points, tint: RGB, soft: float, shade: RGB | None) -> None:
    xs, ys = (np.array(values, np.float32) for values in zip(*points, strict=True))
    px, py = (WIDE / 2 + xs) * self.scale, (TALL - BELOW - ys) * self.scale
    margin = 3 + round(3 * soft * self.scale)
    left, right = max(0, int(px.min()) - margin), min(self.w, int(px.max()) + margin)
    top, bottom = max(0, int(py.min()) - margin), min(self.h, int(py.max()) + margin)
    cols, rows = np.arange(left, right) + 0.5, np.arange(top, bottom) + 0.5

    inside = np.zeros((len(rows), len(cols)), bool)
    for x1, y1, x2, y2 in zip(px, py, np.roll(px, -1), np.roll(py, -1), strict=True):
      if y1 != y2:
        crossed = (rows >= min(y1, y2)) & (rows < max(y1, y2))
        inside[crossed] ^= cols > (x1 + (rows[crossed] - y1) * (x2 - x1) / (y2 - y1))[:, None]
    mask = inside.astype(np.float32)
    if soft * self.scale > 0.4:
      mask = np.clip((_blur(mask, soft * self.scale) - 0.46) * 12, 0, 1)

    up = np.clip(((TALL - BELOW - rows / self.scale) - ys.min()) / max(1e-3, ys.max() - ys.min()), 0, 1)[:, None, None]
    paint = np.array(tint, np.float32) + (np.array(shade or tint, np.float32) - np.array(tint, np.float32)) * up  # lighter towards the top
    area = (slice(top, bottom), slice(left, right))
    self._rgb[area] += (paint - self._rgb[area]) * mask[..., None]  # already multiplied by alpha, so edges do not turn dark
    self._alpha[area] += (1 - self._alpha[area]) * mask

  def pixels(self) -> np.ndarray:
    """The picture as floats with the color multiplied by alpha, so it can be made smaller by averaging."""
    return np.dstack([self._rgb, self._alpha])


def paint_crv(p: Pen) -> None:
  """The 2023 CR-V: tall and upright, tail lights that climb beside the rear window."""
  p.shape([(0.58, 0.0), (0.90, 0.0), (0.90, 0.5), (0.58, 0.5)], BLACK, 0.03, both=False)  # tires
  p.shape([(0.70, 1.02), (1.05, 1.03), (1.08, 1.15), (0.98, 1.17), (0.70, 1.10)], BLACK, 0.03, both=False)  # mirrors
  p.shape([(0.0, 1.69), (0.52, 1.68), (0.69, 1.60), (0.80, 1.22), (0.91, 1.02), (0.935, 0.72), (0.92, 0.30), (0.80, 0.24), (0.0, 0.24)],
          BODY, 0.03, shade=BODY_TOP)
  p.shape([(0.55, 1.67), (0.62, 1.66), (0.62, 1.73), (0.55, 1.73)], BLACK, 0.012, both=False)  # roof rails
  p.shape([(0.0, 1.655), (0.55, 1.64), (0.60, 1.585), (0.0, 1.60)], BLACK, 0.012)  # spoiler
  p.shape([(0.0, 1.575), (0.54, 1.56), (0.625, 1.18), (0.0, 1.15)], GLASS, 0.03, shade=GLASS_TOP)
  p.shape([(0.0, 0.50), (0.90, 0.52), (0.91, 0.32), (0.78, 0.24), (0.0, 0.24)], BLACK, 0.03)  # bumper
  p.shape([(0.0, 0.345), (0.40, 0.345), (0.36, 0.28), (0.0, 0.28)], (70, 72, 78), 0.015)  # skid plate
  p.shape([(0.0, 1.04), (0.60, 1.05), (0.60, 1.02), (0.0, 1.01)], SEAM, 0.004)  # seam of the tailgate
  p.shape([(0.0, 0.90), (0.27, 0.90), (0.25, 0.71), (0.0, 0.71)], RECESS, 0.015)
  p.shape([(0.0, 0.87), (0.155, 0.87), (0.155, 0.75), (0.0, 0.75)], PLATE, 0.008)


def light_crv(p: Pen) -> None:
  p.shape([(0.655, 1.50), (0.715, 1.49), (0.80, 1.20), (0.895, 1.03), (0.905, 0.88), (0.62, 0.90), (0.615, 0.985), (0.76, 1.005), (0.70, 1.18)],
          RED, 0.012, both=False)
  p.shape([(0.70, 0.43), (0.84, 0.43), (0.84, 0.40), (0.70, 0.40)], REFLECTOR, 0.004, both=False)


def paint_corolla(p: Pen) -> None:
  """The Corolla sedan in Nightshade trim: low and wide, slim tail lights joined by a black bar, black spoiler."""
  p.shape([(0.58, 0.0), (0.86, 0.0), (0.86, 0.46), (0.58, 0.46)], BLACK, 0.03, both=False)  # tires
  p.shape([(0.60, 0.95), (0.98, 0.96), (1.00, 1.06), (0.90, 1.08), (0.60, 1.02)], BLACK, 0.03, both=False)  # mirrors
  p.shape([(0.0, 1.435), (0.40, 1.42), (0.53, 1.36), (0.70, 1.05), (0.86, 0.94), (0.89, 0.70), (0.875, 0.28), (0.76, 0.21), (0.0, 0.21)],
          BODY, 0.03, shade=BODY_TOP)
  p.shape([(0.0, 1.375), (0.40, 1.36), (0.485, 1.31), (0.62, 1.06), (0.0, 1.045)], GLASS, 0.03, shade=GLASS_TOP)
  p.shape([(0.0, 1.035), (0.66, 1.03), (0.70, 0.985), (0.0, 0.995)], BLACK, 0.01)  # spoiler
  p.shape([(0.0, 0.47), (0.52, 0.47), (0.66, 0.40), (0.86, 0.42), (0.85, 0.28), (0.74, 0.21), (0.0, 0.21)], BLACK, 0.025)  # diffuser
  p.shape([(0.40, 0.31), (0.56, 0.31), (0.55, 0.26), (0.41, 0.26)], (96, 98, 104), 0.012, both=False)  # exhausts
  p.shape([(0.0, 0.725), (0.24, 0.725), (0.22, 0.55), (0.0, 0.55)], RECESS, 0.015)
  p.shape([(0.0, 0.70), (0.155, 0.70), (0.155, 0.585), (0.0, 0.585)], PLATE, 0.008)
  p.shape([(0.0, 0.845), (0.45, 0.855), (0.45, 0.815), (0.0, 0.805)], BLACK, 0.006)  # bar between the lights


def light_corolla(p: Pen) -> None:
  p.shape([(0.40, 0.89), (0.64, 0.92), (0.855, 0.935), (0.885, 0.80), (0.87, 0.73), (0.70, 0.72), (0.69, 0.765), (0.79, 0.785), (0.78, 0.845), (0.40, 0.825)],
          RED, 0.012, both=False)
  p.shape([(0.70, 0.36), (0.82, 0.36), (0.82, 0.33), (0.70, 0.33)], REFLECTOR, 0.004, both=False)


@dataclass(frozen=True)
class CarPicture:
  body: Callable[[Pen], None]
  lights: Callable[[Pen], None]
  lamp: tuple[float, float]  # where the tail lights glow, in meters


CAR_PICTURES = {
  "HONDA_CRV_6G": CarPicture(paint_crv, light_crv, (0.80, 1.08)),
  "TOYOTA_COROLLA_TSS2": CarPicture(paint_corolla, light_corolla, (0.70, 0.84)),
}


def _smaller(pixels: np.ndarray, by: int) -> np.ndarray:
  h, w = pixels.shape[0] // by, pixels.shape[1] // by
  return pixels[:h * by, :w * by].reshape(h, by, w, by, 4).mean(axis=(1, 3))


def _rgba(pixels: np.ndarray) -> np.ndarray:
  alpha = pixels[..., 3:]
  return np.ascontiguousarray(np.rint(np.dstack([pixels[..., :3] / np.maximum(alpha, 1e-3), 255 * alpha])).clip(0, 255).astype(np.uint8))


@dataclass(frozen=True)
class Painted:
  """RGBA pictures. The lights are apart, because they stay bright when the car goes dark."""
  body: np.ndarray
  lights: np.ndarray


def paint(picture: CarPicture, scale: int) -> tuple[Painted, Painted]:
  """The car at this many pixels per meter, with smooth edges, and again at three times the size for when it is closer."""
  layers = []
  for draw in (picture.body, picture.lights):
    pen = Pen(3 * scale)
    draw(pen)
    layers.append(pen.pixels())
  return Painted(*(_rgba(_smaller(layer, 3)) for layer in layers)), Painted(*(_rgba(layer) for layer in layers))
