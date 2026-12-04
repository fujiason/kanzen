"""Draw the app icon (no binary files in the repo): packaging/build/icon.png, .ico (Windows) and .icns (macOS)."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "build"
OUT.mkdir(exist_ok=True)
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
grad = Image.new("RGBA", (S, S))
top, bottom = (91, 140, 255), (164, 107, 255)
for y in range(S):
    t = y / (S - 1)
    c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
    ImageDraw.Draw(grad).line([(0, y), (S, y)], fill=c)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
# a stack of three "books" with a page
for i, (x, w) in enumerate([(250, 150), (420, 150), (590, 180)]):
    h = 470 - i * 30
    d.rounded_rectangle([x, 720 - h, x + w - 20, 760], radius=26, fill=(255, 255, 255, 235 - i * 25))
d.rounded_rectangle([210, 760, 814, 800], radius=20, fill=(255, 255, 255, 255))
img.save(OUT / "icon.png")
img.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(OUT / "icon.icns")
print("icons written to", OUT)
