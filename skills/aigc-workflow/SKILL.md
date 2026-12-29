---
name: aigc-workflow
description: 本地与云端 AIGC 生产工作流（ComfyUI + SDXL/Qwen-Image + MiniMax H3 + Wan Animate + 云端 Seedance/Seedream）：图像/视频生成、首尾帧、角色一致性与视频面部锁定、动作迁移、三视图的选型、参数、耗时与避坑。任何特定角色任务先走本地 Qwen-Image 锁定角色（全身底图 → 正/侧/背三视图 + 面部特写），再处理场景和视频；云端遇版权问题立即切本地 MiniMax H3。当在本机或 云端 生成/修改图片或视频、上传首尾帧、锁角色/锁脸、调 LoRA、做动作提取或三视图时使用。
---

# AIGC 工作流

从 2026-11-20 到 11-26 的一百多轮实测里蒸馏出来的。机器：RTX 5070 Ti Laptop，12 GB 显存 / 32 GB 内存，ComfyUI 0.45.6（127.0.0.1:8188）。

## 0. 特定角色任务硬门禁（2026-12-28 定稿，最高优先级）

凡任务要出现“某个特定/已有角色”（用户给角色图或点名角色；无论单角色、多角色、白模替换、动作复刻、首尾帧、海报/封面），都必须按 **角色锁定 → 场景制作 → 视频/成片** 的顺序做；角色锁定完成前不生成场景、不提交视频。

1. **先全身底图**：每个角色先用本地 **Qwen-Image-Edit 2509**（`pfw.py edit --lightning`，Q3_K_M）在白底上做自然站立全身底图；原图是半身、姿势复杂或带背景时，先 `edit` 补成全身并验收。禁止直接把半身原图拿去生成三视图，也不许用 Seedream / Cogview / 其他文生图模型补角色。
2. **三视图**：用本地 **Qwen-Image-Edit 2509 Q3_K_M + Multiple-angles 0.8 + Lightning 4-step 1.0**，4 步 / cfg 1.0，逐张生成 `front.png / side.png / back.png`（`pfw.py character --base fullbody.png --out-dir character_lock/<name>`）。
3. **面部特写**：再用本地 Qwen-Image-Edit 从 `front.png` 生成 `face.png`：正面脸部特写（头顶到锁骨）、纯白背景、中性表情、眼鼻口与发饰清晰，保留同一张脸；用 `pfw.py edit --lightning --images character_lock/<name>/front.png --prompt "<...>" --out character_lock/<name>/face.png`。
4. **验收四件套**：每个角色的 `fullbody + front + side + back + face` 全部目视核对，脸、发色、发型、服装结构一致后才能进入场景阶段。锁定素材落盘 `character_lock/<name>/` 并写 `lock_report.md`。
5. **进视频**：本地 H3 Ref2VA 用四张 `--front front --side side --back back --stage face`（提示词顺序 front→side→back→face）；Seedance/PFW 同样把四件套全部送入，无人场景图放在角色之后。云端提示词只写外形，不写作品名、角色名或 IP 名。
6. **版权失败即本地**：云端只要返回版权/策略类错误（如 `OutputVideoSensitiveContentDetected.PolicyViolation`、`copyright restrictions`），立即停止云端重试（不改提示词、不换云模型、不再删名重试），直接切本地 MiniMax H3：单角色白模用 `pfw.py h3-ref2va`，多角色/多镜用 `pfw.py` 本地 H3 分段 / `run` 或本地 H3 分段拼接。角色锁定素材沿用 Qwen 四件套。

本门禁优先于后面所有历史单项测试结论；历史里“只送一张正面也能跑”“Seedream 补全身后送 Seedance”等只保留为当时记录，不作为新任务的最小配置。

详细分册（按需读）：
- `references/image.md` — 文生图 / 图生图 / 局部重绘 / 放大 / 脸部与手部修复 / 整图编辑（去物/替换）
- `references/video.md` — MiniMax H3 视频、多段接力、音频、Wan Animate
- `references/seedance.md` — 云端 Seedance / Seedream / Seed Audio、首尾帧、公网素材、报错与解决
- `references/face-lock.md` — 视频逐帧 inswapper 锁脸：参考照选择、跟踪、ONNX 环境、验收
- `references/motion.md` — SDPose / SAM3D / MoGe 深度、动作控制、三视图与 Qwen-Image-Edit（含整图编辑）
- `references/production-pipeline.md` — PFW 多阶段成片流水线：H3 分段（首尾帧+参考+深度）、MoGe、Qwen 三视图/关键帧、VoiceStudio、面部锁定、拼接
- `references/25d-orbit.md` — 本地 2.5D 环绕预演：360 背景 + 固定地平面 + 纸片角色四视图；脚底锁定指标与局限
- `references/previz-mocap.md` — 视频动作 → 本地 SAM3D → BVH → Blender 刚性方块人（含五指/单指手型）→ Seedance；命令、关节映射、rest-pose、手部约束与结果
- `references/depthref-seedance.md` — 已有深度视频 + 角色/背景图 → 云端 Seedance 2.5 的已验收工作流（2026-12-26：2:3补黑边到3:4、短分工提示、提交/续查/验收、手型不锁的限制）
- `references/efficiency.md` — 耗时与显存实测、下载通道、成本排序

## 一、先选型

| 任务 | 首选 | 关键参数 |
|---|---|---|
| **任意特定角色（先锁角色）** | **本地 Qwen-Image-Edit 2509：全身底图 → front/side/back 三视图 + face 面部特写** | 先角色后场景；四件套验收后才进视频；禁止 Seedream/Cogview/文生图补角色；云端遇版权错误立即转本地 MiniMax H3；见 §0 |
| 动漫插画，要锁住角色 | **NoobAI-XL v1.1 + 角色 LoRA** | 896×1184，dpmpp_2m_sde + karras，30 步，cfg 5，LoRA 0.85 |
| 干净平涂 / 线条利落 | **Illustrious v1.1** | 从 832×1216 起步；512 会崩 |
| 写实 / CG 质感 / 自然语言描述 | **Krea2 turbo** | 8 步，cfg 1.0，euler simple，832×1216 或 1024×1280 |
| 通用 / 文字渲染 / 长提示词 | **SD3.5-large** | 1024×1024，28 步，cfg 4.5 |
| 固定姿势 | **ControlNet OpenPose**（sdxl） | strength 0.95，0–85% |
| 改背景 / 换衣 / 局部改 | **alpha 遮罩 + SetLatentNoiseMask** | 最后把原图叠回去 |
| 视频（画面稳） | **MiniMax H3** | 4/8 步 turbo LoRA，帧数 17k+5，宽高必须是 32 的倍数 |
| 脚底锁定的 360° 环绕预演 | **本地 2.5D 纸片角色 + 固定地平面 + 360 背景** | 见 `references/25d-orbit.md`；脚底/高度由世界坐标直接投影，不交给 2D 视频模型重算 |
| 云端视频（非真人）/首尾帧 | **云端 Seedance 2.0/2.5** | 特定角色先按 §0 本地 Qwen 锁四件套并全送；首/尾帧用 HTTPS 直链；Seedance 2.0 全模态参考与首尾帧互斥；版权失败立即转本地 H3 |
| 已有深度视频 → 保留角色/背景并跟构图/粗动作 | **云端 Seedance 2.5 + 四件套角色 + 1段深度参考视频** | 角色先按 §0 本地 Qwen 锁 `fullbody→front/side/back→face`；2:3 深度补黑到 3:4；短分工提示；精确手型另走 3D 代理；版权失败转本地 H3；见 `references/depthref-seedance.md` |
| 已有 3D 白模预演 → 单角色动作/镜头复刻（本地） | **本地 H3 Ref2VA C 默认（E 接线）**：`pfw.py h3-ref2va` | **6 步**无 Turbo、cfg 1.0、`res_multistep/simple`；特定角色按 §0 四件套正面+侧面+背面+脸部（front→side→back→face）接入，白模视频先 `ImageScale area` 到 **288×512**；默认 **736×1312**/124帧/24fps；C 141帧 **624.08/665.31s**（旧生产同段 791.72s）；C+D 无稳定收益；`--steps 8` 回退 E；4 步脸部异常 |
| 已有 3D 白模预演 → 多角色/严格动作对照（云端） | **云端 Seedance 2.5 + 白模参考视频**（可选，先按 §0 锁角色） | 每个角色先本地 Qwen 四件套并全送，场景无人放后；提示词不写角色名/IP；版权失败直接转本地 H3；旧 H3 白模对照因接线失效；详见 `references/previz-mocap.md`、`projects/previz_h3_ref2va_01/report.md` |
| 视频人物脸漂移 / 真人角色 | **本地 H3 + 逐帧 inswapper 锁脸** | 参考照片嵌均值；YuNet 连续性跟踪 + inswapper_128 |
| 多阶段成片（角色/场景/动作/配音/拼接） | **PFW 本地流水线**（`production_workflow/pfw.py`） | 107 帧/段、AddGuide 首尾帧、三视图/360、MoGe、VoiceStudio；见 `production-pipeline.md` |
| 动作迁移（手要跟） | **Wan Animate 2.2** | `pose_video` 必须是骨架，不是原视频 |
| 换角度 / 三视图 | **Qwen-Image-Edit 2509 Q3_K_M + Multiple-angles + Lightning 4-step LoRA** | 特定角色先按 §0 做出 fullbody+front/side/back+face 四件套；默认 4 步 / cfg 1.0，一次一个视角，约 45–50 秒/张 |
| 深度 / 3D | **SAM3D Body**（人体）或 **MoGe**（全场景） | SAM3D 的 `hand_style=openpose` |

## 二、硬约束（都是踩过的）

1. **身份只能靠 LoRA 或参考图锁。** 文字描述能复现设计（配色、服装、配饰），复现不了同一张脸。底模没见过的角色，提示词写成什么样都只是「像那个类型」。
2. **全身和脸清楚冲突。** 全身图里脸只占约 90 px。要脸就推近景 / 半身；要全身就接受脸软，再单独做脸部重绘。
3. **步数和 LoRA 强度一起调**：turbo LoRA 4 步配 1.0，8 步配 0.7，12 步配 0.6。8 步优先换 `turbo_8step_v1.0`，不要拿 4 步 LoRA 硬跑 8 步。
4. **H3 的帧数和尺寸**：帧数必须是 `17k+5`；宽高必须是 32 的倍数（1280×704 合法，1280×720 不合法，而且要到采样器才报错）。
5. **Krea2 cfg=1.0 ⇒ 负向 prompt 不生效。**
6. **SDXL 的 LoRA 不能给 Krea2 用**（Qwen-Image 架构 vs SDXL）。
7. **SDXL 低于 0.25 MP 会直接出彩虹噪点**——修手前必须把裁切块放大到 ~1 MP。
8. **遮罩别用颜色猜**——用带 alpha 的 PNG；`VAEEncodeForInpaint` 会重写全图，改用 `SetLatentNoiseMask` 只给背景加噪，最后把原图叠回去。
9. **H3 的中文台词会被画成字幕**。负向加 `subtitles, captions, on-screen text, chinese characters, kanji, letters`。
10. **H3 去 BGM 要列全乐器**（piano、strings、drums）并加 `speech, dialogue, singing`；单写 "music" 不够。
11. **模型列表缓存**：`value_not_in_list` → curl `/object_info/LoraLoader` 重扫，别重下模型。
12. **视觉判断**默认用 `gemma4:latest`（热 0.3 s），细看再切 26B；`glm-ocr` 只能认字，不能判断内容。出完图先调 ComfyUI `/free` 释放显存。
13. **云端 Seedance 素材走公网 HTTPS 直链**：参考视频只接 URL；首尾帧最稳的是先上传再提交（first_frame 的 Base64 路径 云端 未实测）。Seedance 2.0/2.5 网关拒收真人人脸（`InputImageSensitiveContentDetected.PrivacyInformation`），真人角色走本地 H3 + 锁脸。
14. **云端 提交用 UTF-8**：PowerShell 5.1 字符串 JSON 会把中文变 `?`；同输入命中 ComfyUI 缓存，改 `rerun_tag` 才重新提交；超时保留任务 ID，别重复 POST。
15. **视频脸漂移不要逐帧生成式重绘**：逐帧生成式重绘会闪、易二次漂移；出片后用 inswapper 固定身份向量。检测不能直接取最大框，必须用上一帧人脸框做连续性筛选。
16. **H3 单段 ≤5s 时最多 107 帧**（17k+5，24fps=4.458s）；124 帧=5.167s 超限。完整流水线做法见 `production-pipeline.md`：`MiniMaxH3ReferenceToVideo` + 两个 `AddGuide`（首帧 0、尾帧 -1）+ `FunControlNetApply` 可以同时带参考图、首尾帧和深度。
17. **Qwen 2509 的 CLIP 用 `qwen_2.5_vl_7b_nvfp4.safetensors`**：本机 fp8 文件只有约 10MB（坏文件），会报 `lm_head.weight extends past the end of the file`。VoiceStudio 跑前设 `HF_HUB_OFFLINE=1`/`TRANSFORMERS_OFFLINE=1`，且不要与 H3 同占 12GB 显存。
18. **特定角色必须先做本地 Qwen 角色锁定；三视图固定用 Qwen-Image-Edit 2509 Q3_K_M + Multiple-angles 0.8 + Lightning 4-step 1.0（4 步 / cfg 1.0）**，逐张出 front/side/back；不要退回 Krea2 img2img 或纯文生图。半身/姿势原图先用本地 Qwen 补成白底自然站立全身底图；三视图后再用本地 Qwen 生成 face 面部特写，四件套验收通过才做场景与视频。`pfw.py character` 已把三视图设为默认，细则见 §0、`references/motion.md` 与下方「三视图（固定工作流）」。
19. **Seedance 2.5 的深度/白模参考只锁空间，不锁手型和逐拍**：旧 MoGe 源深度直接喂 Seedance，目标外观/构图能保住，但手指会变成拳头/单指、动作会自行补全；精确手型要走目标角色体积代理 + BVH/手指骨架。深度 2:3、输出 3:4 时左右补黑边并写“不保留黑边”；参考视频要 24–60fps 公网 HTTPS。详见 `references/depthref-seedance.md`。
20. **3D 白模 → 本地 H3：旧严格对照因参考接线错误失效（2026-12-27 更正）**：旧脚本把 `MiniMaxH3ReferenceToVideo` 的 `ref_images`/`ref_videos` 写成嵌套字典；ComfyUI 0.45.6 中该节点的这两组输入是 `COMFY_AUTOGROW_V3`，API 格式必须写扁平键 `ref_images.ref_image_0`…、`ref_videos.ref_video_0`…（0 起始；提示词标签 `<Picture 1>`/`<Video 1>` 仍从 1 起始），嵌套键会被静默丢弃。因此 2026-12-26 两轮白模（`projects/previz_h3_01` 和 `projects/previz_h3_ref2va_01`）实际都未收到 4 张参考图与 1 段白模视频；旧“景别变全身、舞台重画、角色首帧漂移、关键斜举丢失”等关于 H3 R2V 参考服从度的结论撤回，原报告和产物保留作历史，不再作为 H3 性能或 Seedance 对比证据。PFW 深度控制流中旧的分段参考图同样未送达（ControlNet 与 AddGuide 接线正常）。
21. **H3 R2V 接线与修复实测（2026-12-27）**：`MiniMaxH3ReferenceToVideo` 应配 `ref2va` 权重（`fl2va` 只配 T2V/首尾帧）；官方建议通用 R2V 20–25 步、不启用 turbo；单角色白模默认 C 为 6 步（见 23；E 8 步可用 `--steps 8` 回退）。旧 2026-12-26 Ref2VA A/B 实际没收到参考图/视频，其“软参考、首帧角色漂移、动作复刻是最大硬伤”等归因基于无效输入，已撤回。修正接线后（原 Ref2VA 仅改接线和输出名）按 768×1024 / 124 帧 / 24fps / 25 步 / `res_multistep` / seed `20261227` / 4 图 + 1 视频复测：任务 `TASK_ID`，4002 秒，证明文件 `~/Documents/Codex/2026-12-26/new-chat-2/outputs/{ref2va_fixed_api.json,H3_fixed.mp4,motion_AB.mp4}`。面部、发饰、斜挎带、景别、换手、斜举明显改善；手指角度与时序仍有偏差；第 3 秒提示词与白模左右动作矛盾；深度控制尚未重跑。画质继续按用户口径“够用并冻结”；严格动作对照需用修正接线重跑后再下结论。详见 `projects/previz_h3_ref2va_01/report.md`。
22. **H3 参考图节点 ID 边界（2026-12-27 补）**：前八张参考图用 `LoadImage` 32..39，第九张用空闲 60，避开 `MiniMaxH3ReferenceToVideo` 自身的 40（41/42 为 AddGuide，43 为负向 CLIPTextEncode）。该节点最多 9 张图：正式构建器 `pwlib/h3.py` 与两个白模脚本共用 `reference_image_node_ids()`，超过 9 张显式抛出 `ValueError`。离线测试覆盖 9 张无自环、10 张拒绝；采样参数不变。

23. **H3 Ref2VA 单角色白模默认=C 优化版（E 接线；2026-12-27 更新）**：本地单角色白模动作复刻默认走 `python production_workflow/pfw.py h3-ref2va`（实现在 `pwlib/h3_ref2va.py`）。默认：`ref2va` 权重、无 Turbo/LoRA、**6 步**、cfg 1.0、`res_multistep/simple`、shift 12/3、seed `20261227`、**736×1312**/124 帧/24fps/5.167s；动作参考短边 **288** → 节点 27 `ImageScale(area, 288×512, crop=disabled)`，再进 `ReferenceToVideo` 扁平 0 起始键。**特定角色新任务按 §0 四件套接入**：`--front front --side side --back back --stage face`，即 `<Picture 1>/<Picture 2>/<Picture 3>/<Picture 4>`（节点 32/33/34/35，face 占用原 stage 槽位）。旧的 `--front --back --stage face` 三图 C 基准保留为历史兼容/无侧面档；只有正面+舞台、`--extra-ref` 等其他 2–9 图继续可用；顺序保持 front→side→back→stage→extra。**C 证据**：同 141 帧/同三图/同种子，旧生产 **791.72s**，C **624.08/665.31s**，用户肉眼未见明显差异；C+D（`--reserve-vram 1.5`）复测 653.17/641.42s 无稳定收益，**不修改显存预留**。141 帧是测试长度，不强制所有项目；入口默认仍 124 帧，任意 `17k+5` 可变。旧 N6/E 兼容：显式 `--width 768 --height 1024 --ref-short-edge 384`（N6 保持 6 步、E 加 `--steps 8`）可逐节点复现旧图；`--steps 15/25`、画幅/fps/frames/seed/cfg/sampler/scheduler/shift/参考图等覆盖仍有效，白模参数不匹配直接报错。**4 步原生与 4 步 LoRA 均脸部异常**，不设默认；历史 N6 6步408.008s、8步547.661s、E 548s 保留作旧预设记录。证据：`~/Documents/Codex/2026-12-26/new-chat-2/outputs/h3bench_cd/summary.csv`、`h3bench/C/workflow.json`、`h3bench_cd/C2.mp4`；离线测试 `production_workflow/tests/test_h3_ref2va_whitebox.py` 断言 C 默认图与实测 C 图逐节点一致、旧 N6/E 显式覆盖逐节点兼容。ComfyUI 端点仍用现有 8188/`PFW_COMFY_URL`，不新增临时端口为默认。**可视化画布（2026-12-27）**：`production_workflow/visual_workflows/h3_ref2va_whitebox_c_736x1312.json` 是同一 C 默认的 ComfyUI UI 图（17 运行节点 + 1 个说明 Note、5 分组，已同步到本机 ComfyUI `user/default/workflows/`）；在 ComfyUI 左侧「工作流」刷新后按同名打开即可编辑，不用重启。插件 `comfyui_workflow` 会把它列为“未提取”，不影响画布直接运行；PFW 自动化仍走现有 `h3-ref2va` API 路径。
24. **特定角色任务的反面案例（2026-12-28，禁止复用其做法）**：跑酷替换项目曾跳过本地 Qwen，改用 Seedream 自补全身、用原图脸部裁切直接送云，并写了角色专名；Seedance 2.5 任务 295s 后以 `OutputVideoSensitiveContentDetected.PolicyViolation`（版权限制）失败。当时的“删角色名 + 换 Seedream 全身图 + 去品牌场景”二轮虽在 273s 成功，但违反了 §0，角色漂移与上衣印花不一致，作为错误示范保留在 `projects/parkour_zhangchulan_xiahe_01/`。新任务一律先本地 Qwen 锁四件套；云视频版权错误直接转本地 H3；Seedream 不用于角色锁定。另：`.dsh/.credentials.yaml` 的 `SEED_API_KEY` 行尾多一个逗号会让 `seed_api.get_api_key()` 401，调用前 `.rstrip(",")`。
25. **先角色后场景（硬顺序）**：任何特定角色任务先完成该角色（及所有角色）的本地 Qwen 四件套锁定与验收，再生成/编辑无人场景，最后才进视频；两步之间不交叉、不用场景结果反推角色。云端任何版权/策略错误立即切换本地 MiniMax H3，不重试云端。细则见 §0。

## 三、参数速查

### 图像

| 模型 | 步数 | cfg | sampler | 分辨率 | LoRA |
|---|---|---|---|---|---|
| Krea2 turbo | 8 | 1.0 | euler / simple | 832×1216 | LoRA 0.77/0.65/0.33/0.37（和 2.12，偏挤） |
| NoobAI-XL | 30 | 5 | dpmpp_2m_sde + karras | 896×1184 | 角色 LoRA 0.85 |
| Illustrious v1.1 | 28–30 | 5.5–6 | euler_ancestral / dpmpp | 832×1216 起 | 角色 LoRA 0.85 |
| SD3.5-large | 28 | 4.5 | euler | 1024×1024 | — |
| SDXL + ControlNet OpenPose | 32 | 6 | euler_ancestral | — | strength 0.95 |

### 三视图（特定角色固定工作流，2026-12-28 更新）

- **特定角色的三视图之前**：先用本地 Qwen-Image-Edit 把半身/带姿势/带背景原图补成白底自然站立全身底图（`pfw.py edit --lightning --images <原图> --prompt "<补全全身...>" --out character_lock/<name>/fullbody.png`）。没有全身底图不跑 `character`；禁止 Seedream/Cogview/文生图补角色。
- 生成角色正/侧/背三视图时一律用 **Qwen-Image-Edit 2509 Q3_K_M + Multiple-angles LoRA 0.8 + Lightning 4-step LoRA 1.0**，**4 步 / cfg 1.0 / euler-simple**，约 1MP（`FluxKontextImageScale`，如 832×1248）；逐张独立生成 `front.png/side.png/back.png`，seed 固定。
- 首选命令：`python production_workflow/pfw.py character --base character_lock/<name>/fullbody.png --out-dir character_lock/<name>`（默认即快档，约 45–50 秒/张）。不要退回 Krea2 img2img 或纯文生图。
- **面部特写必做**：三视图后用本地 Qwen-Image-Edit 从 `front.png` 生成 `face.png`（头顶到锁骨、正面、白底、中性表情、五官清晰、同一张脸）：`python production_workflow/pfw.py edit --lightning --images character_lock/<name>/front.png --prompt "<面部特写提示词>" --out character_lock/<name>/face.png --seed <seed>`。不得用视频截图、低清剪裁或文生图代替。
- 全身补全和面部特写用单图 `pfw.py edit --lightning`（Lightning 1.0，4 步，CFG 1，不挂多角度 LoRA）。标准 `character_lock/<角色>/fullbody.png` 和 `face.png` 路径在单图且未指定步数、CFG 或 LoRA 时自动启用。需要精修时只重做不合格的那一张，用 `--no-lightning --steps 20 --cfg 4`。其他通用编辑保留 20 步。
- 出图后必须核对：四件套与 `fullbody` 的脸、发色、发型、服装结构一致；侧/背发夹容易消失、背面围巾与腰带容易左右镜像、背面口袋可能简化，发现问题先修，不带瑕疵进入场景/视频。
- 四件套齐套后才进入场景阶段；下游 H3 用 `--front front --side side --back back --stage face`，Seedance/PFW 四张全送。以后不再把“一张正面也能跑”当最小素材。

### 图像编辑（去物 / 替换 / 局部改，2026-12-25 实测）

- **入口用本地 Qwen-Image-Edit 2509**：`python production_workflow/pfw.py edit --images <源图> --prompt "<编辑指令>" --out <输出.png> --seed <seed>`。默认 20 步 / cfg 4.0 / euler-simple，无 LoRA，约 4–5 分钟/张（832×1216 → 832×1248 实测 4 分 27 秒）。内置 `edit_image` 插件的默认 zhipu 通道报 404 `/v4/images/edits`，当前不能走这条。
- 提示词按四段写：①唯一改动目标（删除/替换什么，附位置和显著特征）；②被遮挡区域怎么补（短裤侧缝、腿部、背景等）；③保留清单（脸、发型、服装、配饰、姿势、构图、光线、画风）；④禁止项（不改款式、不新增配饰、无文字）。多图输入按 `Picture 1..N` 引用（最多 3 张，第一张定画布）。
- 跑完必须前后对比：目标是否彻底消失/替换干净，再查邻近小物件是否被连带改动（实测去除两条垂带时，左侧工装口袋随带子一起消失、腰带细节简化、靴底黄线减弱）；不满足就改提示词或换 seed 重跑。
- 它是整图重绘式编辑，不是无损局部修补；未列入保留清单的细节都可能变，验收时按整图看。普通编辑不挂 Multiple-angles LoRA（它带镜头角度倾向）。

### 图生图 denoise

| 目标 | denoise |
|---|---|
| 保住构图，只换细节/风格 | 0.35–0.5 |
| 大幅换场景 / 换服装 | 0.72–0.8 |
| 局部重绘（蒙版） | 0.3–0.5（位置稳） |

### 视频（H3）

- R2V 参考输入 API 键：`ref_images.ref_image_0..N`、`ref_videos.ref_video_0..N`，从 0 开始；提示标签 `<Picture 1>` / `<Video 1>` 从 1 开始。嵌套字典会被 ComfyUI 静默丢弃，见 `references/video.md`。
- `ReferenceToVideo` 用 `ref2va` 权重；通用档官方建议 20–25 步、不启用短 turbo。单角色白模默认见规则 23：原生 **6 步**无 Turbo，`--steps 8` 回退 E，15/25 步仍可显式覆盖。
- 帧数：`17k+5`；5 秒 = 124 帧；30 秒 = 719/744 帧
- 尺寸：480p 用 832×480 或 480×832；720p 用 1280×704；576×960 用于动作控制
- 步数 / LoRA：4 步 + 4-step turbo 1.0；8 步 + turbo_8step 1.0（或 4-step LoRA 0.7）
- cfg 1.0；shift_video 12 / shift_audio 3
- 多段接力：AddGuide `frame_idx=0` 接上一段末帧；音频锚点取末段 **0.3 秒**（1.5 秒会让台词重复一遍）

### 云端 Seedance（云端）

- 节点 `SeedAPISeedanceVideo`（分类 `seed_cloud`）；Key 读环境变量 / `~/.seed_api_key` / `~/.dsh/.credentials.yaml`，不进工作流。
- 首帧：`LoadImage → first_frame`（内部 JPEG Base64，云端 未实测）或 `first_frame_url`；尾帧当前只支持 `last_frame_url`。稳的路线是两帧都传公网 HTTPS 直链。
- 多模态参考用 `reference_image_urls` / `reference_video_urls` / `reference_audio_urls`；Seedance 2.0 不要和首尾帧混用。
- 三视图锁角色实测（2026-12-25）：Seedance 2.5 多参考模式，3 张 `reference_image`，用 `@图片1/@图片2/@图片3` 标明正/侧/背；8 s 720p 约 164 秒出片。身份和服装主结构稳定，但三视图里缺失的细节会被“合理补全”（发夹变多、补出背带），机位也可能自行推近成近景。详见 `seedance.md`。
- 固定场景环绕实测（2026-12-25）：本地 Krea2 出 2:1 大广角空镜 → `pfw.py pano` 切 0/90/180/270 四个 90° 视角 → Seedance 2.5 多参考。首版场景连续、角色居中，但人物和背景各自旋转、背景相位超前约 90°；文字相位表只能减轻。修复：Qwen 合成“人物+场景”四向锚点，改用首尾帧模式分两段 5 s 各 180°（正面/水塘→背面/芦苇，背面/芦苇→正面/水塘），同锚点拼接，成片 10.08 s。首尾帧请求 `ratio` 用 `adaptive`。详见 `seedance.md` 与 `projects/seed_scene_orbit_01/report_phase_fix.md`。
- 时长 2.0 为 4–15 s、2.5 为 4–30 s；分辨率和画幅按模型选。任务 ID 可续查，`content.video_url` 下载成片。详见 `seedance.md`。
- **已验收深度参考版（2026-12-26）**：旧 2:3 MoGe 深度（576×864/24fps/337帧）左右补黑到 3:4，2 张参考图（角色+舞台）+ 1 段深度参考视频，14s/720p/3:4/静音/无水印/677字短分工提示；任务 `TASK_ID`，346s，834×1112/24fps/337帧/14.04s。保留角色/舞台/构图、粗动作大致跟随，但张掌/单指等手型和逐拍不锁；不能替代精确动作绑定。工程 `projects/depthref_seedance_01/`，流程见 `references/depthref-seedance.md`。

### 3D 白模预演（本地 Blender，2026-12-25 冒烟）

- 用途：文生视频前先锁机位、运镜、角色走位、接地与人物/场景相对关系，产出白模参考视频。脚本：`production_workflow/previz/previz_render.py`（Blender 侧）+ `previz_post.py`（Pillow/FFmpeg 后处理）；镜头用 `shot.json` 描述（Z-up 米制）。
- Blender 5.3.1 位于 `D:\SteamLibrary\steamapps\common\Blender\blender.exe`。命令：`blender -b --factory-startup -P production_workflow/previz/previz_render.py -- <shot.json> <out_dir>`，再 `python production_workflow/previz/previz_post.py <out_dir>`。
- 输出：`whitebox.mp4`（Workbench 白模，H.264 CRF16）、`depth.mp4`（Cycles 1 采样 View-Z 深度，近白远黑，CRF12）、`whitebox_first/last.png`、`contact_sheet.jpg`、`camera.json`、`meta.json`、`scene.blend`。
- 冒烟实测（`projects/previz_smoke_01`，3.00s / 1280×720 / 24fps / 72 帧，35mm，180° 环绕，1.62m 程序化人偶）：白模 8.02s + 深度 8.53s，总计 16.64s；两条 mp4 均 72 帧 3.00s。10s 变体（`projects/previz_smoke_10s_01`，`shots/smoke_orbit_10s.json`，同一镜头只改时长）：240 帧，白模 30.2s + 深度 27.6s，总计 57.9s（进程墙钟 59s），两条 mp4 均 240 帧 10.00s；耗时随时长基本线性。
- 当前边界：`camera` 仅支持 `orbit`；actor 支持静态程序化人偶（`type=mannequin`）与 BVH 动作驱动方块人（`type=mocap`，含五指 + `hand_pose` 单指约束）；props 支持 box/cylinder/sphere；纯程序化几何，无图像转 3D、无背景贴图；未接入 `pfw.py` 主链。2.5D 预演方案仍在并行探索。
- 下游首测（2026-12-25，`projects/previz_seedance_01`）：10s 白模视频 + 3 张角色三视图 + 4 张场景图送 Seedance 2.5（10s/720p/16:9/静音/无水印，208s）：镜头 180° 环绕、全身居中、接地、角色身份/服装基本跟住，无切镜/推近/变焦；残留背景起始相位偏移（0s 显示约 yaw090 河道，水塘/双树约 2.5s 才出现；5s 夕阳、10s 芦苇基本对上）和背景转速不匀。白模视频锁运镜/走位/接地成立，锁场景相位只算半成立；要更严格需把场景方向烘进白模或加首尾锚点分段。
- 动作复刻+手部修正（2026-12-25，`projects/previz_mocap_01`）：`extract_motion_sam3d.py` 用 ComfyUI 内置 SAM3D → BVH（421 帧 75.1s，126 骨 MHR）；Blender `actor.type=mocap` 导入骨架并刚性绑 97 个 primitive（基础 27 + 手掌 2 + 手指 68；无需自动绑骨）。SAM3D 的 MHR 五指链可直接用，但动漫手套/小手会把多指判成伸直；新增 `hand_pose`（`index_chain=1` 伸食指、其余指屈曲；point 模式隐藏非食指，`open_intervals` 恢复张掌）得到干净单指轮廓。**源片不是固定机位**：背景白条纹配准得 0–2.5s 左右摇移 ±80px+2–6% 推拉、6–14s 缓左移约 98px；新增 `camera.camera_motion_keys`（dx_px, zoom）+ actor 反向补偿，并用粉条纹/彩球占位舞台显示镜头运动。Seedance reference 模式 `adaptive` 实测落到 16:9；显式 3:4 重跑。手部迭代：v2（有手指无约束 221s，0s 仍 V 字）→ v3（+单指约束/拇指蜷曲 374s，仍 V 字）→ **final**（单指轮廓 + 正向“只伸一根食指”提示词，任务 `TASK_ID`，249s，834×1112/24fps/337 帧）；0s 双手单指恢复，9–14s 单指稳定。残留 7s 张掌手位/遮挡帧手臂误差、推拉幅度略夸张；源无 2:3 档，3:4 为最近竖屏。`hand_pose` 白模渲染 128.7s。

### 耗时（实测中位数）

| 任务 | 时间 |
|---|---|
| SDXL 832×1216，26–30 步 | ~25–35 s |
| Krea2 832×1216，8 步 | 25–30 s |
| SD3.5 1024×1024，28 步 | 50 s |
| H3 5 s 480p 4 步 | ~1 min |
| H3 5 s 720p 8 步 | ~5–7 min |
| H3 Ref2VA 单角色白模 C | 141 帧、736×1312、6 步无 Turbo | **624.08 / 665.31 s**；旧生产同段 791.72 s | C+D 无稳定收益，不改显存预留；默认 124 帧可覆盖；旧 N6 768×1024/124 帧 408 s、8 步 548 s 保留 |
| H3 30 s 480p 8 步（6 段） | 12 min |
| H3 30 s 720p 8 步（6 段） | 43 min |
| Qwen-Image-Edit Q3_K_M | 4 分 41 秒 |
| Qwen-Image-Edit Q3_K_M + Lightning 4 步 | 45–50 秒/张（三张 2 分 24 秒） |
| Qwen-Image-Edit Q4_K_M | 18 分 34 秒（层卸载到内存） |
| Wan Animate 5 s 8 步 / 20 步 | 9 min / 22 min |
| 云端 Seedance 2.5 8 s 720p，3 张参考图 | ~164 s |
| 云端 Seedance 2.5 10 s 720p，7 张参考图 | ~233 s |

## 四、三条经验结论

1. **先用便宜的档位验证，再上高参数。** 480p 4 步验证动作和参数，再 720p 出片；720p 12 步比 8 步慢三倍，细节没差多少。
2. **一次只改一个变量。** 同一个 seed、同一套 prompt，只动分辨率 / 步数 / LoRA 强度之一，不然归因不了。
3. **文字约束和画面约束在抢同一份权重。** 控制强度 1.0 会换掉身份；0.6 会被提示词带偏；0.8 是折中。提示词里写了手的动作，模型就优先执行文字而不是深度/骨架——要跟控制，就把手部描述删掉。**动漫 H3 例外（2026-12-21 实测）**：0.7/0.8 会整角色灰帧，0.6 + AddGuide + 与参考深度逐拍对齐的分时动作脚本反而稳；删掉具体动作只写“跟随深度”也会退回灰阶。详见 `references/production-pipeline.md`。

## 五、常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| 角色每张都像但脸不同 | 没有 LoRA / 参考图，只有文字 | 上角色 LoRA 或 Qwen-Image-Edit 参考 |
| 全身脸糊、手脚崩 | 像素不够 + SDXL 上限 | 半身/特写；或脸部重绘 + 手部重绘 |
| 三视图对不上原图 | 用了纯文生图重画，不是编辑 | 用 Qwen-Image-Edit + 原图作条件（固定工作流见上） |
| 视频里手变成连指块 | H3 手部先验弱 / VAE 压缩后手只占 5×5 格 | 换 Wan Animate，或接受并后期修 |
| 视频变闪、崩 | Wan Animate 帧间不一致（实测是输入的 3–4 倍） | 后处理只能缓解；回到 H3 |
| 动作没跟住 | 提示词写了手部动作压过控制 | 删掉手部描述，控制强度提到 0.8；动漫 H3 先保持 0.6 并写与深度逐拍对齐的分时脚本（见 production-pipeline） |
| H3 `ReferenceToVideo` 没吃到参考图/视频，输出像纯文本驱动 | 把 `COMFY_AUTOGROW_V3` 的 `ref_images` / `ref_videos` 写成嵌套字典，API 解析器静默丢弃 | API 用扁平键 `ref_images.ref_image_0`…、`ref_videos.ref_video_0`…（0 起始；提示标签仍从 1 起始）；在 `production_workflow` 下运行 `python -m unittest discover -s tests -v` |
| 兜帽/裙子消失 | 深度只含人体壳（SAM3D）不含衣服 | 换成 MoGe 全场景深度 |
| 衣服被重写成别的 | 控制强度太高 / 参考图本身不对 | 降强度、换准的三视图 |
| 画面发白 | 首帧大面积纯白没用参照 | 首帧换成浅灰/暗背景，或加负向 `washed out` |
| 视频有中文字幕 | 提示词里的中文被渲染 | 负向加字幕词 |
| 视频自带 BGM | H3 音频会自己配 | 负向列乐器 + speech/dialogue/singing |
| Seedance 中文变问号/内容不符 | PowerShell 5.1 JSON 编码 | 用 UTF-8 字节或 Python 提交 |
| Seedance 报 may contain real person | 网关拒收真人人脸素材 | 换非真人素材，或本地 H3 + 锁脸 |
| Seedance 报 frame rate ≤60 | 参考视频 PTS 缺失，avg_rate 变 7872/1 | 重转并显式设 `frame.pts/time_base` |
| 视频里脸每帧不一样/变老 | 单参考图不是身份锁，全身脸仅约 100 px | 出片后跑 inswapper 锁脸，别只重跑 H3 |
| 目标角色被拉成源演员体型（男胸变女胸、腰变细） | 深度控制图带源角色身材轮廓，H3 会跟随体积 | 用目标体型重渲染深度再喂 H3（SAM3D 换 shape_params）；或换 Wan Animate 骨架驱动。H3 直接喂 SDPose 骨架实测会把骨架线画进人物 |
| 云端 三视图参考成片里发夹变多/多出背带 | 三视图本身不一致，视频模型按“合理结构”补全 | 先修三视图，再出视频；视频模型不会自动纠正缺失信息 |
| 云端 要求全身却推成近景 | 参考模式没有首帧锚点，模型自行设计运镜 | 提示词写“镜头完全固定，不推近/不变焦/不裁切”，仍漂就分段或改用首帧控制 |
| 云端 环绕镜头场景漂移/四向背景对不上 | 场景参考互相独立，模型按单张图自由补全 | 本地生成一张 2:1 大广角空镜，`pfw.py pano` 切 4 个 90° 视角；多参考里写明“同一连续场景的四个方向，不是四个镜头” |
| 云端 环绕镜头人物和背景各自旋转/背景相位超前 | 独立角色参考与场景参考没有空间绑定，模型当两个转台生成 | 先用 Qwen 合成“人物+场景”锚点；改用首尾帧模式分两段 180°，同一中点锚点拼接；文字相位表只能减轻 |
| 云端 首尾帧传 `ratio=16:9` 报 `InvalidParameter.TaskTypeConstraint` | 首尾帧模式输出比例跟随首帧 | `ratio` 设 `adaptive`，首帧图本身用 16:9 尺寸 |
| 内置 `edit_image` 插件报 404 `/v4/images/edits` | 默认 zhipu 通道没有图片编辑端点 | 改用本地 Qwen-Image-Edit 2509：`pfw.py edit --images ... --prompt ... --out ...`（20 步 / cfg 4.0 整图编辑，非无损） |

更细的步骤、节点名、数值全在 references 七个分册里。
