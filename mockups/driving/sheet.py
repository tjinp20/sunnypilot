#!/usr/bin/env python3
"""Stack the rendered driving stills into tall, phone-friendly comparison images."""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
FONTS = os.path.join(HERE, "..", "..", "openpilot", "selfdrive", "assets", "fonts")

OPTIONS = [
  ("today.png", "Today, in the Corolla", "No speed shown. The set speed only flashes when it changes"),
  ("today-crv.png", "Today, in the CR-V", "Speed dial icon and a green path: Honda's cruise has the pedals"),
  ("speed.png", "Option 1: Speed", "Today's layout, plus your speed and set speed, always on"),
  ("night.png", "Option 2: Night", "No camera. Only the lane, the path, and the car ahead"),
  ("strip.png", "Option 3: Status strip, in the Corolla", "Full width view. Says what sunnypilot is controlling"),
  ("strip-crv.png", "Option 3, in the CR-V", "Steering is sunnypilot. Speed stays with Honda's cruise"),
]
BUILT = [
  ("real.png", "Corolla, engaged", "Green means sunnypilot is doing it: steering and speed"),
  ("real-crv.png", "CR-V, engaged", "sunnypilot steers. Honda's cruise is on and keeps the speed"),
  ("real-crv-steering-only.png", "CR-V, steering only", "Cruise is off, so there is no set speed and Honda is dim"),
  ("real-overriding.png", "You are overriding", "White: sunnypilot is on, and you are steering or on the gas"),
  ("real-disengaged.png", "Not engaged", "Everything dim. Your speed still shows"),
  ("real-lane-change.png", "Lane change prompt", "Any alert brings back the stock screen, side panel included"),
  ("real-alert.png", "Urgent alert", "Exactly the stock alert screen. Nothing about alerts changed"),
  ("real-navigation.png", "With navigation", "Less room, so it keeps your speed and the two status icons"),
]
SHEETS = {
  "driving-screen-options.png": OPTIONS,
  "status-strip-built.png": BUILT,
}
NOTE = "The road is a drawing that stands in for the live camera. All numbers are samples."

title_font = ImageFont.truetype(os.path.join(FONTS, "Inter-SemiBold.ttf"), 40)
sub_font = ImageFont.truetype(os.path.join(FONTS, "Inter-Regular.ttf"), 28)

margin, label_h, gap, radius, note_h = 40, 104, 44, 28, 60

for sheet_name, rows in SHEETS.items():
  stills = [Image.open(os.path.join(OUT, name)).convert("RGB") for name, _, _ in rows]
  w, h = stills[0].size
  sheet = Image.new("RGB", (w + 2 * margin, margin + len(rows) * (label_h + h + gap) + note_h), (38, 38, 42))
  draw = ImageDraw.Draw(sheet)

  y = margin
  for still, (_, title, sub) in zip(stills, rows, strict=True):
    draw.text((margin, y), title, font=title_font, fill=(255, 255, 255))
    draw.text((margin, y + 52), sub, font=sub_font, fill=(165, 165, 172))
    assert draw.textlength(sub, font=sub_font) <= w, f"subtitle too wide: {sub}"
    y += label_h
    mask = Image.new("L", still.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    sheet.paste(still, (margin, y), mask)
    y += h + gap
  draw.text((margin, y - 8), NOTE, font=sub_font, fill=(165, 165, 172))

  path = os.path.join(OUT, sheet_name)
  sheet.save(path)
  print(path, sheet.size)
