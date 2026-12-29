# PFW 多阶段成片流水线（本机 2026-12-21）

入口：`C:\Users\USERNAME\AIGC\production_workflow\pfw.py`；完整说明 `README.md`。用 ComfyUI venv Python 运行，H3 需 ComfyUI 在 127.0.0.1:8188 启动。

> **2026-12-28 特定角色硬门禁**：任何特定角色任务先本地 Qwen-Image-Edit 做 `fullbody → front/side/back + face` 四件套并验收，再生成场景、进视频。`character.video_refs` 按 front→side→back→face 四张接线并更新 prompt 的 `<Picture N>`；半身原图先 `edit` 补全身。禁止 Seedream/Cogview/文生图补角色。云端遇版权/策略错误立即转本地 H3/PFW，不重试云端。详见 `SKILL.md` §0 与 `motion.md`。

## 阶段与命令

`depth → h3 → face → voice → assemble`，产物全部在项目 `build/`；`run` 默认跳过已存在且帧数正确的文件，`--force` 重做所选阶段。

```powershell
$PY = '...\ComfyUI\.venv\Scripts\python.exe'
& $PY pfw.py check
& $PY pfw.py pano --pano pano.png --out-dir views --yaws 0,45,90,135,180,225,270,315 --hfov 90 --width 720 --height 1280
& $PY pfw.py character --base hero_full.png --out-dir hero_views
& $PY pfw.py edit --images scene.png hero_front.png --prompt "..." --out first.png --steps 20 --cfg 4.0
& $PY pfw.py depth --video motion.mp4 --out depth.mp4 --frames 107
& $PY pfw.py segment --project projects/x/project.json --id s01 --stage depth h3 face
& $PY pfw.py run --project projects/x/project.json --stages depth,h3,face,voice,assemble
& $PY pfw.py voice-clone --name hero_zh --audio ref.wav --language zh
& $PY pfw.py voice-speak --voice hero_zh --text "台词" --out line.wav
& $PY pfw.py qc --video .\build\segments\s01\h3.mp4
# 单角色白模动作复刻默认快档（Ref2VA C，6步无Turbo；特定角色四件套正/侧/背/脸；--steps 8 回退 E）
& $PY pfw.py h3-ref2va --prompt-file prompt.txt --front front.png --back back.png --stage face.png --video whitebox.mp4 --out-dir runs/c_01
```

H3 / face 阶段结束会自动跑逐帧亮度质检并把黑帧、过亮帧、亮度跳变（默认 >0.28）写进 `qc_h3.json` / `qc_face.json`；不会自动重跑。2026-12-21 多参考 8 步冒烟就靠它抓到第 3 和第 40 帧附近的亮度跳变（对应黑背景/灰衣服 glitch），遇到应换 seed 或换干净场景底图/参考图重跑。

## 项目 JSON

字段说明在 `README.md` 和 `projects/smoke_dance/project.json`。要点：
- `character.video_refs`（先放本地 Qwen 产出的 front/side/back/face 四件套；特定角色至少这四张）→ `scene.views`（之后生成的无人物场景参考）→ `segment.ref_images`，这个顺序就是 H3 prompt 的 `<Picture 1..N>`。
- 首/尾帧走 `AddGuide`，不占 Picture 编号；`first_frame` 可省略时继承上一段 `last_frame`。
- `motion_video` + `motion_start_frame` 或直接 `depth_video`；生成/裁剪到该段帧数。
- `voice_text` 读段；`voice.voice` 用已有音色，或 `voice.clone_from`+`clone_name`（可加 `clone_text`）。
- `h3.extra_loras` / `character.extra_loras` / `segment.extra_loras` 支持角色/风格 LoRA；4 步配 4-step turbo，8 步配 8-step turbo，配置校验拦截错配。

## H3 分段 workflow（已验证；参考接线于 2026-12-27 修正）

> **2026-12-27 参考接线更正（重要）**：旧 `pwlib/h3.py` 把 `ref_images` 写成嵌套字典，ComfyUI 0.45.6 对 `MiniMaxH3ReferenceToVideo` 的 `COMFY_AUTOGROW_V3` 只接受 API 扁平键 `ref_images.ref_image_0..N`（0 起始；提示标签 `<Picture 1>` 从 1 起始）；旧键被静默丢弃。因此此前经由该库生成的 PFW 深度控制分段实际上都没有收到角色/场景参考图；ControlNet 与 AddGuide 接线本身正常。下文凡涉及“参考图生效”“2 参考稳定”的旧结论均需撤回，原记录保留作历史；旧产物不覆盖，相关运行需用修复后的脚本重验。参考视频同理：`ref_videos.ref_video_0..N`。

`MiniMaxH3ReferenceToVideo` 负责角色/场景参考和 latent；两个 `MiniMaxH3AddGuide` 把 `first_frame` 锚在 `frame_idx=0`、`last_frame` 锚在 `-1`（共享 latent，positive 串联）；`MiniMaxH3FunControlNetApply` 把深度绑到模型；`KSampler → VAEDecode → CreateVideo → SaveVideo`。比纯 `MiniMaxH3ImageToVideo` 多出参考图能力，实测单段 107 帧首尾锚定生效（首/尾帧与输入 MAE 8.45/6.81）。API 输出必须用 `ref_images.ref_image_0`、`ref_images.ref_image_1`…（0 起始），不能用嵌套 `ref_images` 字典；参考图节点 ID 边界：前八张 32..39，第九张用空闲 60，避开 ReferenceToVideo 节点 40，最多 9 张，超限显式抛 `ValueError`。离线防回归在 `production_workflow` 下运行 `python -m unittest discover -s tests -v`。

**单角色白模快档（2026-12-27，C 默认 / E 接线）**：单角色白模动作复刻另走 `pfw.py h3-ref2va`（`pwlib/h3_ref2va.py`），不混用本页的 107 帧/深度控制主链。默认 Ref2VA 原生 **6 步**无 Turbo、cfg 1.0、`res_multistep/simple`、**736×1312**/124 帧/24fps；特定角色新任务按 §0 四件套正面/侧面/背面/脸部（`--front --side --back --stage face`，节点 32/33/34/35），旧三图/两图方案仅作历史兼容；白模视频先 `ImageScale area` **288×512**（32 对齐、无裁切）再进参考节点；扁平 0 起始键不变。**`--steps 8` 回退 E**，`--steps 15/25`、画幅/fps/frames/seed/cfg/sampler 等均可显式覆盖；白模参数不匹配会报错。C 141 帧基准：旧生产 791.72s，C 624.08/665.31s，肉眼未见明显差异；C+D 无稳定收益，不改显存预留；141 帧只是测试长度，默认 124 帧。4 步（原生/LoRA）脸部异常，不设默认；单角色以外、精确场景/布景不保证。详见 `video.md`、`previz-mocap.md` 与 `production_workflow/README.md` 文末。

- **单段 ≤5s 时 H3 只能取 107 帧**（17k+5；24fps=4.458s）。124 帧=5.167s 超限；正好 5.000s 只能 124 生成再剪 4 帧，会丢真实尾帧锚点。
- 4 步 + 4-step turbo、8 步 + 8-step turbo；cfg 1.0、euler/simple；默认无 H3 音轨（外部配音）。
- 参考图多会拖慢；smoke 只放 1 张参考。角色三视图+场景参考可放，但注意 prompt 的 Picture 序号。实测 **2 参考（角色正面+场景）+ AddGuide 首尾帧 + 8 步 + 详细 prompt** 稳定（`projects/smoke_lock_2ref`）——**历史记录，参考图当时实际未送达，见上方 2026-12-27 更正；结论已撤回，需重跑**。
- **短 prompt 会让 H3 退化成深度图风格（关键坑）**：107 帧 + 深度控制时，1,300–1,600 字符的短六段式 prompt 会让某些帧变成黑背景、灰衣/灰肤色，QC 的 dark_background_frames/luma_jumps 能抓到；改 seed、把深度黑底换成中灰、只加一句 live-action/full-color guard 都没解决。换成原版 3,000+ 字符六段式 prompt（明确 live-action/full-color、场景外观、每段时间动作）后，同配置 QC 通过、全彩稳定。PFW 对少于 `h3.min_prompt_chars=1800` 的 prompt 打 PROMPT WARN，正式 prompt 不要写短。
- `h3.use_keyframe_guides=false` 可跳过 AddGuide（测试用）；`h3.mode="flf2v"` 可用原生 `MiniMaxH3ImageToVideo`（不支持额外参考图），默认仍 `ref_guide`。`pfw.py qc` 检查黑底/过亮/亮度跳变/灰帧；h3/face 阶段自动写 qc_*.json。
- **动漫角色实测（2026-12-21，`projects/anime_blue_dance`）**：半身动漫图先用 `edit` 补成全身白底立绘再生成首帧；参考视频 30fps 14s → 24fps 337 帧，按 90+90+90+73 拆 4 段（末段多 6 帧剪掉），576×864、8 步 + 8-step LoRA、每段 3100+ 字符 prompt。**control_strength 0.8 会在开头出现灰白/黑底帧（新 QC 的 gray_chroma 检测到了），降到 0.6 后 4 段全过 QC 且全彩**；动作幅度略松但整体仍跟随。后一段首帧 = 上一段末帧，链式生成成功。Qwen-Image-Edit 2509 不能把“另一张角色的姿势”可靠迁给目标角色（它保持输入角色的站立/原姿态），姿势需靠 H3 深度控制或骨架/3D 路线。
- **动漫动作修正 5s 实测（2026-12-21，`projects/anime_blue_dance/tests/c06_guide_exact`）**：`control_strength` 抬到 0.7/0.8 都会重新出现整角色灰帧（调低 `control_end` 也没用）；把提示词里 depth/grayscale 字样全删，0.8 可全彩但动作几乎不跟；关闭 AddGuide 时角色灰、背景彩色，整帧 chroma QC 可能漏检。有效配方：保持 **0.6 + AddGuide**，把分时动作脚本改成**与参考深度逐拍一致**（约 3500 字符），107 帧 QC 通过，动作比旧版明显更贴参考；首帧仍受旧关键帧姿态限制。删掉具体动作、只写“跟随深度”的泛化脚本也会在部分帧退回灰阶风格。

## MoGe 深度（已验证）

`LoadMoGeModel(moge_3_vitl_fp16) → LoadVideo → GetVideoComponents → MoGeInference(resolution_level 9, fov 0, batch_size 4, force_projection true, apply_mask false, refine_steps 2) → MoGeRender(depth) → CreateVideo(24) → SaveVideo`。107 帧 smoke 成功，轮廓/衣服完整。先用 `trim_video` 把动作参考裁成目标帧数（24fps），否则控制视频帧数和 H3 latent 不一致。

## Qwen-Image-Edit 2509（已验证）

`UnetLoaderGGUF(qwen-image-edit-2509-Q3_K_M.gguf) → 可选多条 LoraLoaderModelOnly 串联 → ModelSamplingAuraFlow(shift3) → CFGNorm(strength1, pre_cfg false)`；正/负两个 `TextEncodeQwenImageEditPlus`（正 prompt，负空串，均传同一批图）；`FluxKontextImageScale` 缩放每张输入；latent 用第一张缩放图经 `VAEEncode`；`KSampler(steps 20, cfg 4.0, euler, simple)`。第一张图决定输出画布和分辨率。

- **CLIP 必须用 `qwen_2.5_vl_7b_nvfp4.safetensors`**；本机 `qwen_2.5_vl_7b_fp8_scaled.safetensors` 只有约 10MB（坏文件），会报 `Tensor 'lm_head.weight' extends past the end of the file`。遇到 safetensors 报错先看文件大小。
- Multiple-angles LoRA 用 `Qwen-Edit-2509-Multiple-angles.safetensors`、strength 0.8；**单独挂它跑 4 步会五官扭曲，20 步干净**。它要与 Lightning 配套：`Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors` strength 1.0 串联在后，**4 步 / cfg 1.0**；2026-12-25 实测同参考图三张 45–50 秒/张、总 2 分 24 秒，质量与 20 步相当（正面近 1:1、侧/背保持主设计；残留：发夹侧/背消失、背面围巾/腰带左右镜像）。2026-12-25 起 `character` 默认即此档（`--steps 4 --cfg 1.0 --lightning`）；回退旧 20 步档用 `--no-lightning --steps 20 --cfg 4.0`。
- 全身补全和面部特写用单图 `pfw.py edit --lightning`（Lightning 1.0，4 步，CFG 1，不挂多角度 LoRA）。标准 `character_lock/<角色>/fullbody.png` 和 `face.png` 路径在单图且未指定步数、CFG 或 LoRA 时自动启用。需要精修时只重做不合格的那一张，用 `--no-lightning --steps 20 --cfg 4`。其他通用编辑保留 20 步。
- 三视图需要完整身体的基础图；半身图只能出上半身；先本地 Qwen edit 补全白底全身，再逐张生成 front/side/back，比一张三视图稳；三视图后再用本地 Qwen-Edit 从 front 生成 face 面部特写（头顶到锁骨、白底、中性表情），四件套验收后才做场景/视频。2026-12-21 用全身照 `wyh/03.png` 跑整套成功：front/side/back 均 672×1568、白底全身、服装一致（`projects/smoke_dance/assets/character_sheet/three_view_sheet.jpg`）；该历史样例未带 face，按新规范补做。
- 一键首尾帧：scene 图放 image1（决定画布）、角色视图放 image2；prompt 用 "Picture 1 is the fixed scene ... Picture 2 is the character ..."。
- **场景底图里不要有人**：实测拿带旧人物的 H3 帧当 scene 图时，Qwen 2509 会优先保留 Picture 1 的人脸，只换衣服/背景，不会完全换成 Picture 2 的角色；要做角色替换关键帧，先用“remove the person, empty room”让 Qwen 出干净场景底图，或直接用无人场景图。该失败产物仍可用于验证多参考 H3，但正式关键帧要用干净底图。
- 图像编辑（去物/替换）用 `pfw.py edit --images <源图> --prompt "<编辑指令>" --out <输出.png> --seed N`，默认 20 步 / cfg 4.0，无 LoRA；2026-12-25 去角色两条垂带实测 4 分 27 秒。提示词四段式与验收流程见 `motion.md`「图像编辑（去物/替换/局部改）」；整图重绘非无损，前后对比必做。

## 全景取景

`pfw.py pano`：等距柱状 360 → 透视视角，yaw 0 对应全景中心，正 yaw 向右，pitch 正向上。输出画幅应和成片一致（竖屏用 720×1280）。多角度场景照片可直接放 `scene.views`。

云端 固定场景 360° 环绕已实测：本地 Krea2 出 2:1 大广角场景 → `pfw.py pano` 切 0/90/180/270 四个 90° 视角 → Seedance 2.5 多参考（3 角色 + 4 场景）生成 10s 16:9 环绕，场景连续；角色高领/发夹仍有漂移。首版独立参考模式下人物和背景各自旋转、背景相位超前约 90°；修正是先用 Qwen 合成“人物+场景”四向锚点，再用 Seedance 首尾帧模式分两段 5s 各 180°、同锚点拼接，首尾帧 `ratio=adaptive`。详见 `seedance.md`、`projects/seed_scene_orbit_01/report.md` 与 `report_phase_fix.md`。

## VoiceStudio

- CLI：`C:\software\VoiceStudio\resources\cli\voicestudio.exe`；`voices clone --name N --audio ref.wav --language zh --engine omnivoice`、`speak --voice N --text-file f.txt --language zh --engine omnivoice -o out.wav`。
- **首次启动必须带 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`**，否则加载模型时会访问 HF 拉仓库模板，连接超时返回 HTTP 500（`ConnectTimeout`）；`pwlib/voice.py` 已设置，失败会 `stop` 后离线重试。
- 运行 H3/大模型前先 `voicestudio stop`；PFW 在 face/voice 阶段前调 ComfyUI `/free`，并把 voice 放最后。
- clone 不传参考台词会跑自动 ASR，中文短样本可能识别不准；在 project 的 `voice.clone_text` 或 CLI `--ref-text` 填准确台词。测试 clone→speak 成功；实测合成 3.65s 中文首次约 98s（含启动/加载/水印开销），24kHz 单声道 PCM。
- 成片语音用 ffmpeg `apad,atrim=0:dur,afade` 精确对齐每段时长；过长会被裁并警告，调 `voice.speed` 或减字。
- 最终混音：project `assemble.bgm` 放 BGM 路径，`bgm_volume` 默认 0.2、`voice_volume` 默认 1.0；FFmpeg 循环 BGM、裁到总时长、末 1s 淡出，再与语音 `amix`。实测语音+BGM、单语音降音量均通过。

## 面部锁定

PFW face 阶段调用 `_facefix\h3_faceswap_video.py --src ... --out ... --refs <project.character.face_refs...> --log ...`；脚本现已支持自定义参考照片（不写死 wyh）、指定日志路径。冒烟 107 帧 7 张参考全部检出。面部清晰度增强（CodeFormer/GFPGAN）还没接，作为下一步。

## 当前局限

- 首尾帧/三视图/关键帧需要人工或另外调用 `edit` 命令生成；无自动分镜和自动选帧。
- 多段同镜头只通过“上段尾帧 = 下段首帧”接龙，无 xfade。
- 声音是逐段配音对齐段长，没有逐字 lip sync；H3 原生音频不参与。
- 12GB 显存下不要让 VoiceStudio 与 H3 同跑；Qwen/MoGe 与 H3 也不要并发提交。
- **深度控制会带走源演员的体型**：源深度里的胸/腰/肩/胯轮廓会进入 H3 条件，目标角色和源体型差异大时会被同化。要保留 H3，需先用 3D 姿态+目标 shape 重渲染目标体型深度；要换体型通道，用 Wan Animate（pose_video 骨架）。H3 直接喂 SDPose 骨架实测会把骨架线画进画面。样例报告：`projects/pose_vs_depth_test/report.md`。
