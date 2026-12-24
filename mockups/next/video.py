#!/usr/bin/env python3
"""
Put the rendered clips together into one video with sound, and one sheet of stills, in mockups/next/out.

  for c in $(python mockups/next/video.py names); do python mockups/next/render.py $c frames/$c; done
  python mockups/next/video.py frames

Add "five" at the end of both for the clips of the five ideas after those, or "gap" for the gap meter.
"""
import os
import re
import shutil
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from openpilot.common.basedir import BASEDIR

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
FPS, RATE, BAR = 30, 48000, 76
BACK, TEXT = (28, 28, 30), (240, 240, 242)

NAMES = ["lane", "light", "night", "road", "goodbye", "crv", "corolla", "newyear", "spring", "summer", "fall", "halloween", "moon"]
STILLS = [("lane", 5.6, "1  Lane change flow"), ("light", 3.0, "2  Red light helper"), ("night", 6.5, "3  Night strip"), ("road", 3.0, "4  Road name"),
          ("goodbye", 9.0, "5  Records"), ("goodbye", 14.5, "5  The week so far"), ("goodbye", 21.0, "6  Smoothness score"),
          ("crv", 5.0, "7  CR-V in the evening"), ("corolla", 5.0, "7  Corolla in the morning"), ("newyear", 2.6, "8  New Year's"),
          ("spring", 5.5, "8  Spring blossoms"), ("summer", 5.5, "8  Summer fireflies"), ("fall", 5.5, "8  Fall leaves"), ("halloween", 5.5, "8  Halloween")]
FIVE = ["sign", "why", "welcome", "traffic", "park", "states"]
FIVE_STILLS = [("sign", 1.0, "1  Speed limit sign"), ("sign", 3.4, "1  Amber when well over"), ("why", 3.0, "2  Slowing for a curve"),
               ("why", 8.0, "2  Slowing for a new limit"), ("welcome", 2.5, "3  Welcome to another state"), ("park", 19.5, "3  A new state"),
               ("traffic", 5.5, "4  Traffic timer"), ("park", 3.0, "4  Traffic in the recap"), ("park", 9.4, "5  Drive art"), ("park", 12.5, "5  Drive art")]
GAP = ["gapcrv", "gapcorolla"]
GAP_STILLS = [("gapcrv", 1.0, "Over 1.8 seconds"), ("gapcrv", 4.6, "Under 1.8"), ("gapcrv", 6.4, "Under 1"), ("gapcorolla", 4.6, "Corolla, under 1.8")]
SETS = {"five": (FIVE, FIVE_STILLS, "five-built"), "gap": (GAP, GAP_STILLS, "gap-meter")}
LEVEL = 0.30  # a little softer than the engage chime


def font(size: int):
  return ImageFont.truetype(os.path.join(BASEDIR, "openpilot/selfdrive/assets/fonts/Inter-SemiBold.ttf"), size)


def main():
  names, stills, title = SETS.get(sys.argv[-1], (NAMES, STILLS, "next-eight"))
  if sys.argv[1] == "names":
    print(*names)
    return
  frames = os.path.abspath(sys.argv[1])
  ffmpeg = "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else shutil.which("ffmpeg")
  sys.path[:0] = [HERE, os.path.join(HERE, "..", "driving")]
  os.environ.setdefault("SCALE", "1")
  import clips
  import five
  import gap
  all_clips = {**clips.CLIPS, **five.CLIPS, **gap.CLIPS}

  from openpilot.sunnypilot.selfdrive.ui.car_chimes import chime
  from openpilot.sunnypilot.selfdrive.ui.stop_chimes import NOTES

  def encode(name: str) -> int:
    count = len([f for f in os.listdir(f"{frames}/{name}") if re.fullmatch(r"\d{4}\.png", f)])
    assert count == round(all_clips[name].seconds * FPS), (name, count)
    bar = Image.new("RGB", (1072, BAR), BACK)
    ImageDraw.Draw(bar).text((26, 17), all_clips[name].title, font=font(35), fill=TEXT)
    bar.save(f"{frames}/{name}-bar.png")
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{frames}/{name}/%04d.png", "-i", f"{frames}/{name}-bar.png",
                    "-filter_complex", f"[0]pad=1072:{480 + BAR}:0:{BAR}[a];[a][1]overlay=0:0",
                    "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", f"{frames}/{name}.mp4"], check=True)
    return count

  with ThreadPoolExecutor(4) as pool:
    counts = list(pool.map(encode, names))

  track = []
  for name, count in zip(names, counts, strict=True):
    part = np.zeros(count * RATE // FPS)
    for at, which in all_clips[name].chimes:
      sound, start = LEVEL * chime(NOTES[which], RATE, RATE), int(at * RATE)
      part[start:start + len(sound)] += sound
    track.append(part)
  with wave.open(f"{frames}/track.wav", "wb") as f:
    f.setparams((1, 2, RATE, 0, "NONE", ""))
    f.writeframes((np.concatenate(track) * 32767).astype(np.int16).tobytes())
  with open(f"{frames}/list.txt", "w") as f:
    f.writelines(f"file '{frames}/{name}.mp4'\n" for name in names)
  os.makedirs(OUT, exist_ok=True)
  subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{frames}/list.txt", "-i", f"{frames}/track.wav",
                  "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", f"{OUT}/{title}.mp4"], check=True)

  w, h, gap, label = 536, 240, 16, 48
  sheet = Image.new("RGB", (w * 2 + gap * 3, (h + label) * -(-len(stills) // 2) + gap), BACK)
  draw = ImageDraw.Draw(sheet)
  for i, (name, at, words) in enumerate(stills):
    x, y = gap + (i % 2) * (w + gap), (i // 2) * (h + label)
    draw.text((x + 2, y + 10), words, font=font(26), fill=TEXT)
    sheet.paste(Image.open(f"{frames}/{name}/{round(at * FPS):04d}.png").resize((w, h), Image.LANCZOS), (x, y + label))
  sheet.save(f"{OUT}/{title}.png")
  print(f"{sum(counts) / FPS:.1f} s, {OUT}/{title}.mp4")


if __name__ == "__main__":
  main()
