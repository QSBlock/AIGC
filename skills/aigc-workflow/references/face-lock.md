# 视频人物面部锁定（逐帧 inswapper）

触发：H3 / Wan / Seedance 成片里人物身份漂移、脸越看越不像参考照片，或全身镜头里脸太小导致每帧长相不同。目标是把脸的身份固定到用户给的照片，同时让表情、口型、转头继续跟随原视频。

结论：**优先用后处理换脸，不要逐帧生成式重绘。** 逐帧重绘帧间不一致、容易二次漂移；inswapper 用固定身份向量，328 帧 480×832 实测约 27 秒。

## 流程

```
参考照片（单人、清晰、正脸/近正脸，6–8 张）
  → YuNet 检 5 点 → ArcFace 112 对齐 → 身份嵌入取均值并归一化
视频逐帧
  → YuNet 检脸（score≥0.35）→ 用上一帧人脸框做位置/面积连续性筛选
  → 候选失败时在上一帧人脸 ROI 内重检 → 5 点对齐 128×128
  → inswapper_128 + 固定身份向量 → 羽化融合回原帧
  → H.264 编码 → ffmpeg 复制原音频
```

## 本机文件

- 脚本：`C:\Users\USERNAME\AIGC\_facefix\h3_faceswap_video.py`（入口）、`face_swap_test.py`（检测/对齐/换脸类）。
- 模型：`_facefix\models\`：
  - `face_detection_yunet_2023mar.onnx`（232,589 字节）
  - `arcface_w600k_r50.onnx`（174,388,474 字节）
  - `inswapper_128.onnx`（555,303,150 字节）
- 下载源（2026-12-20 实测 HF/GitHub 直连超时，hf-mirror 可用；换日期需重测）：
  - `https://hf-mirror.com/facefusion/models-3.0.0/resolve/main/inswapper_128.onnx`
  - `https://hf-mirror.com/facefusion/models-3.0.0/resolve/main/arcface_w600k_r50.onnx`
  - `https://hf-mirror.com/spaces/sam749/YuNet-face-detection/resolve/main/face_detection_yunet_2023mar.onnx`
- 运行环境：ComfyUI venv Python 3.13 + `onnxruntime-gpu`（1.32.0）+ `onnx`（1.24.0）+ 已有 `torch` cu130、`cv2`、`av`。不需要安装完整 `insightface`。
- 运行：

  ```bash
  <ComfyUI venv>\Scripts\python.exe C:\Users\USERNAME\AIGC\_facefix\h3_faceswap_video.py --out <输出.mp4>
  # 可选 --save-frames、--crf、--preset、--refs <多张参考图...>、--log <日志.json>
  # --refs 不传时仍用 wyh 的 7 张照片；PFW 每段通过 --refs 传项目 face_refs
  ```

- 冒烟（PFW `smoke_dance`，107 帧）：7 张参考、107/107 帧检出，最终脸部为实拍人物；流程与命令见 `production-pipeline.md`。

## 身份来源怎么选

- 只用单人、无遮挡、正脸/近正脸、光线均匀的照片。**多人合照先检查最大框是谁**：本次 `05.png` 最大人脸是前景另一名戴眼镜的人，把它算进去会污染身份，已排除；最终用 01/02/03/04/06/07/08 共 7 张。
- 每张取 ArcFace 嵌入 → 逐张归一化 → 求均值 → 再归一化。实测均值比任何单张都更接近全部参考（换脸后与均值相似度最高 0.825–0.832，单张 0.69–0.78）。
- 若参考照片之间差异大（年龄/角度），先看余弦相似度聚类；离群照片删掉，别硬平均。

## 关键实现

- 对齐模板（ArcFace 112）：`[(38.2946,51.6963),(73.5318,51.5014),(56.0252,71.7366),(41.5493,92.3655),(70.7299,92.2041)]`。换脸目标尺寸 128 时按 `128/112` 缩放并 `diff_x = 8*ratio`，用 5 点相似变换 `cv2.estimateAffinePartial2D(..., method=cv2.LMEDS)`。
- ArcFace 输入：112×112 BGR，`blobFromImage(..., 1/127.5, (112,112), (127.5,)*3, swapRB=True)`；输出 512 维，L2 归一化。
- inswapper 输入：128×128 BGR，`blobFromImage(..., 1/255, (128,128), (0,0,0), swapRB=True)`；身份向量先投影再归一化：

  ```python
  emap = onnx.load(inswapper_path).graph.initializer[-1]   # 512×512
  latent = src_emb.reshape(1, -1) @ emap
  latent /= np.linalg.norm(latent)
  pred = session.run(None, {"target": blob, "source": latent.astype(np.float32)})[0]
  ```

- 贴回：按原实现的掩膜算法——在 128×128 对齐空间生成全脸白掩膜，按人脸尺寸自适应的核做腐蚀 + 高斯羽化，再 alpha 混合回原帧；不要直接把 128×128 方框硬贴。原公式里的 `fake_diff` 差异掩膜最终未参与混合。
- 检测：YuNet `FaceDetectorYN`，`score_threshold` 0.35、NMS 0.3、top_k 5000；每帧输入尺寸 `(w,h)`。
- 时间筛选：候选框中心与上一帧中心距离 `< max(35 px, 0.40×上一帧脸高)`，面积比 0.55–1.6，取最接近的候选；找不到就在上一帧人脸 ROI（左右约各 1 倍宽、上下约各 1 倍高）里重检。**不要直接取最大框**。
- 编码：PyAV `libx264`，CRF 15、preset slow、`yuv420p`；逐帧写 `VideoFrame.pts=i`、`time_base=1/fps`；ffmpeg `-c:v copy -c:a copy -shortest` 保留原 AAC 音轨。

## 环境坑

- `pip install insightface` 在 Python 3.13 上默认源下载/编译卡了 15 分钟以上，且本项目不需要它；只用 `onnx` + `onnxruntime-gpu`，对齐公式自己实现即可。
- 默认 PyPI 下载 `onnxruntime-gpu` 的 wheel 曾卡在 0 字节；换清华源后 157.8 MB 以约 19 MB/s 下载完。`--disable-pip-version-check` 不影响。
- ONNX Runtime 1.32 的 CUDA provider 需要 CUDA 13 + cuDNN 9；ComfyUI 的 torch cu130 自带 `cublasLt64_13.dll` 等，但 ORT 不会自动去 `torch\lib` 找。创建 session 前：

  ```python
  import os, torch
  lib = os.path.join(os.path.dirname(torch.__file__), "lib")
  os.add_dll_directory(lib)
  os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
  import onnxruntime as ort
  ```

  否则会静默落到 `CPUExecutionProvider`（约 3.8 s/帧；CUDA 后整片 328 帧约 27 秒）。会话创建后打印 `session.get_providers()` 确认。
- hf-mirror 下载的模型要核对字节数；下载不完整时 ONNX 加载会失败。
- 输出帧数、时长、音轨用 ffprobe 核对：本片 328 帧、480×832、24 fps、13.6667 s、AAC 32 kHz 立体声。

## 本次实测与验收

- 基底：H3 深度舞蹈 480×832、328 帧；换脸前脸对 7 张参考均值相似度仅约 0.105，帧间身份一致性 0.399。
- 换脸后：相似度均值 0.901、最小 0.804、标准差 0.021；帧间一致性 0.900；328/328 帧检出人脸，0 miss。
- 抽帧对比：01–04 与 06–08 都能看到同一真人；使用 7 张均值时最均衡。成片保留原动作、背景、服装和音轨，只替换脸/部分发际线区域。
- 第 45 帧 YuNet 把拳头误检成 175×213 的大框（比真脸框还大），v1 把脸换到了手上；v2 用上一帧人脸框筛选 + ROI 回退后落在 179×196、99×136 的真脸上。v1 已删除，交付 v2。
- 验收必须看两样：分时对比图（全片每 40 帧） + 连续帧条带（如 40–51、140–151 帧），检查跳变/误贴。只抽几张静态图容易漏掉单帧误检。

## 生成端的配合（只能缓解）

- H3 单张参考图只给外观条件，不是身份锁；`ReferenceToVideo` 拍 480p 全身时脸仅约 100 px，照样会漂。控制强度 1.0 会换掉身份/服装，0.8 是折中。
- 能做的：提示词不写手部细节、控制强度 0.8、`start_percent` 0.15–0.2、要更稳用 576×960 或 1280×704；多张参考图仅帮助外观一致，仍不能保证逐帧身份。
- 要“彻底固定”就出片后跑本流程。换脸后表情、口型、转头仍跟原片，这是正常的；若这些也错了，需换生成方案，不是换脸能修。
- 脸部更清晰可选 2× Real-ESRGAN 或 CodeFormer/GFPGAN 面部修复，但会引入额外帧间闪烁/过平滑，先小段验证。背景被 H3 改写（本次变成明亮窗边房间、生成黑裤子）属于生成端问题，换脸不会恢复原背景。

> **2026-12-27 接线更正**：上文 480×832 深度舞蹈的旧 H3 运行使用嵌套 `ref_images`，ComfyUI 0.45.6 的 `COMFY_AUTOGROW_V3` 会静默丢弃，实际没有收到单张参考图；因此“单张参考图仍漂”这条旧依据作废（逐帧 inswapper 的相似度提升结果仍有效）。修复后 `h3_dance_submit.py` 使用 `ref_images.ref_image_0`（0 起始），单张参考图在深度控制中的实际效果需重跑后再判断。
