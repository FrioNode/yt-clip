"""Generate assets/icon.png (512) and assets/icon.ico (multi-size).
Run: python3 assets/make_icon.py   (needs Pillow)"""
import os
from PIL import Image, ImageDraw

S = 1024  # supersample, downscaled for smooth edges
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
# dark rounded-square tile (matches the app windows, #181818)
d.rounded_rectangle([24, 24, S - 24, S - 24], radius=210, fill=(24, 24, 24, 255),
                    outline=(58, 58, 58, 255), width=10)
# red play badge
d.rounded_rectangle([172, 292, S - 172, S - 292], radius=110, fill=(255, 0, 0, 255))
# white play triangle, optically centred
d.polygon([(428, 392), (428, 632), (648, 512)], fill=(255, 255, 255, 255))
# cyan progress bar under the badge (the popup countdown bar, inverted)
d.rounded_rectangle([272, 800, S - 272, 848], radius=24, fill=(40, 40, 40, 255))
d.rounded_rectangle([272, 800, 640, 848], radius=24, fill=(0, 229, 255, 255))

here = os.path.dirname(os.path.abspath(__file__))
png = img.resize((512, 512), Image.LANCZOS)
png.save(os.path.join(here, "icon.png"))
sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
img.resize((256, 256), Image.LANCZOS).save(
    os.path.join(here, "icon.ico"), format="ICO", sizes=sizes)
print("wrote icon.png + icon.ico")
