"""Draw the native app mark and toolbar microphone at multiple resolutions."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

destination = Path(sys.argv[1])
destination.mkdir(parents=True, exist_ok=True)
mark = Image.new("RGBA", (256, 256))
draw = ImageDraw.Draw(mark)
draw.rounded_rectangle((12, 12, 244, 244), radius=54, fill="#345843")
draw.rounded_rectangle((49, 54, 206, 177), radius=26, fill="#f3f5e9")
draw.polygon(((69, 166), (69, 200), (113, 170)), fill="#f3f5e9")
for x, height in zip((78, 102, 127, 152, 176), (24, 45, 70, 50, 26)):
    draw.rounded_rectangle((x - 5, 116 - height / 2, x + 5, 116 + height / 2), radius=5, fill="#345843")
mark.save(destination / "studio.ico", sizes=[(i, i) for i in (16, 24, 32, 48, 64, 128, 256)])
mark.resize((39, 39), Image.Resampling.LANCZOS).save(destination / "studio-mark.png")

mic = Image.new("RGBA", (80, 80))
d = ImageDraw.Draw(mic)
d.rounded_rectangle((30, 7, 50, 48), radius=10, outline="#345843", width=5)
d.arc((18, 19, 62, 60), 0, 180, fill="#345843", width=5)
d.line((40, 59, 40, 72), fill="#345843", width=5)
d.line((28, 72, 52, 72), fill="#345843", width=5)
mic.resize((20, 20), Image.Resampling.LANCZOS).save(destination / "mic.png")

info = Image.new("RGBA", (80, 80))
d = ImageDraw.Draw(info)
d.ellipse((9, 9, 71, 71), outline="#345843", width=5)
d.ellipse((37, 22, 43, 28), fill="#345843")
d.rounded_rectangle((37, 33, 43, 56), radius=3, fill="#345843")
info.resize((20, 20), Image.Resampling.LANCZOS).save(destination / "help.png")
