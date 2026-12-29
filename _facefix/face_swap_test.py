# -*- coding: utf-8 -*-
"""Standalone face-swap test using YuNet + ArcFace + inswapper (ONNX)."""
from pathlib import Path as _HomePath
import argparse, os, sys, glob, time
import cv2
import numpy as np
import onnx
from onnx import numpy_helper

try:
    import torch
    _torch_lib = os.path.join(os.path.dirname(torch.__file__), "lib")
    os.add_dll_directory(_torch_lib)
    os.environ["PATH"] = _torch_lib + os.pathsep + os.environ.get("PATH", "")
except Exception as _e:
    print("torch dll hook skipped:", _e)

import onnxruntime as ort
_ort_providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]

BASE = str(_HomePath.home() / r"AIGC\_facefix")
MODELS = os.path.join(BASE, "models")
DETECTOR = os.path.join(MODELS, "face_detection_yunet_2023mar.onnx")
ARCFACE = os.path.join(MODELS, "arcface_w600k_r50.onnx")
INSWAPPER = os.path.join(MODELS, "inswapper_128.onnx")

arcface_dst = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
     [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


def estimate_norm(lmk, image_size=112):
    lmk = np.asarray(lmk, dtype=np.float32)
    if image_size % 112 == 0:
        ratio = float(image_size) / 112.0
        diff_x = 0.0
    else:
        ratio = float(image_size) / 128.0
        diff_x = 8.0 * ratio
    dst = arcface_dst * ratio
    dst[:, 0] += diff_x
    M, _ = cv2.estimateAffinePartial2D(lmk, dst, method=cv2.LMEDS)
    if M is None:
        M, _ = cv2.estimateAffinePartial2D(lmk, dst, method=0)
    return M


def align(img, lmk, size):
    M = estimate_norm(lmk, size)
    warped = cv2.warpAffine(img, M, (size, size), borderValue=0.0)
    return warped, M


class Detector:
    def __init__(self, score_threshold=0.5):
        self.det = cv2.FaceDetectorYN.create(DETECTOR, "", (320, 320),
                                             score_threshold, 0.3, 5000)

    def detect(self, img):
        h, w = img.shape[:2]
        self.det.setInputSize((w, h))
        _, faces = self.det.detect(img)
        return faces if faces is not None else np.zeros((0, 15), np.float32)

    def largest(self, img, min_size=24):
        faces = self.detect(img)
        best = None
        for f in faces:
            x, y, fw, fh = f[:4]
            if fw < min_size or fh < min_size:
                continue
            if best is None or fw * fh > best[0] * best[1]:
                best = f
        return best


def make_embedder():
    so = ort.SessionOptions()
    so.log_severity_level = 3
    return ort.InferenceSession(ARCFACE, so, providers=_ort_providers)


def embed_face(sess, img, lmk):
    aligned, _ = align(img, lmk, 112)
    blob = cv2.dnn.blobFromImage(aligned, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
    emb = sess.run(None, {sess.get_inputs()[0].name: blob})[0][0]
    return emb / np.linalg.norm(emb)


class Swapper:
    def __init__(self):
        so = ort.SessionOptions()
        so.log_severity_level = 3
        model = onnx.load(INSWAPPER)
        self.emap = numpy_helper.to_array(model.graph.initializer[-1])
        self.session = ort.InferenceSession(INSWAPPER, so, providers=_ort_providers)
        self.input_names = [i.name for i in self.session.get_inputs()]
        self.output_names = [o.name for o in self.session.get_outputs()]
        assert self.emap.shape == (512, 512), self.emap.shape
        print("emap", self.emap.shape, "inputs", self.input_names, "providers", self.session.get_providers(), file=sys.stderr)

    def get(self, img, kps, src_emb, paste=True):
        aimg, M = align(img, kps, 128)
        blob = cv2.dnn.blobFromImage(aimg, 1.0 / 255.0, (128, 128), (0.0, 0.0, 0.0), swapRB=True)
        latent = np.asarray(src_emb, dtype=np.float32).reshape(1, -1)
        latent = np.dot(latent, self.emap)
        latent /= np.linalg.norm(latent)
        pred = self.session.run(self.output_names, {self.input_names[0]: blob, self.input_names[1]: latent.astype(np.float32)})[0]
        img_fake = pred.transpose((0, 2, 3, 1))[0]
        bgr_fake = np.clip(255 * img_fake, 0, 255).astype(np.uint8)[:, :, ::-1]
        if not paste:
            return bgr_fake, M
        target_img = img
        fake_diff = bgr_fake.astype(np.float32) - aimg.astype(np.float32)
        fake_diff = np.abs(fake_diff).mean(axis=2)
        fake_diff[:2, :] = 0; fake_diff[-2:, :] = 0; fake_diff[:, :2] = 0; fake_diff[:, -2:] = 0
        IM = cv2.invertAffineTransform(M)
        img_white = np.full((aimg.shape[0], aimg.shape[1]), 255, dtype=np.float32)
        bgr_fake = cv2.warpAffine(bgr_fake, IM, (target_img.shape[1], target_img.shape[0]), borderValue=0.0)
        img_white = cv2.warpAffine(img_white, IM, (target_img.shape[1], target_img.shape[0]), borderValue=0.0)
        img_white[img_white > 20] = 255
        mask_h_inds, mask_w_inds = np.where(img_white == 255)
        mask_h = np.max(mask_h_inds) - np.min(mask_h_inds)
        mask_w = np.max(mask_w_inds) - np.min(mask_w_inds)
        mask_size = int(np.sqrt(mask_h * mask_w))
        k = max(mask_size // 10, 10)
        kernel = np.ones((k, k), np.uint8)
        img_mask = cv2.erode(img_white.astype(np.uint8), kernel, iterations=1)
        k = max(mask_size // 20, 5)
        img_mask = cv2.GaussianBlur(img_mask.astype(np.float32), (2 * k + 1, 2 * k + 1), 0)
        img_mask /= 255
        img_mask = img_mask.reshape(img_mask.shape[0], img_mask.shape[1], 1)
        merged = img_mask * bgr_fake + (1 - img_mask) * target_img.astype(np.float32)
        return merged.astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", nargs="+", default=[str(_HomePath.home() / r"Desktop\wyh\01.png"),
                                                      str(_HomePath.home() / r"Desktop\wyh\06.png"),
                                                      str(_HomePath.home() / r"Desktop\wyh\07.png")])
    ap.add_argument("--frames", nargs="+", default=["000", "040", "160", "280"])
    ap.add_argument("--out", default=os.path.join(BASE, "test_grid.jpg"))
    args = ap.parse_args()

    det = Detector()
    emb_sess = make_embedder()
    swapper = Swapper()

    src_embs = []
    for sp in args.sources:
        img = cv2.imdecode(np.fromfile(sp, dtype=np.uint8), cv2.IMREAD_COLOR)
        f = det.largest(img)
        if f is None:
            print("no face in", sp); continue
        lmk = f[4:14].reshape(5, 2)
        emb = embed_face(emb_sess, img, lmk)
        src_embs.append((os.path.basename(sp), emb))
        vis = img.copy()
        for j, p in enumerate(lmk):
            cv2.circle(vis, tuple(np.int32(p)), 3, (0, 255, 0), -1)
            cv2.putText(vis, str(j), tuple(np.int32(p) + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
        cv2.imencode(".jpg", vis)[1].tofile(os.path.join(BASE, f"src_{os.path.basename(sp)}"))
        print("source", sp, "face", f[:4].round(1), "score", round(float(f[-1]), 3))

    cols = ["original"] + [n for n, _ in src_embs]
    tiles = []
    t0 = time.time()
    for fn in args.frames:
        img = cv2.imread(os.path.join(BASE, "frames", f"frame_{fn}.png"))
        row = [img.copy()]
        f = det.largest(img)
        if f is None:
            print("no face frame", fn); row += [img] * len(src_embs); tiles.append(row); continue
        lmk = f[4:14].reshape(5, 2)
        for name, emb in src_embs:
            row.append(swapper.get(img, lmk, emb))
        tiles.append(row)
        print("frame", fn, "face", f[:4].round(1), "t", round(time.time() - t0, 2))
    # crop face region around each tile for closer inspection? keep full then grid
    h, w = tiles[0][0].shape[:2]
    scale = 0.6
    tw, th = int(w * scale), int(h * scale)
    grid = np.full((th * len(tiles), tw * len(cols), 3), 255, np.uint8)
    for r in range(len(tiles)):
        for c in range(len(cols)):
            grid[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = cv2.resize(tiles[r][c], (tw, th), interpolation=cv2.INTER_AREA)
            cv2.putText(grid, f"{cols[c]} f{args.frames[r]}", (c * tw + 6, r * th + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
    cv2.imencode(".jpg", grid, [cv2.IMWRITE_JPEG_QUALITY, 92])[1].tofile(args.out)
    print("saved", args.out, grid.shape, "total", round(time.time() - t0, 2))


if __name__ == "__main__":
    main()
