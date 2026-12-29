# -*- coding: utf-8 -*-
from pathlib import Path as _HomePath
import os, sys, time
import cv2
import numpy as np
import av
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_swap_test as fst

BASE = fst.BASE
ORIG = str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Shared\output\h3_seed_cloud_dance_00001_.mp4")
SWAP = os.path.join(BASE, "h3_seed_cloud_dance_facefix_v2.mp4")
WYH = str(_HomePath.home() / r"Desktop\wyh")
REF_FILES = ["01.png", "02.png", "03.png", "04.png", "06.png", "07.png", "08.png"]

det = fst.Detector()
emb_sess = fst.make_embedder()
refs = []
for n in REF_FILES:
    img = cv2.imdecode(np.fromfile(os.path.join(WYH, n), dtype=np.uint8), cv2.IMREAD_COLOR)
    f = det.largest(img)
    refs.append(fst.embed_face(emb_sess, img, f[4:14].reshape(5, 2)))
refs = np.array(refs)
ref_mean = refs.mean(0); ref_mean /= np.linalg.norm(ref_mean)

cap_o = av.open(ORIG); vs_o = cap_o.streams.video[0]
cap_s = av.open(SWAP); vs_s = cap_s.streams.video[0]
o_embs, s_embs, frames, tiles = [], [], [], []
want = {0, 40, 80, 120, 160, 200, 240, 280, 320}
for i, (fo, fs) in enumerate(zip(cap_o.decode(vs_o), cap_s.decode(vs_s))):
    io = fo.to_ndarray(format="bgr24"); isw = fs.to_ndarray(format="bgr24")
    if i % 8 == 0 or i in want:
        f = det.largest(io)
        if f is None:
            continue
        kps = f[4:14].reshape(5, 2)
        eo = fst.embed_face(emb_sess, io, kps)
        es = fst.embed_face(emb_sess, isw, kps)
        o_embs.append(eo); s_embs.append(es)
        if i in want:
            x, y, w, h = f[:4]
            cx, cy = x + w / 2, y + h / 2
            hw = max(w, h) * 0.78; hh = max(w, h) * 0.95
            x0, x1 = int(max(0, cx - hw)), int(min(io.shape[1], cx + hw))
            y0, y1 = int(max(0, cy - hh * 0.85)), int(min(io.shape[0], cy + hh * 0.75))
            a = cv2.resize(io[y0:y1, x0:x1], (230, 300), interpolation=cv2.INTER_CUBIC)
            b = cv2.resize(isw[y0:y1, x0:x1], (230, 300), interpolation=cv2.INTER_CUBIC)
            cv2.putText(a, f"orig f{i}", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (0, 0, 0), 3)
            cv2.putText(a, f"orig f{i}", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (0, 255, 255), 1)
            cv2.putText(b, f"fixed f{i}", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (0, 0, 0), 3)
            cv2.putText(b, f"fixed f{i}", (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (0, 255, 0), 1)
            tiles.append(np.hstack([a, b]))
            frames.append(i)

o_embs = np.array(o_embs); s_embs = np.array(s_embs)
def stats(E, label):
    sim_ref = E @ ref_mean
    sim_any = E @ refs.T
    g = E @ E.T
    n = len(E)
    pair = (g.sum() - n) / (n * n - n)
    print(label, "n", n, "sim_to_mean_ref mean %.3f min %.3f std %.3f" % (sim_ref.mean(), sim_ref.min(), sim_ref.std()),
          "| sim_to_any_ref mean %.3f min %.3f" % (sim_any.max(1).mean(), sim_any.max(1).min()),
          "| frame consistency %.3f" % pair)
stats(o_embs, "ORIG")
stats(s_embs, "SWAP")

cols = 3; rows = (len(tiles) + cols - 1) // cols
sheet = np.full((rows * 300, cols * 460, 3), 255, np.uint8)
for k, t in enumerate(tiles):
    r, c = divmod(k, cols)
    sheet[r * 300:(r + 1) * 300, c * 460:(c + 1) * 460] = t
out = os.path.join(BASE, "facefix_compare_sheet.jpg")
cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 93])[1].tofile(out)
print("saved", out, sheet.shape)

# full frame sheet from swapped video
cap = av.open(SWAP); vs = cap.streams.video[0]
full = []; want2 = [0, 40, 80, 120, 160, 200, 240, 280, 320]
for i, fr in enumerate(cap.decode(vs)):
    if i in want2:
        im = fr.to_image(); im.thumbnail((240, 416))
        full.append((i, np.array(im)[:, :, ::-1].copy()))
tw, th = 240, 416
sheet2 = np.full((th * 2, tw * 5, 3), 255, np.uint8)
for k, (i, im) in enumerate(full):
    r, c = divmod(k, 5)
    im2 = cv2.resize(im, (tw, th))
    cv2.putText(im2, f"f{i}", (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
    cv2.putText(im2, f"f{i}", (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 1)
    sheet2[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = im2
out2 = os.path.join(BASE, "facefix_full_sheet.jpg")
cv2.imencode(".jpg", sheet2, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(out2)
print("saved", out2, sheet2.shape)
