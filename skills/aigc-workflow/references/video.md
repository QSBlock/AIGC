# 视频生成分册（MiniMax H3 / Wan Animate）

云端 Seedance / Seedream / Seed Audio 的调用、首尾帧上传和公网素材问题见 `seedance.md`；视频脸部逐帧锁定见 `face-lock.md`。

> **2026-12-28 特定角色门禁**：先本地 Qwen-Image-Edit 锁定 `fullbody → front/side/back + face` 四件套，验收后再做场景与视频；H3 Ref2VA 用 `--front --side --back --stage face` 四参考，Seedance/PFW 四张全送。云端出现任何版权/策略错误立即切本地 MiniMax H3，不重试云端。详见 `SKILL.md` §0 与 `motion.md`。

## MiniMax H3 模型栈（本机）

| 文件 | 大小 | 作用 |
|---|---|---|
| `minimax_h3_fl2va_pruned_w6a8` | 14.89 GB | T2V/首尾帧主模型（剪枝 + 6 bit） |
| `minimax_h3_ref2va_pruned_w6a8` | 14.89 GB | R2V 主模型（2026-12-26 已下载，SHA256 `ece96bbb...34f9f1`） |
| `qwen3vl_32b_minimax_h3_nvfp4_awq` | 14.61 GB | 文本编码器（Blackwell 原生 nvfp4） |
| `minimax_h3_video_vae_int8_convrot` | 2.62 GB | 视频 VAE |
| `minimax_h3_audio_vae_fp32` | 0.56 GB | 音频 VAE（原生音轨） |
| `minimax_h3_fl2v_turbo_4step_v1.3` | 1.82 GB | 4 步蒸馏 LoRA |
| `turbo_8step_v1.0` | — | 配套 8 步 LoRA（8 步时优先用它） |

合计 34.5 GB。12 GB 显存靠 DynamicVRAM / block swap 跑起来。

**R2V 接线根因与修复实测（2026-12-27 更正，取代 2026-12-26 旧结论）**：`MiniMaxH3ReferenceToVideo` 的 `ref_images` / `ref_videos` 在 ComfyUI 0.45.6 中是 `COMFY_AUTOGROW_V3`。API workflow 必须使用扁平键 `ref_images.ref_image_0`、`ref_images.ref_image_1`…及 `ref_videos.ref_video_0`…，编号从 0 开始；嵌套字典会被解析器静默丢弃。2026-12-26 的 14 秒白模和 5 秒 Ref2VA A/B 都用了旧嵌套写法，实际未收到 4 张图与 1 段视频，所以旧的“景别变全身、舞台被重画、角色首帧漂移、斜举丢失、R2V 只是软参考”等参考服从度结论全部撤回；原报告和产物保留作历史。官方仍要求 `ReferenceToVideo` 配 `ref2va` 权重，R2V 默认 20–25 步、不启用 turbo。修复接线后仅改接线和输出名复测（`projects/previz_h3_ref2va_01/run_h3_ref2va.py`；任务 `TASK_ID`；768×1024、124 帧、24fps、25 步、cfg 1.0、`res_multistep/simple`、seed `20261227`、4 图 + 1 视频；4002 秒）：面部、发饰、斜挎带、景别、换手、斜举明显改善；手指角度与时序仍有偏差；第 3 秒提示词与白模左右动作互相矛盾；深度控制未重跑。证据：`~/Documents/Codex/2026-12-26/new-chat-2/outputs/{ref2va_fixed_api.json,H3_fixed.mp4,motion_AB.mp4}`。在此基础上的新对照结论才有效。

**单角色白模默认快档（C 优化默认，原生 6 步 / E 接线；2026-12-27 更新）**：`python production_workflow/pfw.py h3-ref2va --prompt-file prompt.txt --front front.png --side side.png --back back.png --stage face.png --video whitebox_736x1312_24fps_124.mp4 --out-dir runs/c_01`。实现 `production_workflow/pwlib/h3_ref2va.py`。默认 `ref2va` 权重、无 Turbo/LoRA、**6 步**、cfg 1.0、`res_multistep/simple`、shift 12/3、seed `20261227`、**736×1312**、124 帧、24fps（5.167s）；动作参考短边 **288**，节点 27 先 `ImageScale(area, 288×512, crop=disabled)` 再进 `ReferenceToVideo`。**特定角色新任务按四件套接入**：`--front front --side side --back back --stage face`，顺序 front→side→back→face，节点 32/33/34/35，`<Picture 1/2/3/4>`；旧的 `--front --back --stage face` 三图 C 基准保留为历史兼容/无侧面档，只有正面+舞台、`--extra-ref` 和其他合法张数（2–9）继续支持，完整顺序 front→side→back→stage→extra；API 仍用扁平 0 起始键。**C 实测**：同 141 帧/同三图/同种子，旧生产 **791.72s**，C **624.08/665.31s**，用户肉眼未见明显差异；C+D（加显存预留）复测 653.17/641.42s 无稳定收益，不改显存预留。141 帧只是测试长度，默认仍 124 帧，任意 `17k+5` 可覆盖。**`--steps 8` 回退 E**；`--steps 15/25`、`--width/--height/--fps/--frames/--seed/--cfg/--sampler/--scheduler/--shift-video/--shift-audio/--ref-short-edge/--ref-image-size/--negative-prompt` 均可显式覆盖；旧 N6/E 用 `--width 768 --height 1024 --ref-short-edge 384`（E 再加 `--steps 8`）复现，旧 N6 768×1024/384×512 6 步 408.008s、8 步 547.661s/E 548s 保留作历史。4 步原生与 4 步 LoRA 均脸部异常，不设默认。白模帧数/画幅不匹配直接报错，不静默裁切；输出目录已有本入口产物拒绝覆盖。证据：`~/Documents/Codex/2026-12-26/new-chat-2/outputs/h3bench_cd/summary.csv`、`h3bench/C/workflow.json`、`h3bench_cd/C2.mp4`；离线测试 `test_h3_ref2va_whitebox.py` 含 C 默认图与实测 C 图逐节点一致、旧 N6/E 显式覆盖兼容。

## 基本链路

```
UNETLoader → LoRA(turbo) → MiniMaxH3SigmaShift(shift_video 12 / shift_audio 3)
→ KSampler(4 步或 8 步, cfg 1.0) → video VAE 解码 + audio VAE 解码
→ CreateVideo → SaveVideo
```

- 图生视频：`MiniMaxH3ImageToVideo`（first_frame / last_frame）。
- 多帧参考：`MiniMaxH3ReferenceToVideo` 的 `ref_images` / `ref_videos` 是 `COMFY_AUTOGROW_V3`；**API workflow 必须用扁平键、0 起始**：
  ```json
  {"ref_images.ref_image_0": ["32", 0], "ref_images.ref_image_1": ["33", 0], "ref_videos.ref_video_0": ["26", 0]}
  ```
  不要写嵌套 `{"ref_images": {"image1": ...}}` 或 `{"ref_videos": {"video1": ...}}`，API 解析器会静默忽略且不报 node error。提示标签 `<Picture 1>` / `<Video 1>` 仍从 1 开始。节点 ID 边界：前八张参考图用 32..39，第九张用空闲 60（避开 ReferenceToVideo 节点 40 的自引用），最多 9 张；超限由 `reference_image_node_ids()` 显式抛 `ValueError`。离线防回归：`cd production_workflow; python -m unittest discover -s tests -v`。
- 运动/深度控制：`MiniMaxH3FunControlNetApply`（见 motion.md）。
- 首尾帧/音频接力：`MiniMaxH3AddGuide`（`positive, latent, frame_idx, vae, audio_vae, image, audio`）。
- 长镜头：`MiniMaxH3ContextWindows`（`context_length / context_overlap / fuse_method / freenoise`）。

## 帧率 / 帧数 / 尺寸

- 帧数必须是 **`17k+5`**：5 秒 = 124 帧；30 秒 = 719/744 帧；14 秒 → 328 帧（13.67 s）。
- 单段硬上限 5.0s 时，24fps 最大合法帧数是 **107 帧 = 4.458s**；124 帧 = 5.167s 已超限。PFW 产线固定用 107，见 `production-pipeline.md`。
- 24 fps（参考视频 30 fps 要先转 24 fps）。
- 宽高必须是 **32 的倍数**：480p 用 `832×480` / `480×832`；720p 用 `1280×704`（1280×720 不合法，要到采样器才报 shape 错，前期的加载时间全白费）。
- 10 秒 = 240 帧；训练范围只到 362 帧（15 秒），719 帧是训练范围外硬跑，实测能撑住但没有保证。

## 参数

| 档位 | 分辨率 | 步数 | LoRA | 备注 |
|---|---|---|---|---|
| 快速验证 | 480p（832×480） | 4 | turbo_4step 1.0 | 5 s ≈ 1 分钟 |
| 常规 | 480p | 8 | turbo_4step 0.7 或 turbo_8step 1.0 | 31 s（6 段）≈ 12 分钟 |
| 高质量 | 1280×704 | 8 | turbo_4step 0.7 | 31 s（6 段）≈ 43 分钟 |
| 高分辨精细 | 1280×704 | 12 | turbo_4step 0.6 | 5 s 就 20 分钟，不推荐 |
| 动作控制 | 576×960 | 8 | turbo_8step 1.0 | 手部稍好 |

**步数 ↔ LoRA 强度配套**：4 步配 1.0，8 步配 0.7（或换 turbo_8step），12 步配 0.6。不配套会糊或过饱和。

实测耗时：
- 5 s 480p 4 步 ≈ 1 分钟；30 s（719 帧）4 步 ≈ 7–9 分钟
- 30 s 480p 8 步（6 段）≈ 12 分钟；720p 8 步 ≈ 42 分 41 秒
- 30 s 720p 8 步的每段 6–8 分钟，第一段最慢（加载模型）
- 328 帧（13.67 s）480×832、8 步、单段 depth + ControlNet：约 18 分 44 秒（RTX 5070 Ti Laptop）

## 多段拼接 / 接力

三种做法：
1. **一个连续镜头**：`MiniMaxH3ContextWindows` 内部切窗融合。
2. **首帧接力**：每段 `MiniMaxH3AddGuide` 的 `image` 接上一段末帧，`frame_idx=0`。保证人物一致；串行跑。
3. **硬拼**：各自从零生成，`ImageBatch` 接画面、`AudioConcat`（direction 只有 `after` / `before`）接音频，最后 `CreateVideo`。人物和音色都对不上——不推荐。

**音频接力**：`AddGuide` 的 `audio` 接上一段尾音。
- 尾音只取 **0.3 秒**。给 1.5 秒会把那句台词再念一遍（注入式条件，不是跳过式）。
- 画面和声音可以同时锚定：`LoadImage` + `LoadAudio` 都挂到 `AddGuide`。
- 音频接力确实生效（音色延续），接缝处基本听不出硬切。
- 如果还听到重复，把锚点压到 0.15 秒，或改用台词结束后的静音段。

## 提示词

- 多主体必须显式声明：`two anime catgirls`、`the silver one on top of the black one`、`both of their faces visible`。不写清会合成一个人（"自己舔自己"）。
- 机位写死（`medium shot from the side`、`high angle from above`、`first person POV`），镜头会跟着走。
- 动作和台词要同时写，别为了塞台词把动作删掉。
- **负向词库**：
  - 去字幕：`subtitles, captions, on-screen text, text overlay, chinese characters, kanji, letters, written words`（中文台词写进 prompt 会被印成字幕）。
  - 去 BGM：`background music, soundtrack, melody, musical instrument, piano, strings, drums, speech, dialogue, singing`；正向写 `only soft breathing and quiet gasps, fabric rustling, room tone`。实测把平均音量从 −30.2 dB 压到 −45.7 dB（降 15.5 dB）。
  - 去马赛克：`censored, mosaic censoring, pixelation, black bars`。
  - 质量：`bad hands, extra fingers, fused fingers, malformed hands, distorted anatomy`。
- 中文台词：H3 的文本编码器是 qwen3vl，中文是强项（实测能听懂）。写 `she speaks mandarin chinese` + `her lips move as she speaks`；口型同步不可靠（开源权重没这个能力，属于闭源 API 的功能）。
- 音频判定只看音量：无对白 −45.7 dB、英文对白 −27.6 dB、中文对白 −20.7 dB。峰值超过 −2 dB 要加限幅。

## 人物一致性

- 只靠文字描述锁不住脸。要固定就上角色 LoRA，或用参考图（`MiniMaxH3ReferenceToVideo` / `AddGuide` 首帧）。
- 多段接力只能保证**每段开头**和上一段接得上；段内可能漂，第三、四段风险最高。
- 用本地 Qwen 产出的正/侧/背 + 面部特写四张参考图喂 `ReferenceToVideo`，镜头绕一圈能出伪 3D 效果；加 `ref_videos.ref_video_0` 可以把动作源一起喂进去（注意上面的扁平键与 0 起始编号）。用户原图只作为锁定输入，不能顶替四件套直接进视频。
- 参考图会盖过控制信号吗？会。控制强度 1.0 会换掉身份/服装；0.8 是折中（见 motion.md）。
- **单张参考图不是身份锁**：2026-12-20 实测 480×832、328 帧、depth ControlNet 0.8 + 8 步 LoRA，成片动作基本跟住，但脸偏年轻/拉长，对同一人 7 张照片的身份均值相似度只有 0.105；背景也被重写成窗边房间并生成黑裤。逐帧 inswapper 后处理后相似度 0.901、帧间一致性 0.399→0.900（见 `face-lock.md`）。要固定身份就出片后锁脸，别指望加一句提示词或重跑一次。**2026-12-27 更正**：该 2026-12-20 旧运行同样因嵌套 `ref_images` 未送达参考图，因此这次旧证据不能用来判断单张参考图在正确接线下的效果；逐帧 inswapper 的量化结果仍有效。

## 音频

- 原生音轨（AAC），和视频一起生成。
- 开源权重没有 lip sync。
- 人声对白 H3 能做，但和口型不对应。
- 2026-12-22 验证：`keep_native_audio=true` 时 H3 原生音轨能准确生成单个中文词（3s 正面真人说“爸爸”，VoiceStudio ASR `--language zh` 复核为“爸爸”），`SaveVideo` 自动带 AAC；口型仍是近似。真人首帧 + 参考图仍会漂脸，随后用 7 张 face_refs 跑逐帧 inswapper（73/73 命中），脚本自动 mux 回原音频。要交付正好 3.000s，可把 73 帧 H3 段截到 72 帧，并用 `alimiter` 压峰值。
- 音量异常：纯动作段平均 −45.9 dB 几乎无声，可提 22 dB 到可听范围（−25.4 dB），峰值压到 −4 dB 左右。

## Wan Animate（动作迁移，本机）

- 模型：Wan 2.2 Animate 14B int8 **17.15 GB**、umt5 文本编码器 5.3 GB、**Wan 2.1 VAE**（2.2 的 VAE 不行，通道数 48 vs 16 报错）、CLIP vision。
- 节点：`WanAnimateToVideo`、`WanAnimate2ToVideo`、`WanAnimate2Cache`、`WanVaceToVideo`。
- **`pose_video` 必须是骨架视频**，给原视频会把画面内容一起搬过去（全身糊成一块）。
- 身份和动作是两个独立通道：`reference_image_strength` 1.0 + `pose_strength` 1.0。
- 参数：480×832、81 帧、16 fps、20 步（8 步可跑）。耗时 20 步 ≈ 22 分钟，8 步 ≈ 9 分钟。
- 实测缺陷：画面**抖动**。逐帧差分（缩放到 240×416）：输入 2.91，Wan 8 步 9.53，Wan 20 步 10.82 → 闪烁是模型自己产生的，和步数无关。插帧/时域平滑只能缓解，解决不了。
- 结论：H3 稳但手不对；Wan Animate 手对但抖。两者各占一头。

## 其它

- `MiniMaxH3FunControlNetApply` 的控制视频经 H3 VAE 做 8 倍空间压缩：480×832 → 潜空间 60×104；手在 480p 只有 40 像素宽 → 5×5 格，21 个关键点塞不进去。这就是手跟不上的根因（详见 motion.md）。
- 本地视觉模型（gemma4:latest / 26B）会和视频抢显存；调用前先 ComfyUI `/free`，或设 `OLLAMA_KEEP_ALIVE=-1`。
- 采样器/节点报错定位：`AudioConcat direction` 只接受 `after`/`before`；`prefix` 要同时作用到图片和视频保存节点（否则找不到输出文件误判失败）。
