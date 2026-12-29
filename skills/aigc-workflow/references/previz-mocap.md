# 视频动作 → 3D 预演（SAM3D BVH + Blender 刚性方块人）

适用：要把一段参考视频里的身体动作和镜头运动变成可渲染的 3D 白模参考视频，再交 Seedance/H3 做 AI 出片；角色外观由本地 Qwen 三视图+面部特写在 AI 阶段接管（2026-12-28 新规范：先角色四件套、后场景；云端版权错误立即切本地 H3；见 `SKILL.md` §0）。2026-12-25 首测（`projects/previz_mocap_01`）。

## 结论

- 本机零新下载可跑：ComfyUI 0.45.6 内置 `SAM3DBody_Predict / SAM3DBody_Smooth / BuildPoseFile`，检测目录已有 `sam_3d_body_dinov3_int8_convrot.safetensors`，Blender 5.3.1 原生 `bpy.ops.import_anim.bvh`。
- 不需要自动绑骨：把每节肢体做成一个长方体，整体权重 1.0 绑到一根主骨；关节处放球体/椭球遮缝。无权重绘制、无自动 rig、无软蒙皮。
- 只拿到“骨架视频”不等于拿到动画数据：OpenPose/DWPose/SDPose 的视频是 2D 可视化；3D 动作估计（SAM3D）可导出 BVH，Blender 直接可用。

## 三步命令

```powershell
# 1) 视频 → BVH（ComfyUI 需在 127.0.0.1:8188；源片单人、清楚）
python production_workflow/previz/extract_motion_sam3d.py `
  --video "D:\Downloads\下载.mp4" --out projects/<slug>/motion_full.bvh `
  [--duration 0] [--fps 30] [--width 540] [--smooth-window 7] `
  [--camera-translation centered] [--tag clip]

# 2) Blender：shot.json 里 actors[].type = "mocap"，bvh 指向刚导出的文件
& "D:\SteamLibrary\steamapps\common\Blender\blender.exe" -b --factory-startup `
  -P production_workflow/previz/previz_render.py -- production_workflow/previz/shots/<shot>.json projects/<slug>/render

# 3) 编码/抽帧/contact sheet（系统 Python：Pillow + FFmpeg）
python production_workflow/previz/previz_post.py projects/<slug>/render
```

`shot.json` actor 示例：

```json
"actors": [{
  "name": "dancer", "type": "mocap",
  "bvh": "../../../projects/<slug>/motion_full.bvh",
  "pos": [0, 0, 0], "facing_deg": 0.0, "scale": 1.0,
  "hand_pose": {
    "mode": "point",
    "index_chain": 1,
    "blend_s": 0.2,
    "open_intervals": {"L": [[1.25, 1.9]], "R": [[6.65, 7.4]]}
  }
}]
```

`hand_pose` 可选；不填就保留 SAM3D 的原始五指运动。`index_chain=1` 按 MHR 指根顺序取第 2 条链为食指；`open_intervals` 是“张掌”时间段，其余时间用“食指伸直 + 其余指蜷曲”的单指手型。

## 动作提取（`extract_motion_sam3d.py` 做了什么）

ComfyUI 节点链（API 格式，Python 3.13 的 ComfyUI venv 或系统 Python 均可，脚本只用标准库 + FFmpeg）：

```
LoadVideo → Video Slice → GetVideoComponents
→ SAM3DBody_Predict(run_hand_refinement=true, fov=0, batch_size=32)
→ SAM3DBody_Smooth(strength=1.0, method=gaussian, window=7, rotation_threshold_degrees=30)
→ BuildPoseFile(format=bvh, units=m, fps=30, camera_translation=centered, track_index=0)
→ Save3DAdvanced
```

- 输入先转 540×810（保持比例）30 fps H.264；单人全画幅回退，不需要检测器。多人或多 clip 需改 RT-DETR/SAM3.1 选人。
- **BuildPoseFile 的 API 参数坑**：动态下拉要用平铺的 `"format": "bvh"` 与 `"format.units": "m"`；传嵌套字典会报 `execute() missing ... 'format'`。
- 输出 BVH：126 根 MHR 骨，名称 `Hips`、`joint_002`…，单位米；首帧 Hips 高约 0.924 m。
- 实测：源 1080×1620 / 30 fps / 421 帧（14.03 s）→ BVH 421 帧，**提取 75.1 s**；2 s/60 帧冒烟 15.0 s。
- 源为二维动漫也可估（上半身手势基本对），但腿部是单图先验补的；MHR 输出包含完整五指链，但 SAM3D 的手部 refine 在动漫手套/小手上会把多根手指同时估成近伸直，**手指不能直接信**，需要用 `hand_pose` 约束。**遮挡/大袖子帧可能出现手臂角度误差**。

## Blender 绑定（`previz_render.py` 的 `build_mocap_actor`）

- 导入：`bpy.ops.import_anim.bvh(..., target='ARMATURE', rotate_mode='NATIVE', axis_forward='-Z', axis_up='Y', update_scene_fps=False, update_scene_duration=False)`，避免 BVH 把镜头 JSON 的 30 fps/时长覆盖成 Blender 默认。
- 取 frame 1 姿态下的主关节位置 \(P(name)\)（`pose_bone.head`，armature 空间）。**不要用 `bone.length / bone.tail`**：MHR 一根主骨挂着多根辅助骨，Blender 会把 bone 长度截到最近子骨，长度不对。
- 主骨映射（写死；换 BVH 命名要另写）：
  - 骨盆 Hips，脊柱 034→035→036→037；骨盆腔 Hips→035；躯干 035→肩中心（039/075 的中点），绑 joint_036；颈 110→113；头 113→126。
  - 右臂 039→040→041，左臂 075→076→077；肩 039/075，肘 040/076，腕 041/077；手掌/手指用 042（右）与 078（左）下面的指链单独建（见下）。
  - 右腿 002→003→004→脚（006→008），左腿 018→019→020→脚（022→024）；髋 002/018，膝 003/019，踝 004/020。
- 刚体网格（无手型约束、仅手指版）：基础身体 27 个 + 每手 1 个手掌盒 + 每手 34 个手指部件（17 个指节段 + 12 个关节球 + 5 个指尖）= **97 个 primitive**。每个对象建一个顶点组（骨名）、权重全 1.0，加 Armature modifier，父级设 armature（local 矩阵单位阵，顶点存 armature 空间）。
- **rest pose 坑**：MHR 的 bind/rest 不是自然站姿（腿/脊柱在 rest 里横着摆）。做法是先定义 `deform = pose_bone.matrix @ bone.matrix_local.inverted()`（rest→frame1），在 frame 1 的自然姿态下按解剖轴（X=左右、Y=前后、Z=上）摆好盒子，再对每个顶点乘 `deform.inverted()` 写回 rest 空间。这样动画一播就回到自然姿态，且盒子横截面方向正确。
- 手：每手 1 个手掌盒（腕→5 指根均值，横截面轴向取最远两指根连线）+ 5 条指链（每节 1 个长方体 + 关节球 + 指尖球），每个部件权重 1.0 绑对应指骨。
- **手型约束 `hand_pose`**（2026-12-25 加）：`index_chain=1` 将第 2 条指链（食指）局部旋转清零使其伸直；其余指链按 `curl_angles_deg` / `thumb_curl_angles_deg` 朝掌心弯曲，并用 `blend_s` 在 `open_intervals` 的“张掌”窗口内平滑退回原始手指。仅靠弯曲还不够：蜷曲的其余手指在远处会形成“第二个尖”，所以 point 权重 >0.5 时对非食指指链对象打 `hide_render` 关键帧，远处轮廓只剩“掌 + 一根食指”；进入 `open_intervals` 时恢复。关键帧写入后要恢复 Blender 的插值偏好，否则后续相机会变 CONSTANT。
- 材质：躯干/四肢 0.78/0.80/0.83，关节 0.55/0.58/0.62，脚 0.20/0.22/0.25，头 0.88/0.90/0.92；Workbench 直出。

## 镜头与画幅

**重要修正（2026-12-25，首测第二轮）**：源片不是固定机位。片尾有 Camera 署名，背景白色竖条纹逐帧位移显示：

- 0–2.5 s：镜头左右摇移（dx 约 +52/-80 px 交替，约 1 Hz，以 1080 宽源片计）并伴随 2–6% 的轻推拉；2.4–2.5 s 回到中间；
- 6–14 s：基本稳定但缓慢向左平移，13.9 s 累计约 -98 px。
- 测法：取源片顶部 240 px 的白条纹列剖面，与第 0 帧做 scale+dx 的 NCC 搜索（scale 0.94–1.06、dx ±120 px，每 8 帧采样）；产物 `camera_fit_025s.json`、`camera_panzoom_keys.json`（53 个 [t, dx_px, zoom] 键）。心形气球会漂浮，不要直接拿大心形的竖直位移当镜头。

实现：`shot.camera.camera_motion_keys = [[t_s, dx_px, zoom], ...]` + `camera_motion_reference_width`。每帧按 `atan2(dx/(f_px*zoom))` 算相机 yaw 并把 focal 乘 zoom；`apply_camera_motion_compensation` 以 Hips 为参照点对 mocap 骨架做反向旋转/深度缩放，保持角色在画面里的位置与大小不变，让静态舞台（粉底+白条纹+彩球 props）显示镜头运动。渲染/配准后必须用模板匹配核对 actor shift≈0、scale≈1。

- 基础镜头：85 mm、36 mm 片门、radius 2.15 m、height 1.30 m、target z=1.21、角色 `facing_deg=0`（朝 -Y）。构图：头顶距上沿约 13%，下缘到大腿中部。
- 首测源片：1080×1620（2:3）、30 fps、421 帧；3:4 版 `mocap_dance_14s_3x4.json`（1080×1440，白模 93.16 s）；带镜头版 `mocap_dance_14s_3x4_cam.json`（1080×1440，白模 92.61 s）。
- 2:3 固定镜头白模 + 深度：421 帧 1080×1620，白模 103.24 s、Cycles 深度（1 采样，near 0.5 / far 6.0 m）90.78 s，总 194.39 s。
- `previz_post.py` 的 contact sheet 已按首帧宽高比自适应（<1.2 用 360 高，否则 480×270）。

## 验收与残留（含手部修正）

- 成立：源片动作节拍（0 s 双手到脸侧、2–4 s 单手贴脸/放身侧、6 s 单臂高举、8 s 侧倾+斜举+横臂、9–14 s 单指指向、结尾单手上抬）在白模和 Seedance 中基本对应。
- 成立：带镜头版本在 0–2.5 s 有左右摇移/轻推拉，6–14 s 缓慢左移（对应源片背景条纹测量的 dx 曲线）；Seedance 成片出现相应的镜头/舞台变化。
- 成立（第三轮）：0 s 由张掌/V 字改回双手食指竖在脸侧；单指指向在 0–1 s、4–14 s 多数时间段稳定；Seedance 对长版手部提示词可能误判成 video extension，需用短版骨架。
- 半成立：7 s 源片“画面左侧手张掌 + 另一手单指贴脸”，白模抬臂偏外侧，Seedance 只稳定读出贴脸单指；2–3 s 换手节拍有手位偏移；源片 8 s 等遮挡帧的 3D 手臂有偏；Seedance 对推拉幅度比源片略夸张。
- 最初漏掉镜头运动的原因：角色层位移与背景位移不同步，第一版误判为固定机位。修法就是背景条纹 2D 配准 + 相机运动 + actor 反向补偿。

## 交 Seedance 2.5

- 参考素材：3 张角色三视图（之前锁定角色）+ 1 张去人后的背景板 + 1 段白模视频（`reference_video`）。提示词用 `@视频1` 只给镜头/构图/动作，`@图片1–3` 给角色，`@图片4` 给背景。
- 背景板：Qwen-Image-Edit 从源帧去人（提示词四段式：删全部人物→补同风格竖条纹与爱心装饰→保留配色/2D 背景→禁人物/文字/水印）；产出 832×1248，`projects/previz_mocap_01/assets/background_plate.png`。
- **比例坑**：Seedance 2.5 可选 ratio 只有 adaptive/16:9/9:16/1:1/4:3/3:4/21:9，没有 2:3。reference 模式下传 `adaptive` 实测输出 1280×720（16:9），没有跟随 2:3 参考视频。源是 2:3 时用显式 **3:4**（最近竖屏）重渲白模参考并重跑。
- 首测结果：
  - 16:9 版：任务 `TASK_ID`，286 s，1280×720 / 24 fps / 337 帧 / 14.04 s；`seedance/`。
  - 3:4 固定镜头版：任务 `TASK_ID`，261 s，834×1112 / 24 fps / 337 帧 / 14.04 s；`seedance_3x4/`。
  - 3:4 相机运动版（手部优化前）：任务 `TASK_ID`，315 s；`seedance_3x4_cam/video.mp4`。
  - 手部迭代：`seedance_3x4_cam_hands_v2`（有手指、无单指约束，0 s 仍 V 字；任务 `TASK_ID`，221 s）、`seedance_3x4_cam_hands_v3`（+单指约束/拇指蜷曲，仍 V 字；任务 `bf515c27-bf8e-4189-8675-c543060ffa7e9`，374 s）。
  - **3:4 相机运动 + 手部修正（最终）**：任务 `TASK_ID`，**249 s**，**834×1112 / 3:4 / 24 fps / 337 帧 / 14.04 s / 17,929,850 字节**；`seedance_3x4_cam_hands/video.mp4`。白模 `render_3x4_cam_hands4/whitebox.mp4`（单指轮廓，point 模式隐藏非食指指链）；0 s 双手单指已恢复，9–14 s 单指稳定；残留 7 s 张掌手位与遮挡帧手臂误差。
- 手部提示词：Seedance 2.5 容易把“食指指向”先验成 V 字/比耶；**不要写“不要比耶/V 手势”**（会强化概念），改成正向“只伸出一根食指，其余四指全部弯曲收拢，手型像数字 1”。第一个长版手部提示词被误判为 video extension，报 `InvalidParameter.TaskTypeConstraint`；回到短版骨架、只增补手部段后恢复 reference 模式和 `ratio=3:4`。
- 参考视频公网化：复制到 `ComfyUI-Shared/output`，URL `https://dsh.example.com/comfyui/media?file=<name>&subfolder=&type=output`，提交前 HEAD 200。
- 最终产物：`projects/previz_mocap_01/report.md`、`compare_hands_source_whitebox_seedance.jpg`、`review_hands_v4.jpg`、`source_vs_seedance_hands.mp4`、`seedance_3x4_cam_hands/video.mp4`、`render_3x4_cam_hands4/whitebox.mp4`。

## 本地 MiniMax H3 严格替换版（2026-12-26）

> **2026-12-27 更正：本节 2026-12-26 的两轮 H3 对照（14 秒严格替换、5 秒 Ref2VA A/B）均因参考输入 API 键写法错误，实际没有收到任何参考图或白模视频；其动作、景别、角色与舞台结论全部撤回。** 以下旧记录保留作历史，不要再当作 H3 R2V 的性能证据。根因是 `MiniMaxH3ReferenceToVideo` 的 `ref_images` / `ref_videos` 为 `COMFY_AUTOGROW_V3`，API 必须用扁平键 `ref_images.ref_image_0..N`、`ref_videos.ref_video_0..N`（0 起始；提示标签 `<Picture 1>` / `<Video 1>` 从 1 起始）；旧嵌套字典被 ComfyUI 静默丢弃。

- 严格沿用上面的 3D 预演 Seedance 工作流：同样 4 张参考图（正面/侧面/背面三视图 + 白模背景板）+ 同一条白模参考视频 + 同内容提示词；**只把 Seedance 换成 H3**。
- 白模直接复用 `render_3x4_cam_hands4/whitebox.mp4`，不重新生成预演；H3 用 `MiniMaxH3ReferenceToVideo` 的 `ref_images`（4 张）+ `ref_videos`（白模视频）单次生成，不走 depth ControlNet、不加首帧 guide、不用 Qwen-Image、不额外生成关键帧。
- 必要的 H3 格式转换：白模 30fps→24fps、缩到 576×768、尾部克隆 8 帧到 345 帧；提示词只把 `@图片N`/`@视频1` 改为 `<Picture N>`/`<Video 1>`。H3 单次生成 345 帧（17k+5）后裁到 337 帧，对齐 Seedance 的 14.04s。
- 参数：`minimax_h3_fl2va_pruned_w6a8`、8-step turbo LoRA 1.0、8 步、cfg 1.0、euler/simple、ref_image_size match、576×768、seed 20261226、静音。
- 实测：project `projects/previz_h3_01`；prompt id `TASK_ID`；12 分 42 秒；raw 345 帧→337 帧、576×768、24fps、14.04s、QC passed；4 张参考图+视频全部来自原 Seedance 运行。
- 结果：身份/服装保持和单指手型达到可用水平，明显好于上一版“旧深度+H3+Qwen 首帧”；但比 Seedance 景别更宽（0s 已露膝/靴）、舞台被重新解释（新增气球/拱形装饰）、手臂动作更容易对称化、镜头跟随意松。严格按白模+参考图验收时，Seedance 仍更稳。
- **后续根因诊断（2026-12-26，重要）**：上一轮严格替换不等于 H3 的真实 R2V 上限。当时本地只有 `fl2va` 主模型和 `fl2v_turbo_8step` LoRA，而 `MiniMaxH3ReferenceToVideo` 官方要求 `ref2va`；R2V 默认 20 步不启用 turbo，严格参考建议 20–25 步；另用了 576×768 和 Seedance 风格提示词。详见 `projects/previz_h3_01/report.md` 的“根因诊断”。
- **正确 Ref2VA 的 5 秒 A/B（2026-12-26，已实测；2026-12-27 发现参考输入未送达，旧结论撤回）**：`projects/previz_h3_ref2va_01`。下载 `minimax_h3_ref2va_pruned_w6a8`（SHA 校验一致），取 14 秒白模的 4.00–9.17 秒诊断段（124 帧、24fps、768×1024），4 张参考图 + 白模视频，六段英文 Ref2VA 提示，**25 步、无 turbo、`res_multistep/simple`、cfg 1.0**。生成 16 分 39 秒，prompt `TASK_ID`。**历史结果：画质基本追平 Seedance、当前够用并冻结**（仍不及网上官方 2K 展示，但不再优化）。**该轮记录的“真正硬伤是动作复刻”等参考服从度结论因 4 图+1 视频实际未送达而撤回**；画质验收继续按用户口径冻结。Seedance 2.5 同一段在动作绑定上明显更强这一比较也需用修复接线后的 H3 结果重做。

### 2026-12-27 修正接线后的复核

- 修复：`production_workflow/pwlib/h3.py`、`run_h3_previz.py`、`run_h3_ref2va.py`、`h3_dance_submit.py` 改用扁平键 `ref_images.ref_image_0..N`、`ref_videos.ref_video_0..N`；采样参数不变。旧问题同样影响经由 `pwlib/h3.py` 生成的深度控制分段：四段各自的参考图都未送达，ControlNet 与 AddGuide 接线正常；深度尚未重跑。
- 已复测：原 Ref2VA 仅改接线和输出名，768×1024 / 124 帧 / 24fps / 25 步 / cfg 1.0 / `res_multistep/simple` / seed `20261227` / 4 图 + 1 视频，任务 `TASK_ID`，耗时 4002 秒。
- 结果：面部、发饰、斜挎带、景别、换手、斜举明显改善；手指角度与时序仍有偏差；第 3 秒提示词与白模的左右动作互相矛盾；深度控制未重跑。证据：`~/Documents/Codex/2026-12-26/new-chat-2/outputs/{ref2va_fixed_api.json,H3_fixed.mp4,motion_AB.mp4}`。
- 下一步：先修正第 3 秒左右手提示冲突，再用修复后的脚本重跑深度控制与严格动作对照；在此之前保留旧的已验收 Seedance 2.5 作为严格动作基线。

### 2026-12-27 单角色白模默认：C 优化（736×1312，参考 288×512，原生 6 步）

- 入口：`python production_workflow/pfw.py h3-ref2va --prompt-file prompt.txt --front front.png --back back.png --stage face.png --video whitebox_736x1312_24fps_124.mp4 --out-dir runs/c_01`；实现 `production_workflow/pwlib/h3_ref2va.py`。
- 默认：`minimax_h3_ref2va_pruned_w6a8`、**无 Turbo/LoRA、6 步**、cfg 1.0、`res_multistep/simple`、shift 12/3、seed `20261227`、**736×1312**、124 帧、24fps、静音；动作参考短边 **288**，节点 27 先以 `area`、**288×512**、`crop=disabled` 缩放，再进 `ReferenceToVideo`。特定角色新任务按 §0 四件套：正面 `<Picture 1>` + 侧面 `<Picture 2>` + 背面 `<Picture 3>` + 脸部特写 `<Picture 4>`（`--front --side --back --stage face`，节点 32/33/34/35）；旧的三图/两图方案仅作历史兼容；API 用 `ref_images.ref_image_0..N` / `ref_videos.ref_video_0` 扁平键（0 起始）。其余 E 参数与接线不变。
- 覆盖：**`--steps 8` 回退 E**；`--steps 15|25` 仍可选；`--side/--back/--extra-ref`（参考顺序 front→side→back→stage→extra，≤9 张）；`--width/--height/--fps/--frames/--seed/--cfg/--sampler/--scheduler/--shift-video/--shift-audio/--ref-short-edge/--ref-image-size/--negative-prompt`。旧 N6/E 用 `--width 768 --height 1024 --ref-short-edge 384`（E 再加 `--steps 8`）复现；自定义画幅时白模必须同画幅、同 fps、同帧数，否则报错（不静默裁切）。141 帧是测试长度，默认仍 124，可变 `17k+5`。
- 效果/耗时：C 基准同 141 帧/同三图/同种子，旧生产 **791.72s**，C **624.08 / 665.31s**，用户肉眼未见明显差异；C+D 复测 653.17/641.42s 无稳定收益，不改显存预留。4 步原生与 4 步 LoRA 均脸部异常，不设默认。历史 N6 768×1024/384×512：6 步 408.008s、8 步 547.661s；历史 E 正面缓存 476.636s、全转身 548s。
- 证据：`~/Documents/Codex/2026-12-26/new-chat-2/outputs/h3bench_cd/summary.csv`、`work/h3bench/C/workflow.json`、`h3bench_cd/C2.mp4`；离线测试 `production_workflow/tests/test_h3_ref2va_whitebox.py` 断言 C 默认图与实测 C 图逐节点一致、旧 N6/E 显式覆盖兼容。
