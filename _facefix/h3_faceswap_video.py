# -*- coding: utf-8 -*-
"""Lock the face of the H3 dance video to the reference photos with per-frame inswapper.
Outputs a video-only H264 temp, then muxes original audio via ffmpeg.
"""
from pathlib import Path as _HomePath
import argparse, os, sys, glob, time, json, subprocess
import cv2
import numpy as np
import av
from fractions import Fraction
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import face_swap_test as fst

BASE = fst.BASE
WYH = str(_HomePath.home() / r"Desktop\wyh")
DEFAULT_SRC = os.path.join(
    str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Shared\output"),
    "h3_seed_cloud_dance_00001_.mp4",
)
SOURCE_FILES = ["01.png", "02.png", "03.png", "04.png", "06.png", "07.png", "08.png"]  # 05 = other boy in foreground
FFMPEG = str(_HomePath.home() / r"AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe")


def build_reference_embedding(det, emb_sess, ref_paths=None):
    paths = list(ref_paths) if ref_paths else [os.path.join(WYH, n) for n in SOURCE_FILES]
    embs, used = [], []
    for path in paths:
        img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        f = det.largest(img)
        if f is None:
            print("WARN no face in", path)
            continue
        embs.append(fst.embed_face(emb_sess, img, f[4:14].reshape(5, 2)))
        used.append(os.path.basename(path))
    if not embs:
        raise RuntimeError("no usable reference face in --refs")
    v = np.mean(embs, axis=0)
    return v / np.linalg.norm(v), used


def pick_face(faces, prev_box):
    """Choose the face candidate that is spatially/size consistent with the previous frame."""
    if faces is None or len(faces) == 0:
        return None
    if prev_box is None:
        best, best_area = None, -1.0
        for f in faces:
            x, y, w, h = [float(v) for v in f[:4]]
            if w < 40 or h < 40:
                continue
            if w * h > best_area:
                best, best_area = f, w * h
        return best
    px, py, pw, ph = prev_box
    pcx, pcy = px + pw / 2, py + ph / 2
    best, best_cost = None, 1e9
    for f in faces:
        x, y, w, h = [float(v) for v in f[:4]]
        cx, cy = x + w / 2, y + h / 2
        dist = ((cx - pcx) ** 2 + (cy - pcy) ** 2) ** 0.5
        ratio = (w * h) / (pw * ph + 1e-6)
        if dist < max(35.0, 0.40 * ph) and 0.55 < ratio < 1.6:
            cost = dist / max(pw, ph) + 0.3 * abs(1.0 - ratio)
            if cost < best_cost:
                best, best_cost = f, cost
    return best


def detect_with_roi(det, img, prev_box):
    """Fallback: run YuNet inside a crop around the previous face rectangle."""
    px, py, pw, ph = prev_box
    pcx, pcy = px + pw / 2, py + ph / 2
    x0 = int(max(0, pcx - pw * 1.0)); x1 = int(min(img.shape[1], pcx + pw * 1.0))
    y0 = int(max(0, pcy - ph * 1.05)); y1 = int(min(img.shape[0], pcy + ph * 1.0))
    if x1 - x0 < 40 or y1 - y0 < 40:
        return None
    crop = img[y0:y1, x0:x1]
    faces = det.detect(crop)
    shifted = []
    for f in faces:
        g = f.copy()
        g[0] += x0; g[1] += y0
        g[4] += x0; g[5] += y0; g[6] += x0; g[7] += y0
        g[8] += x0; g[9] += y0; g[10] += x0; g[11] += y0
        g[12] += x0; g[13] += y0
        shifted.append(g)
    return pick_face(np.array(shifted), prev_box)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=DEFAULT_SRC)
    ap.add_argument("--out", default=os.path.join(BASE, "h3_seed_cloud_dance_facefix_v1.mp4"))
    ap.add_argument("--crf", type=int, default=15)
    ap.add_argument("--preset", default="slow")
    ap.add_argument("--save-frames", action="store_true")
    ap.add_argument("--refs", nargs="+", default=None, help="reference photos (default: 7 photos in C:\\Users\\USERNAME\\Desktop\\wyh)")
    ap.add_argument("--log", default=os.path.join(BASE, "faceswap_log.json"), help="face tracking log JSON")
    args = ap.parse_args()

    t0 = time.time()
    det = fst.Detector(score_threshold=0.35)
    emb_sess = fst.make_embedder()
    swapper = fst.Swapper()
    ref_emb, used = build_reference_embedding(det, emb_sess, args.refs)
    print("reference photos:", used, "embedding ready", flush=True)

    src = av.open(args.src)
    vstream = src.streams.video[0]
    fps = vstream.average_rate
    total_frames = vstream.frames
    w, h = vstream.width, vstream.height
    tmp = args.out + ".video.mp4"
    out = av.open(tmp, "w")
    ostream = out.add_stream("libx264", rate=fps)
    ostream.width = w
    ostream.height = h
    ostream.pix_fmt = "yuv420p"
    ostream.options = {"crf": str(args.crf), "preset": args.preset}

    log = []
    misses = []
    prev_box = None
    if args.save_frames:
        os.makedirs(os.path.join(BASE, "swapped_frames"), exist_ok=True)

    for i, frame in enumerate(src.decode(vstream)):
        img = frame.to_ndarray(format="bgr24")
        f = pick_face(det.detect(img), prev_box)
        if f is None and prev_box is not None:
            f = detect_with_roi(det, img, prev_box)
        if f is None:
            misses.append(i)
            out_img = img
            box = None
        else:
            x, y, fw, fh = [float(v) for v in f[:4]]
            kps = f[4:14].reshape(5, 2)
            out_img = swapper.get(img, kps, ref_emb)
            box = [round(x, 1), round(y, 1), round(fw, 1), round(fh, 1)]
            prev_box = box
            log.append({"frame": i, "box": box})
        if args.save_frames:
            cv2.imwrite(os.path.join(BASE, "swapped_frames", f"sw_{i:04d}.png"), out_img)
        vf = av.VideoFrame.from_ndarray(out_img, format="bgr24")
        vf.pts = i
        vf.time_base = Fraction(1, 1) / fps
        for packet in ostream.encode(vf):
            out.mux(packet)
        if i % 24 == 0:
            print(f"frame {i}/{total_frames} faces={len(log)} misses={len(misses)} t={time.time()-t0:.1f}s", flush=True)
    for packet in ostream.encode():
        out.mux(packet)
    out.close()
    src.close()

    with open(args.log, "w", encoding="utf-8") as fp:
        json.dump({"source_photos": used, "frames": total_frames, "processed": log, "misses": misses}, fp, ensure_ascii=False)
    print("video-only done", tmp, "faces", len(log), "misses", misses, "t", round(time.time() - t0, 1), flush=True)

    final = args.out
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", tmp, "-i", args.src,
           "-map", "0:v:0", "-map", "1:a:0?", "-c:v", "copy", "-c:a", "copy",
           "-shortest", "-movflags", "+faststart", final]
    subprocess.run(cmd, check=True)
    try:
        os.remove(tmp)
    except OSError:
        pass
    print("FINAL", final, os.path.getsize(final), "bytes", "total", round(time.time() - t0, 1), "s", flush=True)


if __name__ == "__main__":
    main()
