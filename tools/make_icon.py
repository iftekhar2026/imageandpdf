"""Generates assets/icon.ico (run once; the result is committed)."""
from PIL import Image, ImageDraw, ImageFont
S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
grad = Image.new("RGBA", (S, S))
px = grad.load()
for y in range(S):
    for x in range(S):
        t = (x + y) / (2 * S)
        px[x, y] = (int(124 + (34 - 124) * t), int(92 + (211 - 92) * t), int(255 + (238 - 255) * t), 255)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((8, 8, S - 8, S - 8), radius=52, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
d.rounded_rectangle((52, 70, 204, 186), radius=14, outline=(255, 255, 255, 255), width=10)
d.ellipse((150, 88, 178, 116), fill=(255, 255, 255, 255))
d.polygon([(62, 176), (108, 118), (140, 154), (160, 134), (196, 176)], fill=(255, 255, 255, 255))
img.save("assets/icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon written")
