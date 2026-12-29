# 动作控制 / 3D / 深度 / 三视图

## 结论速览

| 要做的事 | 用什么 | 关键参数 |
|---|---|---|
| 二维骨架驱动作（手臂/身体跟） | **Wan Animate 2.2**（`pose_video` = SDPose/OpenPose 骨架） | `pose_strength` 1.0；H3 FunControlNet 不识别 OpenPose，实测会把骨架线画进人物 |
| 手压在身体上时保住前后层次 | SAM3D Body 3D 重建 → 深度序列 | strength 0.8 |
| 衣服/兜帽一起跟 | **MoGe** 全场景深度（SAM3D 只有人体壳） | MoGe-3 vitl，res 9，refine 2 |
| 3D 人体 / 换机位重投影 | SAM3D Body（Comfy-Org 版） | `hand_style=openpose` |
| 三视图 / 换角度 | Qwen-Image-Edit 2509 + Multiple-angles + Lightning 4-step LoRA | 默认 4 步 / cfg 1.0，约 45–50 秒/张（旧 20 步约 4–5 分钟/张） |
| 动作迁移（手要跟） | Wan Animate 2.2 | pose_video 用骨架 |

## 视频动作 → 3D（BVH + 方块人，2026-12-25 起）

- 要得到**真正可导入 Blender 的 3D 骨骼动画**，用 ComfyUI 的 `SAM3DBody_Predict → SAM3DBody_Smooth → BuildPoseFile(format=bvh)`；SDPose/DWPose 那类骨架视频只是 2D 条件，不是 3D 动画。封装命令 `production_workflow/previz/extract_motion_sam3d.py`。
- Blender 侧 `previz_render.py` 的 `actors[].type="mocap"` 会导入 BVH，并用每节一个长方体 + 关节球刚性绑定到主骨（无自动绑骨）；MHR 五指链建成 97 个 primitive，可用 `hand_pose` 做单指/张掌约束。完整步骤、关节映射、rest-pose 逆变形坑和手部约束见 `previz-mocap.md`。
- 本机首测+手部修正：源 1080×1620/30fps/421 帧 → 提取 75.1s；最终白模（含五指+相机）128.7s；Seedance 3:4 成片 834×1112/24fps/337 帧，动作跟住，0 s 单指手势已恢复。**镜头运动不能漏**：源片有 0–2.5s 左右摇移/轻推拉 + 6–14s 缓左移，用 `camera.camera_motion_keys` 加镜头并让 actor 反向补偿；细节见 `previz-mocap.md`。

## SDPose（2D 骨架）

- 输出 133 关键点：脸 68、双手各 21、身体 18、脚 6。
- 节点：`SDPoseKeypointExtractor`、`SDPoseDrawKeypoints`（`draw_hands`）、`SDPoseFaceBBoxes`。
- **`hand_style`**：可选 `disabled / dwpose / openpose`。实测 `dwpose` 一个手部点都没画；**用 `openpose`** 才出双手 21 点。
- 画图时：`stick_width` 从 4 提到 8（潜空间里占更多格）；**关掉脸部关键点**（68 个点会干扰手部辨识）；关掉脚部（胸像素材会被脑补出腿）。
- 骨架质量取决于参考素材：全身清晰 > 胸像。胸像时模型会按人体先验补下半身。
- 2026-12-25 复测：SDPose 可以直接在深度图上提取骨架（身体、双手都稳定）。但把彩色或灰度骨架视频喂给 H3 `MiniMaxH3FunControlNetApply`，模型会把骨架线条、黑背景一起画进人物（0.95、0.6、0.8 都失败）。SDPose 的用途是给 Wan Animate 或独立骨架工具提供 pose，不是 H3 的 pose 通道。

## 控制信号强度（H3）

`MiniMaxH3FunControlNetApply` 输入：`model, model_patch, vae, strength, start_percent, end_percent, control_video, mask, source_video`。

- 可用的 patch：`minimax_h3_fun_controlnet_union_2.0_pruned_int8_convrot`（4.22 GB，更强）和 `minimax_h3_fun_controlnet_union_pruned_int8_convrot`（2.14 GB，先用这个）。bf16 版太大，没下。
- **强度与身份/服装此消彼长**：
  - 1.0：身份/服装被换掉（深度的体积信息压过首帧参考）
  - 0.6：保得住人物，但提示词会压过控制（写了手部动作，模型就照文字画，不跟骨架）
  - **0.8**：折中（动作跟住、构图正常、脸保住、服装走形）
- **提示词里不要写手部动作**（要跟控制就删掉）；外观/背景/构图词保留。
- 可以把 `start_percent` 设 0.15–0.2，先锁定外观再跟动作。
- **H3 的控制源用深度图**，不要用原视频或 OpenPose/SDPose 骨架：前者会把画面内容搬过去，后者会把骨架线条画进人物。

## 体型不一致：源深度把目标角色拉成源体型

- 根因：H3 FunControlNet 的条件里有胸部、腰、肩、胯的深度体积，不只是关节位置。目标角色和源演员体型差异越大，0.8 强度下越明显（男性胸部出现女性轮廓、腰变细、肩胯比例变化）。
- 解决顺序：
  1. **目标体型深度重定向（保留 H3，推荐）**：源动作估 3D 姿态（SAM3D Body 的 `body_pose_params`/`hand_pose_params`/`global_rot`），目标全身参考图估 `shape_params`，逐帧替换 shape 后重跑 MHR 并渲染深度，再喂 H3。
  2. **换 Wan Animate**：`pose_video` 用骨架，`reference_image` 定外观，体型由参考图决定；画面抖动问题仍在。
  3. **H3 内缓解**：`control_strength` 降到 0.5–0.6、`control_end` 提前到 0.6–0.8，提示词明确“broad shoulders, flat chest, straight torso”；只减轻，不根治。
- 直接给 H3 喂 SDPose 骨架实测失败（2026-12-25）：0.95/0.6/0.8 都会把骨架线画进人物。样例与报告：`projects/pose_vs_depth_test/report.md`。

## 3D：SAM3D Body

- ComfyUI 0.45.6 自带 SAM3D Body 节点；权重用 **Comfy-Org 转换版** `sam-3d-body` int8（1.9 GB），放 `models/detection`。Facebook 官方 `model.ckpt` 键名对不上。
- 输出：3D 人体网格 + 深度 + 重投影（`camera_info`）+ `region=hands_only` 单独渲染手。
- `hand_style=openpose` 能出双手 21 点。
- 局限：
  - 只有裸体几何：**头发、兜帽、服装全不在深度里**。
  - 胸像/半身会按人体先验补出腿和下半身，不可信。
  - 动漫素材上也能重建，但精度没保证。

## 全场景深度：MoGe

- 单目深度估计，不管画面内容，逐像素估距离：**头发、袖子、裙摆、背景都有深度**。
- 参数：MoGe-3 vitl、分辨率档 9（最高细节）、refine 2、`apply_mask` 关掉（开着会削人物轮廓）。
- 328 帧处理约 7 分钟。
- 代价：背景也进入控制信号，需要负向把背景压掉，或把控制图里人物外区域压平。
- 实测作用：换成 MoGe 后兜帽、裙摆回来了（SAM3D 那版丢了兜帽）。

## 深度控制流程（进 H3）

```
参考视频 → 抽帧/裁切 → 逐帧重建或深度估计 → 时序平滑 → 渲染深度序列
→ MiniMaxH3FunControlNetApply(control_video=深度) → KSampler → 出片
```

- 先 20–22 帧跑通，再上全片。
- 实测：20 帧控制流程跑通（动作对上了），124 帧完整全流程约 13 分钟。
- 换机位/重投影能解决"参考片和生成片机位不同、手位置差几百像素"的对齐问题。
- 实测（2026-12-20，单张人像 + 328 帧深度视频，480×832、8 步、ControlNet 0.8，约 18 分 44 秒）：动作时间点基本跟住；提示词里写了分时手势描述，没有明显压过控制。代价是背景被重写成明亮窗边房间、生成黑色长裤，脸偏年轻/拉长（对本人 7 张照片的 ArcFace 均值相似度 0.105）。要保住身份用 `face-lock.md` 出片后锁脸；要保背景/外观可减提示词手势细节、控制强度试 0.6–0.7、`start_percent` 0.15–0.2、576×960 或更高分辨率重跑。

## 三视图 / 多角度（Qwen-Image-Edit）

> **特定角色锁定门禁（2026-12-28 用户定稿，最高优先级）**：任何“让特定/已有角色出现”的任务，制作顺序固定为 **角色锁定 → 场景制作 → 视频/成片**。每个角色先用本地 Qwen-Image-Edit 2509 做白底自然站立全身底图（半身、动作姿势或带背景原图先 `edit` 补全）；再用本地 Qwen 三视图工作流逐张出 `front/side/back`；再用本地 Qwen-Image-Edit 从 `front` 生成 `face.png` 面部特写（头顶到锁骨、正面、纯白背景、中性表情、五官清晰）；四件套（外加 fullbody）验收通过后才生成场景和视频。禁止用 Seedream/Cogview/其他文生图模型补角色，禁止直接拿半身原图或用户原图顶替四件套。云端视频只要报版权/策略错误，立即切本地 MiniMax H3，不重试云端。下游 H3 用 `--front front --side side --back back --stage face`；Seedance/PFW 四张全送。命令与验收见下方。

### 模型

| 档 | 模型 | 本机情况 |
|---|---|---|
| S | Nano Banana Pro / Gemini 3 Pro Image | 需 API/代理 |
| S | Qwen-Image-Edit 2509 / 2511 | 本地 20B；GGUF Q4 11.96 GB、Q3_K_M 9.0 GB |
| A | Seedream 4.0 | 配置过但 `ModelNotOpen` |
| B | Flux.1 Kontext dev | 12B，改视角会动脸 |
| — | Cogview-3-Flash | 无编辑能力（当时默认） |

实测：Qwen-Image-Edit 2509 Q4_K_M（11.96 GB）单张 **18 分 34 秒**（层卸载到内存）；换 Q3_K_M（9.0 GB）**4 分 41 秒**（全进显存），快 4 倍。量化只影响细节锐度，**结构错误两种量化完全一样**。

提速档（2026-12-25）：配 `Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors`（850 MB）+ Multiple-angles 0.8，**4 步 / cfg 1.0**，同参考图 832×1248 三张分别为 50/45/47 秒，合计 2 分 24 秒（20 步档 16 分 10 秒，端到端 6.7×）。正面近 1:1，侧面/背面主服装保持；发夹在侧/背消失、背面围巾与腰带左右镜像的问题仍在。单独挂 Multiple-angles 跑 4 步会五官扭曲，必须叠 Lightning。2026-12-25 起 `character` 默认即此档（无需再传 `--lightning`）；旧 20 步档回退用 `--no-lightning --steps 20 --cfg 4.0`。

配套：`Qwen-Image-Edit-2509-Multiple-angles.safetensors`（0.22 GB，专门学多角度）+ `Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors`（0.85 GB）；`TextEncodeQwenImageEditPlus` 最多接 3 张图。

### 关键做法

- **三视图固定走这条工作流**：Qwen-Image-Edit 2509 Q3_K_M + Multiple-angles 0.8 + Lightning 4-step 1.0，4 步 / cfg 1.0，逐张生成 front/side/back。首选 `pfw.py character --base <fullbody> --out-dir <character_lock/<name>>`（已是默认快档）；不要退回 Krea2 img2img 或纯文生图。
- 全身补全和面部特写用单图 `pfw.py edit --lightning`（Lightning 1.0，4 步，CFG 1，不挂多角度 LoRA）。标准 `character_lock/<角色>/fullbody.png` 和 `face.png` 路径在单图且未指定步数、CFG 或 LoRA 时自动启用。需要精修时只重做不合格的那一张，用 `--no-lightning --steps 20 --cfg 4`。其他通用编辑保留 20 步。
- **先全身底图**：`pfw.py edit --lightning --images <原图> --prompt "<保持同一角色，补成白底自然站立全身，头到鞋完整，双臂下垂，纯白背景，干净二维动画赛璐璐，无文字无道具>" --out <character_lock/<name>/fullbody.png> --seed <N>`；验收头身比例、鞋、服装下摆后再进三视图。半身/姿势图直接进 `character` 只会得到半身或编出不一致下半身。
- **三视图后必须做 face**：`pfw.py edit --lightning --images <character_lock/<name>/front.png> --prompt "<同一角色脸部特写，严格保持脸型/发型/发色/瞳色/发饰和领口，正面，头顶到锁骨，纯白背景，中性表情，双眼清晰，干净二维动画赛璐璐平涂，无文字无水印，不新增配饰>" --out <character_lock/<name>/face.png> --seed <N>`（本地 Qwen-Image-Edit；角色快档 4 步）。必须来自本地 Qwen 编辑，不能拿低清裁剪、视频截图或文生图凑。
- **四件套验收**：`character_lock/<name>/` 至少包含 `fullbody.png, front.png, side.png, back.png, face.png` 和 `lock_report.md`；逐张核对脸、发色、发型、服装结构一致。没通过不进场景、不提交视频。
- **下游**：H3 Ref2VA 用 `--front front --side side --back back --stage face`（顺序 front→side→back→face）；Seedance/PFW 把四张全送，场景图放在角色之后；云端提示词不写作品名/角色名/IP 名；版权错误立即转本地 H3。
- **不要用纯文生图重画三视图**——那每次都是重新采样一个"长得像的角色"。必须用**图像编辑**，以原图作条件，只改机位。
- **一次只生成一个视角**。把三视图塞一张图里会让模型九宫格重画三遍，每格独立采样，必然对不上。
- 顺序：原图 → 正视图 → 正视图+原图 → 侧视 → 侧视+原图 → 背视。每一步只改一个变量。
- 指令要固定要保留的物理特征：「保持脸、发色、发长、发饰、领口、服装蕾丝位置完全不变，只把摄影机转到正/侧/背方向，纯白背景、全身、自然站姿、四肢分开、手张开」。
- **如果原图是半身，模型会自己编下半身**——先确认原图能看到多少身体，再决定要不要口述裙型（长及脚踝/及膝、贴身/微阔、开叉、蕾丝位置），或改用双图输入（图1 原图定身份，图2 老三视图定全身结构）。
- 三视图先做正面，生成后再拿它做侧/背的参考。
- 教程里的"三视图+特写"方法是真实的：多图参考让视频模型在转身时看到背面的真实信息。不过一次出一张在本地更稳（能力弱的模型受不住一次多视角）。

### 图像编辑（去物 / 替换 / 局部改，2026-12-25 实测）

- **入口**：`python production_workflow/pfw.py edit --images <源图> --prompt "<编辑指令>" --out <输出.png> --seed <seed>`。默认 Qwen-Image-Edit 2509 Q3_K_M，20 步 / cfg 4.0 / euler-simple，无 LoRA；832×1216 源图输出 832×1248，实测 4 分 27 秒。内置 `edit_image` 插件的默认 zhipu 通道返回 404 `/v4/images/edits`，当前不可用。
- **多图**：最多 3 张，prompt 用 `Picture 1`…`Picture N` 指代；第一张决定输出画布/分辨率；源图先经 `FluxKontextImageScale` 约 1MP。
- **提示词四段**：
  1. 唯一改动目标：删除/替换什么，位置、颜色、显著特征（例：画面左侧从腰间垂到大腿的黄色长带、末端圆孔；画面右侧黑色长带、末端方扣）。
  2. 被遮挡区域补全：明确说补短裤侧缝、腿部、浅灰背景、夹克下摆等。
  3. 保留清单：脸、发型、发夹、耳坠、服装结构、配色、姿势、构图、光线、画风。
  4. 禁止项：只改目标，不改款式、不新增配饰、无文字、无水印。
- **验收**：出图后做前后对比，先看目标是否完全消失/替换干净，再查邻近小物件是否被连带改掉。实测去两条垂带时，目标清除干净，但左侧工装口袋随黄色带一起消失、腰间腰带细节简化、靴底黄线减弱——这类副作用要如实记录。
- **性质**：整图重绘，不是无损局部修补；未列入保留清单的细节都可能变，不能假设只改了目标。普通编辑不要挂 Multiple-angles LoRA（它带镜头角度倾向）。
- 样例与报告：`projects/character_edit_remove_straps/{clean_ref.png, compare_straps_removed.jpg, report.md}`；去带后的三视图复测在 `three_views_clean/`。

## 关于"手"的最终结论

- 4 条路线都试过：
  1. 提高 H3 分辨率（704×1280）→ 手更差（模型能力，不是分辨率）
  2. SDXL 局部修手 → 单帧能修（denoise 0.42，贴回），逐帧贴回卡在坐标对齐
  3. 整帧 SDXL 重绘 → 悬空手变好，压身上的手变灰块，帧间闪
  4. Wan Animate → 手对了但画面闪
- **根因**：H3 控制信号经 VAE 8 倍空间压缩，手只占 5×5 潜空间格；模型没有"骨骼约束求解"，只是把 control latent 当弱条件，手掌先验最弱。
- 真要做跟手势，只能用 Wan Animate 或真人素材；二次元立绘素材在 3D/骨架检测上也弱。

## 3D 管线 / 网红 AI 动画的差别

- 真正"像 3D 渲染"的动画基本是真 3D 管线（Blender/Maya/UE5 + 动作数据 + AI 重绘/转风格），AI 只负责其中一段。不是视频扩散模型能直接出的。
- 视频扩散模型没有 3D 一致性：每帧重画，转身后的背面靠参考图或先验猜；给再多参考也只是"短镜头够用"。
- 红果漫剧两条路线：日常类 = 静态分层 + 有限动画（图层视差、口型替换）；修仙战斗类 = 真 3D 管线 + 动画师。
- 我们这台机器上的现实落点：单镜头短片段、避开手部和复杂走位、多视角靠三视图参考而不是 3D。
