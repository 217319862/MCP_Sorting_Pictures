from pathlib import Path
from PIL import Image

folder = Path(r"C:\Users\1\תמר\test_pictures")
for f in sorted(folder.iterdir()):
    if f.suffix.lower() not in (".jpg", ".jpeg"):
        continue
    with Image.open(f) as img:
        ex = img.getexif()
        sub = ex.get_ifd(0x8769)
        print(f.name, "| צילום:", sub.get(36867),
              "| דיגיטציה:", sub.get(36868), "| שינוי(306):", ex.get(306))