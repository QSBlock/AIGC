# AIGC 生产工作流（PFW）

目标：用本机 MiniMax H3 生成 **单段不超过 5 秒** 的镜头，再拼接成片；每一段都支持首尾帧、角色/场景参考、深度动作绑定、可选 LoRA、面部锁定，并由 VoiceStudio 单独配音和混音。

入口：`pfw.py`（用 ComfyUI 的 venv Python 运行；该环境已有 `av`、`PIL`、`cv2`、`onnxruntime-gpu`）。

单角色白模动作复刻另有专用快档：`pfw.py h3-ref2va`（**C 默认**：Ref2VA 原生 6 步、无 Turbo，736×1312，动作参考先缩到 288×512；`--steps 8` 保留为 E 回退。见文末「2026-12-27 H3 Ref2VA 单角色白模动作复刻默认方案」）。

```powershell
$PY = 'C:\Users\USERNAME\AppData\Local\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\.venv\Scripts\python.exe'
& $PY C:\Users\USERNAME\AIGC\production_workflow\pfw.py check
```

## 八段流水线

```
角色原图 ──本地 Qwen-Image-Edit──> 白底全身 fullbody ──Qwen + Multiple-angles/Lightning──> front/side/back 三视图 ──本地 Qwen-Edit──> face 面部特写（先角色后场景）
360 全景 ──pano 取景──> 固定机位视角图        多角度场景照片 ──> scene.views
场景视角 + 角色视图 ──Qwen edit──> 每段 first.png / last.png  （首尾帧导入）
动作参考视频 ──MoGe──> 灰阶深度视频（107 帧）
first/last + 角色/场景参考 + 深度 + LoRA ──MiniMax H3──> 4.458s 静音段
静音段 ──YuNet + ArcFace + inswapper──> 面部锁定段
每段 voice_text ──VoiceStudio/OmniVoice──> 逐段语音（音色克隆在阶段一配置）
所有段 + 整条语音时间线 ──FFmpeg──> final.mp4
```

| 阶段 | 工具 / 模型 | 输出 | 说明 |
|---|---|---|---|
| 角色锁定（特定角色必做） | 本地 `qwen-image-edit-2509-Q3_K_M.gguf` + `Qwen-Edit-2509-Multiple-angles.safetensors` + `Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors` | `fullbody.png + front/side/back.png + face.png` | 先 edit 补白底全身（半身原图不可直接进）；再一次一视角出三视图（默认 4 步 Lightning + cfg 1.0，约 45–50 秒/张）；再从 front 用本地 Qwen-Edit 出 face 特写；四件套验收后才做场景/视频 |
| 场景取景 | `pwlib/pano.py` | 8 个 yaw 的 `view_*.png` | 等距柱状 360 全景 → 透视视角 |
| 关键帧 | Qwen-Image-Edit 2509（1–3 张图）+ `qwen_2.5_vl_7b_nvfp4` | 每段首尾帧 | 第一张图决定输出画布；建议第一张放场景视角，第二张放角色 |
| 深度提取 | `moge_3_vitl_fp16.safetensors` | 107 帧深度 mp4 | MoGe-3 vitl，resolution 9，refine 2 |
| 动作绑定 | `minimax_h3_fun_controlnet_union_pruned_int8_convrot` | H3 ControlNet | strength 0.8，0→1 |
| 生成 | `minimax_h3_fl2va_pruned_w6a8` + H3 LoRA | 480×832 / 24fps 段 | `ReferenceToVideo` + 两个 `AddGuide`（首帧 0、尾帧 -1）+ depth |
| 面部锁定 | YuNet + ArcFace + `inswapper_128.onnx` | `face.mp4` | `_facefix/h3_faceswap_video.py`，支持多参考照片均值 |
| 配音 | VoiceStudio 0.6.0 / OmniVoice | 每段 wav | 支持 `voices clone` 与 `speak` |
| 拼接 | FFmpeg | 成片 | 逐段 pad/trim 语音，拼接后统一转码 |

## 5 秒规则

H3 的帧数必须是 `17k+5`。24fps 下：

- `107` 帧 = **4.458s** ← 生产默认值，严格 ≤5s
- `124` 帧 = 5.167s → 超过 5s，本流程不允许

所以 `segment_frames` 默认 107，`frames` 也只能是 5/22/39/56/73/90/107。若一定要正好 5.000s，只能生成 124 帧再剪掉最后 4 帧；那会破坏“真实尾帧”锚点，本版本没有启用。需要 120 帧输出时请把该逻辑作为单独的后期步骤处理。

## 目录

```
production_workflow/
  pfw.py                       # CLI 入口
  pwlib/
    common.py                  # 路径、ffmpeg/ffprobe、trim、抽帧、上传到 ComfyUI input
    comfy.py                   # /prompt + /history 客户端
    project.py                 # project.json 校验/合并默认值
    h3.py                      # H3 分段 workflow 构建（多参考/AddGuide/深度路线）
    h3_ref2va.py               # 单角色白模动作复刻默认（E 接线、原生 Ref2VA、6步、无 Turbo）
    moge.py                    # MoGe 深度 workflow
    edit.py                    # Qwen-Image-Edit 2509 workflow / 角色三视图
    pano.py                    # 360 全景透视取景
    voice.py                   # VoiceStudio CLI + 音频 pad/trim/concat
    pipeline.py                # 阶段编排与恢复
    assemble.py                # 拼接 + 混音
  projects/
    smoke_dance/               # 冒烟测试项目（现有 H3 舞蹈素材）
  visual_workflows/            # ComfyUI 可打开的 UI 图工作流与预览截图
  _smoke/                      # 功能自测产物
  tests/                       # 离线防回归测试（不连接 ComfyUI、不提交任务）
```

## project.json

完整示例见 `projects/smoke_dance/project.json`。路径可写相对 `project.json` 的路径。

```json
{
  "width": 480, "height": 832, "fps": 24, "segment_frames": 107, "seed": 20261221,
  "h3": {
    "steps": 8,
    "turbo_lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    "turbo_lora_strength": 1.0,
    "control_strength": 0.8,
    "extra_loras": []
  },
  "character": {
    "video_refs": ["assets/character/front.png", "assets/character/side.png", "assets/character/back.png"],
    "face_refs": ["assets/face/01.png"],
    "face_lock": true,
    "extra_loras": [{"name": "character_lora.safetensors", "strength_model": 0.8, "strength_clip": 0.8}]
  },
  "scene": {"views": ["assets/scene/view_yaw+000_pitch+00.png"]},
  "voice": {"engine": "omnivoice", "voice": "MyVoice", "language": "zh", "speed": 1.0,
            "clone_from": "", "clone_name": "", "clone_text": ""},
  "segments": [
    {
      "id": "s01",
      "prompt": "H3 prompt ... <Picture 1> ...",
      "first_frame": "assets/frames/s01_first.png",
      "last_frame": "assets/frames/s01_last.png",
      "motion_video": "assets/motion/s01.mp4",
      "motion_start_frame": 0,
      "voice_text": "这一段要念的台词。",
      "seed": 20261221
    }
  ],
  "assemble": {"output": "final.mp4", "bgm": "", "bgm_volume": 0.2, "voice_volume": 1.0}
}
```

字段要点：

- `character.video_refs`：送进 H3 `ReferenceToVideo` 的角色图（建议三视图）；`character.face_refs`：送进 inswapper 的照片（可同组，也可更多张）。
- `scene.views`：固定场景参考；会接在角色图后面进入 H3；`pano` 是原始全景路径，仅作记录。
- `segments[].ref_images`：该段额外参考图，排在最后。
- **H3 prompt 的 `<Picture N>` 顺序固定为**：角色 `video_refs` → 场景 `views` → 该段 `ref_images`。首尾帧通过 `AddGuide` 另行锚定，不占用 Picture 编号。
- **H3 参考输入 API 接线（2026-12-27 修复）**：`MiniMaxH3ReferenceToVideo` 的 `ref_images` / `ref_videos` 是 `COMFY_AUTOGROW_V3`，提交给 `/prompt` 的 API workflow 必须用扁平键 `ref_images.ref_image_0`、`ref_images.ref_image_1`…和 `ref_videos.ref_video_0`…，从 0 开始；提示词里的 `<Picture 1>` / `<Video 1>` 仍从 1 开始。嵌套字典会被 ComfyUI 静默丢弃，且不会报 node error。
- `segments[].motion_video` + `motion_start_frame`：取第 N 帧起的 107 帧做 MoGe 深度；也可以直接给 `depth_video`（会从第 0 帧裁到 107 帧）。
- `segments[].last_frame` 可省略；但若下一段没写 `first_frame`，会自动继承上一段尾帧（同一镜头连续接龙）。
- `h3.extra_loras` / `character.extra_loras` / `segments[].extra_loras`：三个位置都会叠加；格式 `{"name": "...safetensors", "strength_model": 0.8, "strength_clip": 0.8}`。turbo LoRA 始终先加载。4 步只能配 4-step LoRA，8 步只能配 8-step LoRA，配置校验会拦截混配。
- `h3.keep_native_audio=false`：H3 只输出画面；声音由 VoiceStudio 单独生成。若要保留 H3 原生音轨可设 true。
- `voice.voice` 可以写已有音色名（如 `Shorekeeper`）；`voice.clone_from` + `voice.clone_name` 会在首次配音前自动 clone；参考音频的台词建议写进 `voice.clone_text`，否则 VoiceStudio 会自行 ASR（中文短样本可能识别不准）。
- `assemble.bgm` 可选背景音乐（自动循环、裁到总时长、最后 1 秒淡出；与语音按 `voice_volume` / `bgm_volume` 用 FFmpeg `amix` 混合）；空串则只混语音。
- 5 秒约束由 `segment_frames` / `frames` 的 `17k+5` 与 ≤120 帧校验强制。

## 常用命令

以下先用 `$PY` 指向 ComfyUI venv Python：

```powershell
# 环境检查：ComfyUI 是否启动、关键节点是否存在
& $PY .\pfw.py check

# 360 全景取景（输出尺寸按最终画幅来，竖屏 9:16 用 720x1280）
& $PY .\pfw.py pano --pano .\assets\room_pano.png --out-dir .\assets\scene_views `
  --yaws 0,45,90,135,180,225,270,315 --hfov 90 --width 720 --height 1280

# 特定角色硬流程（2026-12-28）：先角色后场景。
# 1) 原图是半身/姿势/带背景：先本地 Qwen-Edit 补白底自然站立全身
& $PY .\pfw.py edit --lightning --images .\assets\hero_source.png `
  --prompt "Same character, full body head to shoes, natural standing pose, arms down, pure white background, clean 2D anime, no text, no props." `
  --out .\assets\character_lock\hero\fullbody.png --seed 20261228
# 2) 三视图（默认 Lightning 4 步，约 45–50 秒/张）
& $PY .\pfw.py character --base .\assets\character_lock\hero\fullbody.png --out-dir .\assets\character_lock\hero
# 3) 面部特写（本地 Qwen-Edit，四件套之一；之后才生成场景/视频）
& $PY .\pfw.py edit --lightning --images .\assets\character_lock\hero\front.png `
  --prompt "Same character face close-up, head to collarbone, white background, neutral expression, crisp eyes, preserve face, hair, eye color and collar; clean 2D anime cel shading; no text, no watermark, no new accessories." `
  --out .\assets\character_lock\hero\face.png --seed 20261228
# 旧 20 步档（无 Lightning）：约 5 分钟/张，需要更多细节时用
& $PY .\pfw.py character --base .\assets\hero_full.png --out-dir .\assets\character `
  --no-lightning --steps 20 --cfg 4.0

# 首尾帧合成（第一张决定画布；场景图在前、角色图在后）
& $PY .\pfw.py edit --images .\assets\scene_views\view_yaw+000_pitch+00.png .\assets\character\front.png `
  --prompt "Picture 1 is the fixed scene. Place the character from Picture 2 into Picture 1 ... preserve face, hair, outfit; natural full-body stance; same lighting; no text." `
  --out .\assets\frames\s01_first.png --steps 20 --cfg 4.0

# 动作视频 → 深度（会自动裁 107 帧）
& $PY .\pfw.py depth --video .\assets\motion\s01.mp4 --out .\build\depth\s01.mp4 --frames 107

# 只跑某一段的某几个阶段
& $PY .\pfw.py segment --project .\projects\myfilm\project.json --id s01 --stage depth h3 face

# 全流程（已有产物自动跳过）
& $PY .\pfw.py run --project .\projects\myfilm\project.json --stages depth,h3,face,voice,assemble

# 只重做配音 + 拼接
& $PY .\pfw.py run --project .\projects\myfilm\project.json --stages voice,assemble --force

# 质检：逐帧亮度突变/过暗/过亮帧（h3 与 face 阶段也会自动生成 qc_*.json）
& $PY .\pfw.py qc --video .\build\segments\s01\h3.mp4 --jump-threshold 0.28

# 单独音色克隆 / 单独试音
& $PY .\pfw.py voice-clone --name hero_zh --audio .\assets\voice_ref.wav --language zh
& $PY .\pfw.py voice-speak --voice hero_zh --text "测试一句台词。" --out .\build\test.wav
```

阶段顺序：`depth → h3 → face → voice → assemble`。所有阶段可单独运行；`segment` 默认跑 `depth h3 face`。

## 关键实现说明

- H3 段 workflow：`UNETLoader → LoraLoader(turbo) → 额外 LoRA → SigmaShift → FunControlNetApply(depth)`；`ReferenceToVideo` 接角色/场景参考（API 键：`ref_images.ref_image_0..N`，0 起始）；`AddGuide` 依次把 first_frame 锚在第 0 帧、last_frame 锚在 -1 帧；`KSampler → VAEDecode → CreateVideo → SaveVideo`。首尾帧和参考图用 `LoadImage`，深度用 `LoadVideo → GetVideoComponents`。
- **H3 提示词要求（重要）**：107 帧 / 4.46s + 深度控制时，短提示词会让 H3 在一段帧里退化成深度图风格（黑背景、灰衣）。实测短版/只加一句 style guard 仍出现，原版 3,000+ 字符六段式提示词（明确 live-action/full-color、场景外观、每段时间动作）在 8 步 + 2 参考 + AddGuide 首尾帧下 QC 通过、全彩稳定。PFW 对少于 `h3.min_prompt_chars`（默认 1800）字符的 prompt 打印 PROMPT WARN；可参考 `projects/smoke_lock_2ref/project.json` 的完整 prompt。不要只写一句“人物在房间里跳舞”。
- 分段静音：H3 输出默认不带音轨；最终由 VoiceStudio 音轨统一混入。生成配音之前不要启动高显存任务——VoiceStudio 与 H3 不要同时占用 12GB 显存；流水线默认先 H3/face 再 voice。
- 质检：每段 H3 与 face 后都会计算逐帧平均亮度（`pwlib/qc.py`），把黑帧/过亮帧/相邻帧亮度跳变 > 0.28 的帧写入 `qc_h3.json`/`qc_face.json`；`pfw.py qc` 可单独检查。它只报告不自动重跑，提示需要换 seed 或检查参考/控制素材。
- 语音时间线：每段原始 TTS 用 `apad,atrim` 精确对齐到该段 `frames/fps` 秒；拼成 `build/voice/timeline.wav`。台词过长会在段尾被裁，`voice` 阶段会打印警告；可调 `speed` 或缩短文本。
- 拼接收尾：FFmpeg concat 后统一转 H.264 CRF15 / yuv420p / 24fps，音频 AAC 192k 48kHz，`-shortest`，`+faststart`。
- 与旧资产的关系：H3 生成用 `C:\Users\USERNAME\AIGC\production_workflow\projects\...` 的新目录；面部脚本仍是 `_facefix\h3_faceswap_video.py`，但已支持 `--refs`，流水线会传项目里的 `face_refs`，不再写死 `wyh` 目录。

## VoiceStudio 已知坑

- 本机 VoiceStudio 是 Electron 壳 + 本地 3900 后端，CLI 是 `resources\cli\voicestudio.exe`；直接运行 `speak` 时首次会尝试访问 HuggingFace 列仓库模板，网络超时会 HTTP 500 `ConnectTimeout`。
- 解决：启动后端前设 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`。`pwlib/voice.py` 已自动设置；遇到 500 会先 `voicestudio stop` 再带离线环境重试一次。
- 实测样例：`voice=Shorekeeper`、`language=zh`、`engine=omnivoice` → 3.65s 语音（24kHz 单声道 PCM），首次含模型加载约 98s；合成很快，耗时主要在启动/水印/固定开销。
- 在 H3 跑之前先 `voicestudio stop` 释放显存；`pfw run` 的顺序已把 voice 放在最后。

## 已跑通的冒烟结果（2026-12-21）

- `projects/smoke_dance`：1 段、107 帧、480×832、24fps、4 步 + 4-step LoRA；首帧/尾帧用 AddGuide 锚定（与原图 MAE 8.45 / 6.81），H3 输出 107 帧、4.458s、无音轨；其余步骤均走流水线命令。
- MoGe 107 帧：输出 107 帧 480×832，深度图人物/衣服轮廓完整。
- 面部锁定：7 张照片 → `face.mp4`，107/107 帧检出。
- VoiceStudio：`Shorekeeper` 合成 4.86s 中文语音（超出 4.458s 段尾被裁并警告），语音时间线 4.458s；`final.mp4` 音视频均 4.458s、H.264/AAC、24fps。
- Qwen-Image-Edit 2509：4 步冒烟出图成功（880×1184，输入 566×795 的半身照），证明 workflow 可用；挂 Multiple-angles LoRA 后 4 步会出现五官扭曲，改 20 步得到干净的侧脸参考图；**角色三视图整套已用全身照 `wyh/03.png` 生成成功**：`front/side/back.png` 均 672×1568，白底全身、服装/人物一致（见 `projects/smoke_dance/assets/character_sheet/three_view_sheet.jpg`）。
- 注意：`qwen_2.5_vl_7b_fp8_scaled.safetensors` 在本机是坏文件（约 10MB，ComfyUI 报 `Tensor 'lm_head.weight' extends past the end of the file`），已改用 `qwen_2.5_vl_7b_nvfp4.safetensors`（5.69GB）。
- 两段拼接工具测试：同一 107 帧段重复两段 + 静音时间线 → 214 帧、8.917s、音视频对齐；真实两段不同镜头的接龙待项目素材。
- 最终混音：语音 + 循环 BGM（2s 正弦测试音，volume 0.2）混入 4.458s 成片成功；单语音音量调节（0.8）也通过，音视频时长一致。
- **多参考 + 首尾帧 + 深度 + 8 步稳定冒烟**：`projects/smoke_lock_2ref` 用角色正面 + 场景参考、AddGuide 首尾帧、MoGe 深度、8 步 8-step LoRA，配 3,095 字符详细 H3 prompt；QC 通过（`dark_background_frames=[]`、`luma_jumps=[]`），全彩稳定；随后 face+voice+assemble 成片 4.458s，见 `final.mp4`。
- **短 prompt 对照**：同一流程用 1,300–1,600 字符短 prompt/风格 guard、改 seed、换灰底深度都仍出现黑背景/灰衣（QC 的 dark_background_frames/jumps 抓到）；说明 107 帧深度控制段必须给足详细内容。三视图底图生成成功、四参考版 4 步也出现灰衣，仅作结构验证，不推荐短 prompt。

## 2026-12-25 三视图提速（Qwen-Image-Edit 2509 Lightning 4 步）

- 模型：`Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors`（849,608,296 字节，来自 `lightx2v/Qwen-Image-Lightning`），与 `Qwen-Edit-2509-Multiple-angles.safetensors`（0.8）串联；4 步 / cfg 1.0 / euler-simple。
- 实测（同一张 832×1216 原创角色参考图，seed 20261225）：front 50s、side 45s、back 47s，合计 **2 分 24 秒**；原 20 步 cfg 4 为 16 分 10 秒，端到端约 **6.7 倍**。
- 质量：正面几乎 1:1，侧面/背面主服装与配色保持；背面工装口袋甚至更完整。残留问题同 20 步档：侧面/背面发夹消失、背面围巾与腰带左右镜像。
- 命令：`character` 现在默认即 4 步 Lightning（steps 4 / cfg 1.0 / Lightning 1.0）；回退旧 20 步档用 `--no-lightning --steps 20 --cfg 4.0`。
- 之前"挂 Multiple-angles 后 4 步五官扭曲"是**没有叠 Lightning LoRA** 的情况；叠 Lightning 后 4 步可用。对比样本：`projects/qwen_lightning4_test`、`projects/qwen_20step_vs_4step.jpg`。

## 实测案例：动漫角色动作复刻（2026-12-21）

- 输入是半身动漫图，没有全身三视图：用 Qwen-Image-Edit 2509 先补全为全身立绘 `assets/hero_fullbody.png`（白底；下半身的长深蓝裙、白袜、蓝鞋为模型补全），再生成首帧 `assets/keyframe_s01_first.png`（粉心舞台）。
- 参考视频 1080×1620、30fps、14.03s；转 24fps 得 337 帧，按 `90+90+90+73` 拆 4 段（最后一段多生成 6 帧并复制尾帧，成片剪掉 6 帧对齐 337 帧）。
- 逐段参数：576×864、8 步 + 8-step turbo、ControlNet strength **0.6**、首帧 AddGuide、角色+场景共 2 参考、每段 3100+ 字符详细 prompt；s02-s04 的首帧取上一段末帧。
- 成片：[final.mp4](<C:\Users\USERNAME\AIGC\production_workflow\projects\anime_blue_dance\final.mp4>)（576×864、24fps、337 帧、14.04s、静音）。4 段 QC 均通过（无灰帧、无黑底、无亮度跳变）。对比参考帧见 `build/ref_vs_final.jpg`。
- 经验：动漫角色用 0.8 深度控制会在开头出现灰白/黑底帧，降到 **0.6** 后全彩稳定；动作跟随变松一些（例如参考 6s 的举高臂变成手靠近头），但整体节奏/姿态可辨。Qwen-Image-Edit 2509 不能可靠地把“图片 2 的角色姿势”迁给图片 1，它保持图片 1 的姿态；本测试改用“AI 全身立绘 + H3 首帧 + 深度控制”完成。

## 当前边界（下一步）

- LoRA 接入已支持（项目配置里填 `extra_loras`），H3 角色/风格的**LoRA 训练**流程尚未制作；可先用现有 H3 LoRA 或把外部训练好的 LoRA 放进 `models/loras`。
- 首尾帧目前来自人工/外部关键帧（可用 `edit` 命令生成）；还没有自动分镜和自动选关键帧。Qwen 双图关键帧合成时，如果 Picture 1 场景图里有旧人物，2509 会优先保留原人物脸；需要干净的无人场景底图（先 `edit` 提示 remove the person / empty room）或无人场景照片。
- “面部重绘”目前是 inswapper 身份锁定；成片脸部清晰度可后续接 CodeFormer/GFPGAN 或 2× 超分。
- 三视图是 Qwen-Image-Edit + Multiple-angles LoRA（20 步与 4 步 Lightning 均已验证单视角）；还没接 SAM3D 3D 角色转面，3D 方案作为可选替代。
- 拼接默认硬切；同镜头跨段依靠“上一段尾帧 = 下一段首帧”接龙，尚未自动做 xfade。
- 音画对位是“每段配音对齐段长”，不是逐字 lip sync；H3 开源权重本身没有可靠 lip sync。

## 2026-12-27 H3 ReferenceToVideo 参考接线修复（重要）

**根因（本机 ComfyUI 0.45.6 解析器复现）**：`MiniMaxH3ReferenceToVideo` 的 `ref_images` 与 `ref_videos` 在 `/object_info` 中都是 `COMFY_AUTOGROW_V3`。API 格式必须提交扁平键 `ref_images.ref_image_0`、`ref_images.ref_image_1`…及 `ref_videos.ref_video_0`…（从 0 开始）；旧脚本提交的嵌套 `{"ref_images": {"image1": ...}}`、`{"ref_videos": {"video1": ...}}` 会被解析器静默丢弃。提示词标签 `<Picture 1>` / `<Video 1>` 仍从 1 开始，和 API 键编号是两套规则。

- 已修复入口：`pwlib/h3.py`（PFW 分段及深度控制流）、`projects/previz_h3_01/run_h3_previz.py`、`projects/previz_h3_ref2va_01/run_h3_ref2va.py`、根目录 `h3_dance_submit.py`。采样参数、模型、分辨率、帧数和种子未改。
- 离线防回归：在 `production_workflow` 目录运行 `python -m unittest discover -s tests -v`；测试覆盖 PFW、两轮白模脚本和 `h3_dance_submit.py`，同时断言 ControlNet / AddGuide 接线与采样参数保持原样。
- 旧结论失效（保留历史产物，不覆盖）：2026-12-26 的 14 秒白模严格对照与 5 秒 Ref2VA A/B 中，4 张参考图和 1 段白模视频实际都未到达 H3 节点，因此它们的“景别/舞台/角色首帧漂移/关键斜举丢失”等参考服从度结论撤回，不作为 H3 R2V 能力上限或与 Seedance 公平比较的依据。此前经由旧 `pwlib/h3.py` 生成的深度控制分段也存在参考图未送达的问题；ControlNet 和 AddGuide 的接线本身正常，相关深度效果需用修复后的脚本重跑后再评价。旧 `h3_dance_workflow.json` 及项目内旧 `workflow.json` 仅作历史留档，不要直接复用。
- 修复后实测（证据在 `~/Documents/Codex/2026-12-26/new-chat-2/outputs/` 的 `ref2va_fixed_api.json`、`H3_fixed.mp4`、`motion_AB.mp4`）：任务 `TASK_ID`，沿用原 Ref2VA 仅改接线和输出名；`ref2va` 权重、768×1024、124 帧、24fps、25 步、cfg 1.0、`res_multistep/simple`、seed `20261227`，4 图（`ref_image_0..3`）+ 1 视频（`ref_video_0`），耗时 4002 秒；成片 768×1024 / 124 帧 / 24fps / 5.166667s。面部、发饰、斜挎带、景别、换手和斜举明显改善；手指角度与时序仍有偏差；第 3 秒提示词与白模左右动作互相矛盾；深度控制路径尚未在修复接线后重跑。
- 节点 ID 边界（2026-12-27 补充）：前八张参考图保留 `LoadImage` ID 32..39；第九张改用空闲 ID 60，避开 `ReferenceToVideo` 自身的 40、`AddGuide` 的 41/42 与负向编码 43，避免自引用。正式构建器和两个白模脚本对超过节点上限 9 张参考图显式抛出 `ValueError`；离线测试覆盖 9 张来源均为正确 `LoadImage`、无自环，以及 10 张拒绝。

## 2026-12-27 H3 Ref2VA 单角色白模动作复刻默认方案（C 默认 / E 接线）

本方案是**单个角色 + 白模参考视频**的本机快速动作复刻默认档；原来 `fl2va + turbo + AddGuide + 深度` 多参考分段路线不变。代码在 [h3_ref2va.py](<C:/Users/USERNAME/AIGC/production_workflow/pwlib/h3_ref2va.py>)，入口是 `pfw.py h3-ref2va`。优化 **C 版**只调整默认输出画幅和动作参考预缩放：**736×1312**、参考短边 **288**（736×1312 按比例在 32 像素网格落到 **288×512**），其余仍是 E 接线、原生 Ref2VA **6 步**无 Turbo/LoRA、cfg 1.0、`res_multistep/simple`、24fps。`--steps 8` 保留 E 回退。

C 版实测使用 141 帧；**141 帧是测试长度，不是生产强制长度**。入口默认仍是 124 帧，任意合法 `17k+5` 帧数可显式传入。C 基准同 141 帧、同 3 图（正面/背面/脸部特写）、同种子：旧生产 **791.72s**，C **624.08s / 复测 665.31s**，用户肉眼未见明显差异；C+D（加显存预留）复测 653.17s / 641.42s，没有稳定收益，因此不修改显存预留。证据：[h3bench_cd/summary.csv](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/outputs/h3bench_cd/summary.csv>)、[h3bench/summary.csv](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/outputs/h3bench/summary.csv>)、[C/workflow.json](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/work/h3bench/C/workflow.json>)。

素材具备时，**优先用三张角色图**：正面 + 背面 + 脸部特写。由于入口保留原 `--stage` 槽位，三图命令用 `--front 正面 --back 背面 --stage 脸部特写`，参考顺序为 **front → back → face**，对应 `<Picture 1>/<Picture 2>/<Picture 3>` 和节点 32/34/35。只有正面 + 舞台时仍可 `--front --stage`；可选 `--side`、`--extra-ref` 继续可用，其他合法图数（2–9）保持兼容。

```powershell
$PY = 'C:\Users\USERNAME\AppData\Local\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\.venv\Scripts\python.exe'
& $PY .\pfw.py h3-ref2va `
  --prompt-file .\prompt.txt `
  --front .\front.png --back .\back.png --stage .\face.png `
  --video .\whitebox_736x1312_24fps_124.mp4 `
  --out-dir .\runs\c_three_view_01
```

### 默认值（不传覆盖参数时）

| 项 | 默认 |
|---|---|
| 模型 | `minimax_h3_ref2va_pruned_w6a8.safetensors`；**无 Turbo / 无 LoRA** |
| 采样 | **6 步**、cfg 1.0、`res_multistep` / `simple`、seed `20261227`、shift_video 12 / shift_audio 3 |
| 输出 | **736×1312**、124 帧、24fps、5.167s、静音 |
| 参考 | 优先三图：正面 `<Picture 1>` + 背面 `<Picture 2>` + 脸部特写 `<Picture 3>` + 白模 `<Video 1>`；舞台/额外图按兼容顺序接入 |
| 接线 | `ref_images.ref_image_0..N`、`ref_videos.ref_video_0` 扁平键、0 起始；提示标签仍 1 起始；最多 9 张 |
| 动作参考预缩放 | 节点 27 `ImageScale`，`area`、默认由 `ref_short_edge=288` 按输出比例得到 288×512、`crop=disabled`，之后才进 `ReferenceToVideo` |
| 负向提示 | 空串；仅保留 `CLIPTextEncode` 接线以匹配原 E/N6 图 |

默认图与 Codex 的 [C 图](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/work/h3bench/C/workflow.json>) 在传入该图的 141 帧和三图后逐节点一致。旧预设继续兼容：旧 N6 通过显式 `--width 768 --height 1024 --ref-short-edge 384`（6 步）可逐节点复现 `H3_N6_turn.json`；旧 E 同样加 `--steps 8` 可复现 `h3_opt_E.json` / `H3_E_turn.json`。

### 显式覆盖

- 默认 `--steps 6`；`--steps 8` 回到 E 原生 8 步基线；`--steps 15` / `--steps 25` 仍可选；任何步数都保持原生 Ref2VA、无 Turbo/LoRA。
- `--width/--height`、`--fps`、`--frames`、`--seed`、`--cfg`、`--sampler`、`--scheduler`、`--shift-video`、`--shift-audio`、`--ref-short-edge`、`--ref-image-size`、`--negative-prompt` 均保留显式值。C 只是默认值，旧 N6/E 画幅与参考尺度通过显式参数仍然完整可用。
- 多图可选：`--side`、`--back`、可重复的 `--extra-ref PATH`。参考顺序固定为 **front → side → back → stage → extra**；三图优选时 `--back` + `--stage 脸部` 得到 front → back → face。prompt 的 `<Picture N>` 按实际接线数量校验；最多 9 张，超过显式报错。
- 视频参考缩放：默认短边 288 自动按输出画幅算 32 像素对齐尺寸（736×1312 → 288×512）；显式改宽高时按比例重算，例如 768×1024 + 短边 384 → 384×512；不能整除时取最近的 32 倍数近似，始终 `crop=disabled`，不裁切。`--ref-short-edge` 可改默认短边。
- 提交前检查白模视频的帧数、fps、画幅：默认要求 124 帧、24fps、与输出同画幅；不匹配会直接报错，不静默裁剪或改速。可变帧数仍支持 `17k+5`；141 帧测试不会强制到其他项目。
- 输出目录必须是新目录（或至少没有本入口的产物）；已有 `workflow.json` / `video.mp4` 等会拒绝覆盖。`--prompt` 与 `--prompt-file` 二选一。
- `pfw.py check` 与原有入口继续走既有 ComfyUI 默认端点（`127.0.0.1:8188`；需要时用 `PFW_COMFY_URL` 显式覆盖），本预设没有另写临时端口为默认。

### 耗时与验收边界（2026-12-27）

- **C 默认（141 帧）**：旧生产同素材 **791.72s**；C **624.08s**，C2 **665.31s**；C+D 复测 **653.17s / 641.42s**，无稳定收益，保持默认显存设置不预留。用户肉眼未见 C 与旧生产明显差异；C 的优化来自参考预缩放 288×512，不是步数或显存预留。
- 历史 N6 证据保留：全转身 + 遮脸换手任务 `TASK_ID`，同种子同素材、除输出名前缀外仅把步数从 8 改为 6；**无缓存 6 步 408.008 秒，8 步 547.661 秒**。旧 N6 使用 768×1024、384×512 预缩放，现已不是默认，但显式覆盖可以复现。历史 E 正面测试 476.636 秒、E 全转身无缓存 548 秒。
- **4 步结论**：原生 4 步与 4 步 LoRA 均出现脸部异常，未设为默认；需要更快试跑时先人工核脸。
- 上限：单角色；不承诺精确场景/布景还原，不承诺逐拍手势角度，不保证多角色，也不从单个转身样本外推所有镜头。15/25 步可换质量但更慢；25 步先前同配置基准约 4002 秒（无参考编码缓存时）。
- 证据与全组 A–E 数据见 [H3_presets.md](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/outputs/H3_presets.md>)；旧成片 `h3_opt_E.mp4`、`H3_E_turn.mp4`、[H3_N6_turn.mp4](<C:/Users/USERNAME/Documents/Codex/2026-12-26/new-chat-2/outputs/H3_N6_turn.mp4>) 同目录；C 基准成片 `outputs/h3bench/C.mp4`、`outputs/h3bench_cd/C2.mp4`。

### ComfyUI 画布版（可视化，2026-12-27）

[visual_workflows/h3_ref2va_whitebox_c_736x1312.json](<C:/Users/USERNAME/AIGC/production_workflow/visual_workflows/h3_ref2va_whitebox_c_736x1312.json>) 是 C 默认三图 + 视频配置的 **ComfyUI UI 图工作流**（17 个运行节点 + 1 个 MarkdownNote，19 条连线，5 个分组）。同一份文件已放入本机 `ComfyUI/user/default/workflows/`，在 ComfyUI 的工作流列表刷新后即可按名字 `h3_ref2va_whitebox_c_736x1312` 打开，无需重启；在插件工作流面板里它显示为“未提取”，不影响在 ComfyUI 画布直接编辑和运行。预览见 [h3_ref2va_whitebox_c_736x1312_preview.png](<C:/Users/USERNAME/AIGC/production_workflow/visual_workflows/h3_ref2va_whitebox_c_736x1312_preview.png>)。

画布里直接带 C 值：`736×1312 / 124 帧 / 24fps / 6 步 / CFG 1.0 / res_multistep-simple`；节点 27 `ImageScale(area, 288×512, crop=disabled)`；三个 `LoadImage` 为正面/背面/脸部（节点 32/34/35，对应 `<Picture 1/2/3>`），`LoadVideo` 为本机已有的 124 帧白模（`<Video 1>`）；KSampler 的 `control_after_generate` 固定为 `fixed`。这些只是画布上的模板值，换素材时直接改加载节点；改帧数保持 `17k+5` 并同步换同帧数视频。经 ComfyUI 0.45.6 / 前端 1.61.16 导入与重新加载校验：`graphToPrompt` 对原 API 图 17 个节点的输入逐项一致，再加载后仍一致；没有提交生成任务。该图是单段默认图；22.25s 完整版仍由项目脚本分四段，把每段当作本图再加首帧锚点。

离线防回归（不连 ComfyUI、不提交任务、不上传）：

```powershell
cd C:\Users\USERNAME\AIGC\production_workflow
& $PY -m unittest discover -s tests -v
```

[test_h3_ref2va_whitebox.py](<C:/Users/USERNAME/AIGC/production_workflow/tests/test_h3_ref2va_whitebox.py>) 覆盖 **C 默认值/默认图**、**C 实测图逐节点一致**、**旧 N6 与旧 E 显式覆盖逐节点兼容**、**首选 front/back/face 三图顺序**、**`--steps 8` E 回退**、15/25 步、141 帧可变长度、画幅/采样覆盖、参考缩放、多图顺序与 9 张上限、10 张拒绝、提示标签越界拒绝、白模参数不匹配拒绝及输出目录不覆盖。本轮全量离线测试为 **28 项通过**。

## Qwen 角色快档（2026-12-29）

全身补全和面部特写用单图 `pfw.py edit --lightning`（Lightning 1.0，4 步，CFG 1，不挂多角度 LoRA）。标准 `character_lock/<角色>/fullbody.png` 和 `face.png` 路径在单图且未指定步数、CFG 或 LoRA 时自动启用。需要精修时只重做不合格的那一张，用 `--no-lightning --steps 20 --cfg 4`。其他通用编辑保留 20 步。

三视图仍用 `pfw.py character`，正面、侧面、背面逐张生成。只在三视图阶段使用 Multiple-angles 0.8。全身图先检查鞋和比例，特写对照原图检查五官和发型。若长时间停在第一步前，先检查系统提交内存和其他推理任务，避免反复提交。
