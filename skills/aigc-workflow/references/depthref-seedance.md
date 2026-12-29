# 深度参考 → 云端 Seedance 2.5 工作流（2026-12-26 用户验收）

## 何时用

- 已有一段的动作深度视频（MoGe 深度、3D 深度渲染序列等），目标是把深度里的构图/镜头/粗动作迁移到一张 2D 角色立绘 + 背景上。
- 需要保留目标角色的脸、发型、服装和背景，而不是把源视频的演员/衣服一起搬进来。
- 接受“粗动作 + 构图”级别；不需要逐拍、逐指精确锁定。需要精确手型时走 3D 角色体积代理 + BVH/手指骨路线。

本机参考实现（用户确认“这版可以”）：`C:\Users\USERNAME\AIGC\projects\depthref_seedance_01\`。完整逐步命令见 `workflow.md`、报告见 `report.md`。

> **2026-12-28 新规范优先于本页历史最小配置**：特定角色先用本地 Qwen-Image-Edit 锁 `fullbody → front/side/back + face` 四件套（见 `SKILL.md` §0），再把四张全部作为参考图，场景图放其后；本页“只一张正面也能跑”是 2026-12-26 历史测试，不是新任务的最小素材。云端返回版权/策略错误立即切本地 MiniMax H3，不重试云端。

## 验收样例

- 深度：旧 `anime_blue_dance/build/final_depth.mp4`，576×864、24fps、337 帧、14.04s；左右各补 36px 黑边到 3:4（648×864）。
- 参考图：旧蓝发角色全身图（`@图片1`）+ 粉色舞台（`@图片2`）；参考视频：补充黑边后的深度（`@视频1`）。
- 模型/参数：`seedance-2-5-260628`、14s、720p、`ratio=3:4`、静音、无水印、2 张参考图 + 1 段参考视频、677 字提示词。
- 任务 `TASK_ID`，346s；成片 834×1112、24fps、337 帧、14.04s、20,056,301 字节、无音轨。
- 通过项：角色身份、长裙、粉色舞台、中近景；没有旧 H3 那种明显源体型牵引；0/6/7s 单臂高举等大动作大致跟上。
- 已知不通过：1.5s 张掌没生成（成片双手单指）；4s 源手臂体侧/胸前变成单拳举起；9s/12s 双手单指变成拳头或单臂高举；逐拍与手型不锁。

## 流程

### 1. 深度输入

1. 检查：24–60fps、帧数/时间戳正确、时长与输出匹配；输出 14s 时深度 14.04s 可用。
2. Seedance 无 2:3 档。深度为 2:3、输出要 3:4 时，左右补黑边到 3:4；不要拉伸或裁人物：

```powershell
ffmpeg -y -v error -i final_depth.mp4 `
  -vf "pad=648:864:36:0:black" `
  -c:v libx264 -crf 16 -preset medium -pix_fmt yuv420p -r 24 -an `
  source_depth_3x4pad.mp4
```

公式：高 864，目标宽 = 864×3/4 = 648，左右各补 36px。

### 2. 角色/背景图

- 新规范：角色放最前（front、side、back、face 四张本地 Qwen 四件套），干净无人背景图放其后；顺序决定编号。
- 历史 2026-12-26 测试只用一张正面全身图也能跑；现在不作为新任务最小配置。角色图白底可以接受。
- target 外观由角色参考决定，所以提示词里必须写明角色体型/服装按图片、不要跟随深度源轮廓；云端提示词不写作品名/角色名。

### 3. 公网化

把三件素材复制到 `C:\Users\USERNAME\AppData\Local\Comfy-Desktop\ComfyUI-Shared\output`，URL 形如：

```text
https://dsh.example.com/comfyui/media?file=<文件名>&subfolder=&type=output
```

提交前 HEAD 验证 200 + Content-Type。云端 只收公网 URL；参考视频不接受本地路径/Base64。

### 4. 提示词

四段：素材分工 → 替换指令 → 镜头/动作 → 全局约束。核心：

- `@视频1` 只提供镜头运动、景别、站位、动作时序、身体/手臂/头部/头发/裙摆的空间运动；不要继承深度图的灰度、黑色/深灰背景、暗斑或灰模外观。
- `@图片1` 负责角色身份/发型/服装/配色；`@图片2` 负责背景。
- 角色体型、服装结构按 `@图片1`，不跟随源深度人物的体型/服装/袖子形状。
- 景别/构图/机位/动作由 `@视频1` 决定；不切镜、不重新设计运镜。
- 明确“背景铺满、不保留黑边”；写画幅（3:4）。
- 结尾：高质量二维动漫，清晰线稿、赛璐璐平涂；排除 3D CG、写实、Live2D 纸片感、灰度图、水印、字幕、边框、分屏。
- 不要写“不要比耶/V 手势”等否定手势；会反向强化该概念。不要加长版手部/动作清单，容易被判成 video extension（`InvalidParameter.TaskTypeConstraint`）。本版是短分工提示，手型由深度和模型自行补全。

完整本次提示词见 `projects/depthref_seedance_01/prompt.txt`；骨架模板见项目 `workflow.md`。

### 5. 配置与提交

`request_config.json` 关键字段：

```json
{
  "model": "seedance-2-5-260628",
  "duration": 14,
  "resolution": "720p",
  "ratio": "3:4",
  "generate_audio": false,
  "watermark": false,
  "prompt_file": "prompt.txt",
  "reference_image_urls": ["<角色URL>", "<背景URL>"],
  "reference_video_urls": ["<深度URL>"]
}
```

运行 `run_seed_previz.py`（从 `previz_mocap_01/seedance_3x4_cam_hands/` 复制的 云端 提交脚本）：

```powershell
python run_seed_previz.py --timeout 3000
```

- 无 `task_id.txt` 才提交；有则续查，防止重复计费。
- 成功后写 `task.json`、`video_url.txt`、`download.json`、`video.mp4`。
- 不要用本地 MiniMax H3 替代这一步；本工作流走 `SEED_API_BASE_URL` 指定的云端服务。

### 6. 验收

```powershell
ffprobe -v error -show_entries stream=width,height,r_frame_rate,nb_frames:format=duration,size -of json video.mp4
python make_compare.py
```

- 本次期望：834×1112、24fps、337 帧、14.04s、无音轨。
- 对比图/四画面同步视频分别保存在 `compare_source_depth_h3_seedance.jpg`、`source_depth_seedance_side_by_side.mp4`。
- 验收场景时看：角色身份/服装、背景、构图、粗动作；再看手型/逐拍是否达到用途。本版手型不锁是已知限制，不是偶发错误。

## 关键结论

1. **Seedance 2.5 的深度/白模参考是空间参考，不是逐帧硬约束**；目标外观保留较好，但动作和手型会由模型按舞蹈先验补全。
2. **深度不含手指/左右手语义/遮挡**，通用源深度也不含目标体型；直接用旧 MoGe 深度只能作为构图/粗动作参考。要精确绑定，必须做目标角色低模体积代理 → 深度/灰模序列，并保留 BVH/手指骨和细时间轴。
3. **2:3 深度 → 3:4 输出**要预处理黑边并写“不保留黑边”；Seedance 无 2:3 档，`adaptive` 在 reference 模式不跟随参考比例（本机实测落 16:9）。
4. **长提示词风险**：负向手势词、长手部清单会破坏手型或触发 `TaskTypeConstraint`；保持短分工，先把参考和构图跑稳。
5. **用户验收**：这版在 2026-12-26 通过，作为可复用基线；不把“精细动作/手指绑定”标为已解决。
