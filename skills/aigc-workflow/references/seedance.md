# 云端 Seedance（Seedance 2.0 / 2.5）：调用、首尾帧与素材上传

入口：通过环境变量 `SEED_API_BASE_URL` 指定服务地址，同一把平台 API Key 还用于 Seedream 5.5 与 Seed Audio 1.5。

> **2026-12-28 起特定角色硬规范**：任何特定/已有角色先用本地 Qwen-Image-Edit 锁定四件套（白底全身 → `front/side/back` 三视图 + `face` 面部特写），再把四张全部作为 `reference_image`（无人场景图放在角色之后）；禁止用 Seedream/Cogview/文生图补角色。云端提示词只写外形，不写作品名/角色名/IP 名。只要返回版权/策略类错误（如 `OutputVideoSensitiveContentDetected.PolicyViolation`），立即停止云端重试并切换本地 MiniMax H3，不再删名或换模型试错。下文历史样例中的三张/单张角色参考仅保留为当时的测试记录，不作为新任务的最小配置。

## 本机节点与环境

- 工作副本：`C:\Users\USERNAME\AIGC\ComfyUI-SeedAPI\`（`seed_api.py`、`nodes.py`、`__init__.py`）；安装副本在 ComfyUI 的 `custom_nodes\ComfyUI-SeedAPI\`。
- 节点：`SeedAPISeedanceVideo`（显示名「SeedAPI Seedance 视频」）、`SeedAPISeedreamImage`、`SeedAPISeedAudio`，分类 `seed_cloud`。
- 改节点后：复制到安装副本 → `POST http://127.0.0.1:8188/v2/manager/reboot`（JSON body `{}`）→ 用 `GET /object_info/SeedAPISeedanceVideo` 确认加载。
- Key 只走旁路，不进工作流：环境变量 `SEED_API_KEY` / `SEED_CLOUD_KEY` → `SEED_API_KEY_FILE` → `~/.seed_api_key` → `~/.dsh/.credentials.yaml` 的 `SEED_API_KEY` 行（允许行首缩进）。
- 视频输出写到 `ComfyUI 输出目录\seed_cloud\seedance_<时间>_<随机>.mp4`；节点输出 `VIDEO`、任务 ID、本地文件路径，并带预览。

## 模型与参数

下表为客户端使用的模型别名。将 SEED_API_BASE_URL 设为兼容服务的 HTTPS 根地址，不含 /api/v3。若服务端型号不同，在本地环境变量 SEED_API_MODEL_MAP 中填写 JSON 对象，例如 `{"seedance-2-5-260628":"your-model-id"}`。客户端在请求发出前替换别名。未配置映射时按原值发送。直接使用 HTTP 时请填写服务端的实际型号。接口支持范围以服务商为准。


| 节点下拉值 | 模型 key | 时长 | 分辨率 |
|---|---|---|---|
| Seedance 2.0 Mini | `seedance-2-0-mini-260615` | 4–15 s | 480p / 720p |
| Seedance 2.0 Fast | `seedance-2-0-fast-260128` | 4–15 s | 480p / 720p |
| Seedance 2.0 | `seedance-2-0-260128` | 4–15 s | 480p / 720p / 1080p / 4K |
| Seedance 2.5 | `seedance-2-5-260628` | 4–30 s | 480p / 720p / 1080p / 4k |
| Seedance 2.5 Flash | `seedance-2-5-flash-261115` | 4–30 s | 480p / 720p |

- 画幅 `ratio`：`adaptive`、`16:9`、`9:16`、`1:1`、`4:3`、`3:4`、`21:9`，默认 `9:16`。
- 其余参数：`generate_audio`（默认 True）、`watermark`（默认 False）、`duration`（节点默认 4）、`resolution`（默认 480p）。
- `4k` 输入会按模型归一成 `4K` 或 `4k`；模型列表用 `GET /v1/models` 核对，别用 `/v1/chat/completions`（实测 404）。
- 节点填 `rerun_tag` 之外的输入相同时命中 ComfyUI 缓存，不会重新提交；改 `rerun_tag` 才会重新计费。超时后保留任务 ID，用 GET 续查，别重复 POST。
- 实测（2026-12-16）：Mini、480p、9:16、4 s、静音，约 108–125 秒返回；成片 496×864、24 fps、97 帧、4.04 s。

## ComfyUI 用法

1. 新建或打开工作流，搜索并添加「SeedAPI Seedance 视频」。
2. 填 `prompt`（建议中文直接写；节点内部 UTF-8 提交），选 `model`、`duration`、`resolution`、`ratio`，按需开关音频/水印。
3. 首帧有两种入口，二选一：
   - 本地图：`LoadImage` → 节点 `first_frame`（IMAGE）。节点会转成 JPEG（quality 92）Base64 data URL 内联提交。**云端 官方只承诺 HTTPS 直链，Base64 路径在 云端 网关未做干净样例验证；报参数错时改用 URL。**
   - 公网图：把地址填 `first_frame_url`。两项同时填会直接报错。
4. 尾帧：把公网 HTTPS 直链填 `last_frame_url`。当前节点的尾帧只支持 URL，没有 `last_frame` IMAGE 入口。
5. 要首帧+尾帧过渡，两帧都走 HTTPS 直链最稳；提示词写「镜头从第一张图平稳过渡到第二张图」。接口顺序是先 `first_frame` 后 `last_frame`，role 名不能省。
6. 参考素材模式（全模态参考）在 `reference_image_urls`、`reference_video_urls`、`reference_audio_urls` 中各填公网直链，每行一个。**Seedance 2.0 的 reference_image/reference_video 全模态参考与 first_frame/last_frame 互斥，同一请求只选一种模式。**
7. 运行即阻塞轮询（默认 3 s 一次、最长 1800 s）；`status=succeeded` 后自动下载 `content.video_url`。中断/超时不会取消远端任务，任务 ID 在节点输出里。阻塞式意味着生成期间该工作流一直显示执行中、占用一个队列位。

## 三视图多参考生成角色动作（2026-12-25 实测）

- 入口：多模态参考模式。`content` 里放 1 段 `text` + 3 个 `role: reference_image`（正面 / 侧面 / 背面各一张），三张图都用公网 HTTPS 直链；正文用 `@图片1/@图片2/@图片3` 写明每张图的视角和用途。
- 实测：`seedance-2-5-260628`，8 s、720p、9:16、静音、无水印，三张去垂带三视图作参考；从提交到下载约 164 秒，成片 720×1280、24 fps、193 帧、8.04 s。
- 结果：脸型、发色、服装主结构和配色保持住了；正面→侧面→背面→越过肩回眸能在一个连续镜头内完成，没有切镜，三视图参考确实有效。
- 关键坑：
  1. **三视图本身不一致的细节会被视频模型“合理补全”**，不会自动纠正：正面 2 枚发夹、侧面看不到、背面约 1 枚 → 视频里变成 3–4 枚；背面也被补了一条三视图没有的绕背带。先修三视图再出视频。
  2. 写“全身始终完整入画”仍可能被推成近景：实测 6 s 后成近景、约 3 s 后脚部开始出画。要严格全身，提示词写“镜头完全固定，不推近、不拉远、不变焦、不裁切”，并接受模型仍可能轻微移动；必要时改用首帧/尾帧或分段。
  3. 转身方向可能镜像：提示指定朝画面右侧转，实际朝左侧转；侧视图因此不是参考的右侧面。验收时按画面实际方向判断。
  4. `first_frame`/`last_frame` 与 `reference_image` 在 Seedance 2.0 互斥；三视图只能走参考模式，不能同时把正面再当首帧。2.5 的首帧 + 参考写法未实测，先不要混用。
- 样例项目：`C:\Users\USERNAME\AIGC\projects\seed_character_action_01\`，含 `prompt.txt`、`request.json`、`run_seed_ref.py`、`report.md`。

## 固定场景 360° 环绕（2026-12-25 实测）

- 选型：360° 环绕优先用“全景切片法”：本地生成一张 2:1 大广角/全景空镜，再用 `pfw.py pano` 切 4 个 90° yaw 的 16:9 视角作为 云端 `reference_image`。独立生成 4 张场景图容易在光照、河道走向和栅栏位置上互相打架；同一张源图切出的四向图更一致。**但要锁人物与场景的相对朝向，必须用“人物+场景合成锚点 + 首尾帧分段”，只用独立参考图会让两者各自旋转。**
- 本地场景：Krea2 5-LoRA 文生图，2048×1024，8 步，cfg 1.0，seed 20261226，约 38–55 秒。提示词写的是等距柱状 360°，实际输出更接近 2:1 广角横景，并非严格全景；作为“大角度背景”可用。
- 切片：`pfw.py pano --yaws 0,90,180,270 --hfov 90 --width 1024 --height 576`，产出 4 张 1024×576 视角。
- 云端 请求：`seedance-2-5-260628`，10 s、720p、16:9、静音、无水印，7 张 `reference_image`（3 张角色三视图 + 4 张场景方向）；提交到下载约 233 秒，成片 1280×720、24 fps、241 帧、10.04 s。
- 提示关键：`@图片1–3` 角色，`@图片4–7` 场景方向；明确“四张场景图是同一连续场景的四个方向，不是四个镜头，不是四宫格”；写“全片一镜到底，摄影机以角色为圆心完整环绕 360°，角色始终居中全身入画，固定距离/焦段，不推近、不裁切、不切镜”。背景不要保留灰色摄影棚。
- 结果：场景一致性通过：环形水塘、堤顶土路、木栅栏、芦苇、远山和夕阳在同一空间逻辑下连续变化；角色居中、全身入画；镜头完成一圈。问题：10 s 内正面/背面停留偏长、不是匀速；角色高领被改成围巾状，发夹仍变 3 枚，背面短裤有短裙感。角色漂移与上一轮三视图不一致同源，先修三视图再重跑。
- **人物/场景相位坑（同日复测）**：首版 7 张独立参考的 10 s 成片里，人物和背景各自旋转，背景相位超前约 90°：0 s 正面/水塘（对）、5 s 背面/夕阳（应为芦苇）、9.95 s 正面/土路（应为水塘）。仅补文字相位表重跑，背面阶段改善但首尾仍漂，说明参考模式锁不住相位。修复：本地 Qwen-Image-Edit 4-step 把角色合成到四个场景方向，得到“人物+场景”锚点；改用**首尾帧模式**分两段 5 s、各 180°：正面/水塘→背面/芦苇，背面/芦苇→正面/水塘；同一背面锚点直接 concat。成片 1280×720、24 fps、242 帧、10.08 s，接缝无可见跳变。首尾帧模式必须 `ratio=adaptive`（输出跟随首帧，显式 16:9 报 `InvalidParameter.TaskTypeConstraint`），且与参考图模式互斥。详见 `projects/seed_scene_orbit_01/report_phase_fix.md`。
- 首尾帧：Seedance 参考图模式与首帧/尾帧模式互斥；参考模式没有精确首帧锚点。要严格首尾构图，用首尾帧模式单独测，不要在同一请求混用；首尾帧请求里 `ratio` 用 `adaptive`。
- 样例：`C:\Users\USERNAME\AIGC\projects\seed_scene_orbit_01\`，含 `report.md`、`prompt.txt`、`request.json`、`scene_views/`、`scene_vs_video.jpg`、`video.mp4`。

## 直接调 API

提交：`POST ${SEED_API_BASE_URL}/api/v3/contents/generations/tasks`，请求头 `Authorization: Bearer <key>`、`Content-Type: application/json`。首尾帧请求体：

```json
{
  "model": "seedance-2-0-mini-260615",
  "content": [
    {"type": "text", "text": "镜头从第一张图平稳过渡到第二张图。"},
    {"type": "image_url", "role": "first_frame", "image_url": {"url": "https://example.com/first.png"}},
    {"type": "image_url", "role": "last_frame", "image_url": {"url": "https://example.com/last.png"}}
  ],
  "duration": 4,
  "resolution": "480p",
  "ratio": "9:16",
  "generate_audio": false,
  "watermark": false
}
```

只做首帧时删掉 `last_frame` 那一项；文生视频只保留 `text`。多模态参考把 `role` 换成 `reference_image` / `reference_video` / `reference_audio`，对应字段 `image_url` / `video_url` / `audio_url` 的 `url` 仍填完整直链。

查询：`GET ${SEED_API_BASE_URL}/api/v3/contents/generations/tasks/{id}`。返回 `queued/processing/running` 继续等；`succeeded` 从 `content.video_url` 下载（保留完整签名查询参数）；`failed` 读 `error.code` 与 `error.message`。云端 返回的 504/Timeout 或超时不等于任务消失。

本机参考实现：`seed_api.py` 的 `build_video_content()`、`submit_video_task()`、`wait_video_task()`；三个节点可用 `python -m py_compile seed_api.py nodes.py __init__.py` 自检；独立脚本里别用 `import nodes`（会撞 ComfyUI 的 `nodes.py`），需要时用 importlib 按文件名加载。PowerShell 5.1 提交含中文的 JSON 必须转成 UTF-8 字节再发，或直接用 Python 的 `json.dumps(...).encode("utf-8")`；否则中文会变成 `?`（实测 9 个汉字变 9 个 `0x3F`）。

## 首尾帧/参考视频怎么上传

云端 服务端要能匿名拉取素材：**必须是公网 HTTPS 直链，不能是 `127.0.0.1`、局域网地址、带登录 Cookie/防盗链的页面**。本地路径、只支持本机访问的 URL 都不行。官方文档对图片/视频只写了 HTTPS 链接；节点里首帧的 Base64 是额外兼容路径，视频参考只接 URL（不能 Base64/本地路径）。

- 临时图床：把首/尾帧传到直链图床或临时文件托管，拿到形如 `https://host/xxx.png` 的 URL。先自检：

  ```bash
  curl -I -A "Mozilla/5.0" "https://host/xxx.png"
  ```

  必须返回 `200` 且 `Content-Type: image/png|image/jpeg`；若是 `text/html`，拿到的是落地页或防盗链页面，需取真正直链或加正确 Referer/User-Agent。临时链接会过期。
- 本机临时暴露：用 cloudflared 命名隧道，在 `C:\Users\USERNAME\.cloudflared\config.yml` 给测试域名加一条指向本地 HTTP 服务（例如端口 18080、素材目录）的 path 规则，重启 cloudflared，然后访问 `https://<域名>/<path>/<file>.png`。用完恢复原 config 并重启隧道。**Cloudflare 边缘可能继续缓存已抓取过的精确 URL 约 2 小时**；路径已撤仍可能返回旧图，换随机 query 可绕过缓存检查。
- cloudflared 快速临时隧道容易 429；优先命名隧道或图床。注意临时托管的素材（尤其人像/视频）在服务端可能保留到过期。
- 参考视频：**只接受公网 URL**；帧率需在 24–60 fps 且时间戳正确。用 PyAV 转码时显式设 `frame.pts` 和 `frame.time_base`：

  ```python
  vf = av.VideoFrame.from_ndarray(img_bgr, format="bgr24")
  vf.pts = i
  vf.time_base = Fraction(1, fps)
  ```

  不设会出现 `avg_rate=7872/1`、时长 0.04 s，被网关以 `InvalidParameter ... video frame rate ... must be less than or equal to 60` 拒绝。转完用 ffprobe 核对 `r_frame_rate`、`nb_frames`、`duration`（实测修好后 720×1248、24 fps、13.67 s、2,210,509 字节）。
- 首尾帧/参考素材冲突、或只上传一半就提交，常表现为 HTTP 400 参数校验失败；先检查每个条目是否有 `role` 和正确的 `image_url`/`video_url`/`audio_url`。

## 错误与解决

| 症状 | 原因 | 处理 |
|---|---|---|
| 中文提示词执行成问号/内容不符 | PowerShell 5.1 字符串 body 编码 | 用 UTF-8 字节或 Python 提交；改完用成片内容核对 |
| 提交返回 HTTP 401 | Key 错或分站不对 | 检查 Bearer；同一把 key 先打 `/v1/models` |
| `Unknown template_key` | 模型 key 不在当前分站开放列表 | `GET /v1/models` 复制 `data[].id` |
| `/v1/chat/completions` 404 | 走错 API | 生成接口是 `/api/v3/contents/generations/tasks` |
| `InvalidParameter ... frame rate ... <= 60` | 参考视频 PTS 缺失，avg_rate 变成 7872/1 | 按上节重转，显式 PTS；ffprobe 复核 |
| `InputImageSensitiveContentDetected.PrivacyInformation ... may contain real person` | Seedance 2.0/2.5/2.6 网关不接受真人人脸图片/视频（`content[1]` 就是首张图） | 换非真人/插画/虚拟角色素材；真人素材走本机 H3 + `face-lock.md`，别反复重试 |
| 首帧 IMAGE 和 URL 同时填报错 | 节点参数二选一 | 只留一种；正式任务优先 HTTPS URL |
| 尾帧上传失败/参数错 | 节点尾帧只有 URL；本地路径不是 URL | 上传后把 HTTPS 直链填 `last_frame_url` |
| 参考视频提交失败 | 填了本地路径/Base64，或 fps 不对 | 上传公网 URL，按 24–60 fps 重转 |
| 图床返回 403/HTML | 临时图床要求 Referer/UA 或需要落地页取链 | 用浏览器可访问直链；`curl -I` 验证 Content-Type |
| cloudflared 429 或旧图仍在 | 快速隧道限流；Cloudflare 缓存 | 换命名隧道/图床；撤销路径后仍见到旧图属缓存 |
| 任务超时 | 远端仍在跑 | 保存任务 ID，继续 GET；不要重复 POST 产生新任务 |
| 图片/音频 504 `Timeout` | 同步接口超时但任务可能继续 | 用响应 `request_id` 查 `GET /openapi/results/{prompt_id}`；不要重提 |
| 重跑仍是旧片 | ComfyUI 输出缓存 | 改 `rerun_tag`；重提会再次计费 |
| 查询返回 404 | 路径里的任务 ID 不完整或已过期 | 从提交响应完整复制 id；查 `/v1/models` 确认 key 分站 |
| 参考片段/音频被拒绝 | Seedance 2.0 全模态参考与首尾帧模式混用 | 同一请求只留首尾帧或只留参考素材 |

## 真人素材的边界与替代

网关对含真人人脸的参考图/视频会以 `InputImageSensitiveContentDetected.PrivacyInformation` 拒绝，Seedance 2.0/2.5/2.6 都在此列；换首帧人物同样会被拦截。需要真人角色时，本机路线是 MiniMax H3 深度/首帧控制出片，再用逐帧 inswapper 锁脸（见 `face-lock.md`）；Seedance 继续用于非真人、风格化或虚拟角色素材。

## 白模预演参考视频（3D previz → Seedance 2.5，2026-12-25 首测）

- 输入：1 段 10s 白模视频（`reference_video`）+ 7 张 `reference_image`（3 张角色三视图 + 4 张绿茵大堤方向图）；`seedance-2-5-260628`，10s、720p、16:9、静音、无水印。共 8 个文件（上限 12），白模 10s 在参考视频 2–15s 范围内，24fps。
- 提交到下载 208s；成片 1280×720、24fps、241 帧、10.04s、无音轨。脚本 `projects/previz_seedance_01/run_seed_previz.py` 在 `build_video_content` 同时传 `reference_image_urls` 和 `reference_video_urls`。
- 结果：镜头运动、环绕方向、全身居中、接地、角色身份与服装跟住；无切镜、无推近、无变焦。残留：0s 背景不是要求的 @图片4 水塘/双树/栅栏，而是类似 @图片5 的堤顶河道；水塘约 2.5s 才出现；5s 夕阳、10s 芦苇基本对上；背景转速不匀。文字硬写“0s/5s/10s 对应场景”只能部分约束相位。
- 结论：白模参考视频对运镜、走位、接地是强控制；对人物↔背景逐拍相位仍是概率性控制。要锁相位，需要把场景烘进白模或使用“人物+场景”首尾锚点分段；详见 `projects/previz_seedance_01/report.md`。

## 动作复刻白模参考（视频→3D 预演→Seedance 2.5，2026-12-25）

- 输入：4 张 `reference_image`（3 张薄荷绿角色三视图 + 1 张 Qwen-Image-Edit 从源帧去人得到的粉色舞台背景板 832×1248）+ 1 段动作白模视频（`reference_video`，先用 SAM3D 导出 BVH，再由 Blender 方块人渲染；流程见 `previz-mocap.md`）；14 s、720p、静音、无水印。
- **画幅坑**：Seedance 2.5 没有 2:3 档（只有 adaptive、16:9、9:16、1:1、4:3、3:4、21:9）。reference 模式传 `adaptive` 时，2:3 白模参考实测输出 1280×720（16:9），不会跟随参考视频比例；要竖屏就显式写 `ratio`，源 2:3 选最近的 **3:4** 并重渲 3:4 白模参考。
- 结果：16:9 版任务 `TASK_ID`，286 s，1280×720/24fps/337 帧/14.04s；3:4 版任务 `TASK_ID`，261 s，**834×1112/24fps/337 帧/14.04s**。固定中近景、动作节拍、角色身份（双黑发夹/红耳坠/白夹克绿边/斜挎带/立体口袋）与背景稳定；第一期白模手掌是单块盒、不表达手指，0 s 手型变成张开手掌。
- 提示词分工：`@视频1` 只负责镜头/构图/动作时序，`@图片1–3` 角色，`@图片4` 背景；白模的灰块/暗背景必须明令不继承。素材：`projects/previz_mocap_01/`（`report.md`、`compare_cam_source_whitebox_seedance.jpg`、`source_vs_seedance_cam.mp4`、`seedance_3x4_cam/video.mp4`）。
- **镜头运动版**：源片背景白条纹配准显示 0–2.5 s 左右摇移 ±80 px + 2–6% 推拉、6–14 s 缓左移约 98 px；白模加 `camera.camera_motion_keys` + actor 反向补偿 + 粉条纹/彩球占位舞台；提示词不再写“固定机位”，改为明确跟随 @视频1 的摇移/推拉/左移并说明占位背景由 @图片4 替换。任务 `TASK_ID`，315 s，834×1112/24 fps/337 帧/14.04 s；成片出现相应镜头变化，残留推拉幅度略夸张、手指手势变张掌。
- **手部修正最终版**：白模加五指和 `hand_pose`（食指伸直、其余指蜷曲，point 模式隐藏非食指指链，张掌窗口恢复）；提示词正向写“只伸出一根食指，其余四指全部弯曲收拢，像数字 1”，不写“不要比耶/V 手势”。任务 `TASK_ID`，249 s，834×1112/24 fps/337 帧/14.04 s；0 s 双手单指已恢复，9–14 s 单指稳定；残留 7 s 张掌手位缺失/遮挡帧手臂误差。另：长版手部提示词被误判为 video extension，报 `InvalidParameter.TaskTypeConstraint`，回到短版 reference 骨架后恢复。详见 `previz-mocap.md`。

## 深度参考（MoGe 源深度）→ Seedance 2.5 对照（2026-12-26 实测）

- 输入：旧 `anime_blue_dance/build/final_depth.mp4`（576×864、24fps、337 帧、14.04s，粉发 MMD 源），左右补 36px 黑边到 3:4（648×864）；参考图 2 张（蓝发目标全身 + 粉色舞台）；提示词 677 字符，声明深度只给动作/镜头/构图、角色体型按目标图、不复刻黑边/灰度。
- 参数：`seedance-2-5-260628`、14s、720p、`ratio=3:4`、静音、无水印；任务 `TASK_ID`，346s；成片 834×1112/24fps/337 帧/14.04s、无音轨。工程 `projects/depthref_seedance_01/`。
- 结果：相对旧 H3，目标外观、中近景、舞台、长裙保留更好，没有明显源体型牵引；0/6/7s 大动作大致跟上。但逐拍动作与手型仍不绑定：1.5s 源为单手张掌+单手单指 → 成片双手指数；4s 源双臂在体侧/胸前 → 成片单拳举起；9s/12s 源双手脸颊单指 → 成片拳头/单臂高举。
- 结论：Seedance 的深度/白模参考只提供粗轮廓/空间，不包含手指关节、左右手语义和遮挡；通用源深度不能解决精确动作绑定。对照图 `projects/depthref_seedance_01/compare_source_depth_h3_seedance.jpg`、四画面同步视频 `source_depth_seedance_side_by_side.mp4`。下一步用目标角色低模体积代理 + BVH/手指骨架 + 深度/灰模序列，而不是继续调通用深度提示词。

## 特定角色云视频前置与版权回退（2026-12-28 用户确认）

- **角色先用本地 Qwen 锁死**：每个角色 `fullbody → front/side/back → face`（本地 Qwen-Image-Edit 2509；三视图 4 步 Lightning + Multiple-angles；face 用本地 Qwen-Edit），验收后四张全部送 `reference_image`，再按顺序送无人场景图。Seedream/Cogview/文生图不用于角色补全。
- **场景在角色之后做**：场景图交给云端前核对无真实品牌/商标；角色没锁完不进入场景阶段。
- **云端提示词只写外形**：不写作品名、角色名、IP 名；用“蓝色格纹衬衫青年 / 粉色长发女子”等外形指代。参考图自带身份，不靠名字。
- **版权失败直接切本地**：一旦返回 `OutputVideoSensitiveContentDetected.PolicyViolation` / “copyright restrictions” / 同类版权或策略失败，停止云端重试（不删名重试、不换云模型试错），立即改用本地 MiniMax H3：单角色白模走 `pfw.py h3-ref2va`（`--front front --side side --back back --stage face`）；多角色/多镜走 `pfw.py` 本地 H3 分段/`run` 或本地 H3 分段拼接。
- **反面记录（不要复用）**：2026-12-28 跑酷替换项目跳过本地 Qwen，直接用 Seedream 补角色全身、原图脸部裁切送云并写角色专名；Seedance 2.5 运行 295s 后版权失败。当时改为删名 + Seedream 全身 + 去品牌场景，273s 得到 9.04s 成片，但角色漂移、上衣印花与原图不一致；该工程只作历史错误样本（`projects/parkour_zhangchulan_xiahe_01/`），不再作为流程示范。
- **Credential 坑**：本机 `~/.dsh/.credentials.yaml` 的 `SEED_API_KEY` 行尾带一个英文逗号，`seed_api.get_api_key()` 会把逗号读进 key 导致 401；调用前 `.rstrip(",")`，不要改用户凭证文件。
- 素材公网化仍走 `ComfyUI-Shared/output` + `dsh.example.com/comfyui/media`；每次失败保留独立 attempt 目录，避免 `task_id.txt` 续查到旧任务。
