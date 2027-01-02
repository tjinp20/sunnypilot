"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The other cars on the drawn road. They all have the same shape: nobody knows what is ahead of you, only that something is. Their color is
known by day, see car_colors.py. Until it is, they are gray.
"""
from openpilot.sunnypilot.selfdrive.ui import car_colors
from openpilot.sunnypilot.selfdrive.ui.car_pictures import (BLACK, CLEAR, GLASS, LENS, PLATE, RED, RED_TOP, RGB, RUBBER, SHADE, SHINE, TRIM, TRIM_TOP,
                                                            CarPicture, Pen)

PLAIN = (98, 105, 120), (172, 179, 192)  # low on the car and at its top
BODIES: dict[str, tuple[RGB, RGB]] = {
  car_colors.WHITE: ((196, 200, 210), (250, 251, 253)),
  car_colors.SILVER: ((136, 142, 154), (206, 211, 220)),
  car_colors.GRAY: ((72, 77, 88), (132, 138, 150)),
  car_colors.BLACK: ((20, 22, 27), (66, 71, 82)),
  car_colors.RED: ((138, 16, 24), (222, 48, 50)),
  car_colors.ORANGE: ((186, 76, 14), (248, 136, 48)),
  car_colors.YELLOW: ((196, 138, 16), (252, 206, 62)),
  car_colors.GREEN: ((24, 66, 48), (66, 122, 92)),
  car_colors.BLUE: ((22, 52, 118), (62, 112, 200)),
}


def toned(tint: RGB, towards: RGB, share: float) -> RGB:
  red, green, blue = (round(a + (b - a) * share) for a, b in zip(tint, towards, strict=True))
  return red, green, blue


def paint_other(p: Pen, body: tuple[RGB, RGB] = PLAIN, shade: RGB = (52, 57, 70), low: RGB = SHADE, shine: RGB = SHINE, seam: RGB = (62, 67, 80)) -> None:
  p.shape([(0.62, 0.32), (0.62, 0.03), (0.65, 0.0), (0.86, 0.0), (0.885, 0.04), (0.90, 0.34)], RUBBER, 0.015, both=False, shade=BLACK)
  p.shape([(0.0, 0.26), (0.52, 0.26), (0.46, 0.15), (0.0, 0.15)], BLACK, 0.02)
  p.shape([(0.64, 1.08), (0.64, 1.16), (0.78, 1.165), (0.83, 1.14), (0.835, 1.095), (0.81, 1.07)], TRIM, 0.012, both=False, shade=TRIM_TOP)
  p.shape([(0.0, 1.50), (0.28, 1.494), (0.45, 1.470), (0.54, 1.420), (0.63, 1.320), (0.72, 1.160), (0.79, 1.040), (0.85, 0.960), (0.89, 0.820),
           (0.915, 0.660), (0.910, 0.480), (0.89, 0.24), (0.74, 0.20), (0.0, 0.20)], body[0], 0.014, shade=body[1])
  p.light(0.96, 0.56, 0.36, 0.60, shade, 0.55)
  p.light(0.0, 1.045, 0.74, 0.050, shine, 0.45)
  p.light(0.0, 0.560, 0.80, 0.060, low, 0.45)
  p.light(0.0, 0.500, 0.80, 0.045, shine, 0.35)
  p.line([(0.66, 0.80), (0.63, 0.66), (0.56, 0.585), (0.0, 0.575)], seam, 0.012, 0.8)
  p.shape([(0.0, 0.40), (0.66, 0.40), (0.75, 0.33), (0.79, 0.20), (0.0, 0.20)], TRIM, 0.012, shade=TRIM_TOP)
  p.shape([(0.0, 1.405), (0.46, 1.395), (0.525, 1.350), (0.61, 1.225), (0.675, 1.105), (0.0, 1.090)], BLACK, 0.012)
  p.shape([(0.0, 1.375), (0.43, 1.366), (0.475, 1.330), (0.555, 1.160), (0.52, 1.125), (0.0, 1.115)], GLASS, 0.020, shade=(96, 110, 130))
  p.shape([(0.54, 0.975), (0.82, 0.985), (0.875, 0.845), (0.84, 0.790), (0.54, 0.800)], LENS, 0.010, both=False)
  p.shape([(0.555, 0.862), (0.70, 0.862), (0.70, 0.815), (0.555, 0.815)], CLEAR, 0.006, both=False)
  p.shape([(0.0, 0.800), (0.155, 0.800), (0.155, 0.650), (0.0, 0.650)], PLATE, 0.008)


def light_other(p: Pen) -> None:
  p.shape([(0.552, 0.960), (0.812, 0.972), (0.862, 0.846), (0.836, 0.804), (0.716, 0.806), (0.716, 0.876), (0.552, 0.876)], RED, 0.008, both=False,
          shade=RED_TOP)


def in_color(body: tuple[RGB, RGB]) -> CarPicture:
  """The same car with another paint. Its shade and its shine are of that color too."""
  shade, shine = toned(body[0], (0, 0, 0), 0.5), toned(body[1], SHINE, 0.55)
  return CarPicture(lambda p: paint_other(p, body, shade, shade, shine, shade), light_other, OTHER.lamp)


OTHER = CarPicture(paint_other, light_other, (0.72, 0.89))
OTHER_SCALES = (9, 18, 34)  # px per meter
