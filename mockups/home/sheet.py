#!/usr/bin/env python3
"""Stack the rendered stills into one tall, phone-friendly comparison image."""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
FONTS = os.path.join(HERE, "..", "..", "openpilot", "selfdrive", "assets", "fonts")

ROWS = [
  ("current.png", "Today", "sunnypilot's stock home screen"),
  ("clock.png", "Option 1: Clock", "Time first, everything else quiet"),
  ("dashboard.png", "Option 2: Dashboard", "Your car, your week, device health"),
  ("greeting.png", "Option 3: Greeting", "Says in plain words that the car is ready"),
  ("greeting-attention.png", "Option 3, when something needs attention", "The same screen with one alert"),
]

title_font = ImageFont.truetype(os.path.join(FONTS, "Inter-SemiBold.ttf"), 40)
sub_font = ImageFont.truetype(os.path.join(FONTS, "Inter-Regular.ttf"), 28)

margin, label_h, gap, radius = 40, 104, 44, 28
stills = [Image.open(os.path.join(OUT, name)).convert("RGB") for name, _, _ in ROWS]
w, h = stills[0].size
sheet = Image.new("RGB", (w + 2 * margin, margin + len(ROWS) * (label_h + h + gap)), (38, 38, 42))
draw = ImageDraw.Draw(sheet)

y = margin
for still, (_, title, sub) in zip(stills, ROWS):
  draw.text((margin, y), title, font=title_font, fill=(255, 255, 255))
  draw.text((margin, y + 52), sub, font=sub_font, fill=(165, 165, 172))
  y += label_h
  mask = Image.new("L", still.size, 0)
  ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
  sheet.paste(still, (margin, y), mask)
  y += h + gap

path = os.path.join(OUT, "home-screen-options.png")
sheet.save(path)
print(path, sheet.size)
