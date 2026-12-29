# -*- coding: utf-8 -*-
"""Compare several source faces / embedding centroids with close-up crops."""
from pathlib import Path as _HomePath
import os, sys, glob
import cv2
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_swap_test as fst

BASE = fst.BASE
WYH = str(_HomePath.home() / r"Desktop\wyh")
frames = ["000", "080", "160", "240", "280", "320"]

det = fst.Detector()
emb_sess = fst.make_embedder()
swapper = fst.Swapper()

names = [f"{i:02d}.png" for i in range(1, 9) if i != 5]
embs = {}
for n in names:
    img = cv2.imdecode(np.fromfile(os.path.join(WYH, n), dtype=np.uint8), cv2.IMREAD_COLOR)
    f = det.largest(img)
    embs[n] = fst.embed_face(emb_sess, img, f[4:14].reshape(5, 2))

options = []
for n in ["01.png", "03.png", "06.png", "07.png", "08.png"]:
    options.append((n, embs[n]))
for label, keys in [("avg01-04", ["01.png", "02.png", "03.png", "04.png"]),
                    ("avg01+06-08", ["01.png", "06.png", "07.png", "08.png"]),
                    ("avg_all", names)]:
    v = np.mean([embs[k] for k in keys], axis=0)
    options.append((label, v / np.linalg.norm(v)))

tiles = []
for fn in frames:
    img = cv2.imread(os.path.join(BASE, "frames", f"frame_{fn}.png"))
    h, w = img.shape[:2]
    f = det.largest(img)
    lmk = f[4:14].reshape(5, 2)
    x, y, fw, fh = f[:4]
    cx, cy = x + fw / 2, y + fh / 2
    half_w = max(fw, fh) * 0.80
    half_h = max(fw, fh) * 1.0
    x0, x1 = int(max(0, cx - half_w)), int(min(w, cx + half_w))
    y0, y1 = int(max(0, cy - half_h * 0.85)), int(min(h, cy + half_h * 0.75))
    row = []
    for name, emb in [("original", None)] + options:
        out = img if emb is None else swapper.get(img, lmk, emb)
        crop = out[y0:y1, x0:x1]
        crop = cv2.resize(crop, (230, 300), interpolation=cv2.INTER_CUBIC)
        cv2.putText(crop, name, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3)
        cv2.putText(crop, name, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
        row.append(crop)
    tiles.append(row)
    print("frame", fn, "face", f[:4].round(1))

cols = len(tiles[0]); rows = len(tiles)
sheet = np.full((rows * 300, cols * 230, 3), 255, np.uint8)
for r in range(rows):
    for c in range(cols):
        sheet[r * 300:(r + 1) * 300, c * 230:(c + 1) * 230] = tiles[r][c]
# row labels
for r, fn in enumerate(frames):
    cv2.putText(sheet, "f" + fn, (4, r * 300 + 292), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 1)
out = os.path.join(BASE, "compare_closeup.jpg")
cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 93])[1].tofile(out)
print("saved", out, sheet.shape)
for name, emb in options:
    print(name, "norm", round(float(np.linalg.norm(emb)), 4))
