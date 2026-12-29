# 图像生成分册

## 模型定位（本机已装）

| 模型 | 架构/大小 | 强项 | 弱项 |
|---|---|---|---|
| `sd3.5_large_fp8_scaled` | MMDiT，约 13.9 GB | 构图、光影、文字渲染、长句遵循 | 二次元弱；显存吃紧要 offload |
| `Illustrious-XL-v1.1` | SDXL，6.46 GB | 干净平涂、线条利落；按 Danbooru tag 训练 | 512 下崩；全身/脸弱 |
| `NoobAI-XL-v1.1` | SDXL，6.62 GB | 人体结构稳、笔触柔和；可直接上 SDXL 角色 LoRA | 靠 tag 推不到真平涂 |
| `krea2_turbo_nvfp4` | Qwen-Image 架构 | CG 质感、自然语言、长提示词 | 不认识具体角色；cfg=1.0 负向无效 |
| `sd_xl_turbo_1.0_fp16` | SDXL turbo | 快速草图 | 非动漫用途 |

Krea2 的配套：CLIP `qwen3vl_4b_int8_convrot`（type krea2）、VAE `qwen_image_vae`、LoRA `masterpieces 0.77 / auroraNostalgia 0.65 / BArtstyle 0.33 / linanime 0.37`（合计约 2.12，会互相拉扯；要腾强度就把后两条降到 0.2 以下）。

## 文生图参数

| 模型 | 步数 | cfg | sampler | 分辨率 | 备注 |
|---|---|---|---|---|---|
| Krea2 turbo | 8 | 1.0 | euler / simple | 832×1216、1024×1280 | denoise 1.0；`prompt_2` 无效 |
| NoobAI-XL | 30 | 5 | dpmpp_2m_sde + karras | 896×1184 | 角色 LoRA 0.85 |
| Illustrious v1.1 | 28–30 | 5.5–6 | euler_ancestral / dpmpp_2m | 832×1216 起步 | 角色 LoRA 0.85 |
| SD3.5-large | 28 | 4.5 | euler | 1024×1024 | 512 试错用；正式 832–1024 |

实测耗时：SD3.5 1024² 28 步 50 s；512² 两张 21 s；Illustrious 512² 13 s、832×1216 26 s；Krea2 832×1216 28 步 25–29 s，1024×1024 34.7 s。

## 提示词

- 质量标签（Illustrious 系）：`masterpiece, best quality, very aesthetic, intricate details`。
- 不要"乱线"：把 `very aesthetic` 换成 `clean lineart, flat color`，线条更干净；代价是上色会偏半写实（NoobAI 底色如此）。
- 负向基线：`bad hands, extra fingers, fused fingers, missing fingers, bad feet, deformed feet, poor drawn hands, poor drawn face, messy background`；正向配 `perfect hands, five fingers, detailed hands, simple background`。
- Krea2 的 CG 质感：`game CG key visual, cinematic rim lighting, volumetric light rays, subsurface scattering, unreal engine 5 render quality`。
- 风格词越抽象（"复古可爱侦探风"）越容易被模型带回自己的偏好；写能枚举的物理属性：颜色、款式、位置、长度、单品。
- **角色名不是通用提示词**：底模见过的角色（初音未来、可莉、2B）两个词就够；没见过的（守岸人、今汐、琉璃川椿、永雏塔菲）写多细都只是"像那个类型"。判断依据是训练语料密度，不是角色年代。
- 模型记得的版本可能已经偏（2B 常被画成短裙/内衣感），需要额外用词压回来。

## 分辨率与构图

- SDXL 原生训练在 1024² 附近。低于 512 会崩；SDXL 低于 **0.25 MP** 会出彩虹噪点（修手裁切块必须放大到 ~1 MP）。
- 全身图里脸只占约 90 px → 脸一定软。要脸清就 `upper body, from waist up` 或 `close-up, portrait`。
- 已验证可用的半身参数：NoobAI-XL + 角色 LoRA 0.85 + 896×1184 + `upper body, from waist up` + seed 777777；换姿势/场景只改词，seed 与构图不动。
- 本机 12 GB 上，SDXL 全身立绘（手脚、脸）达不到可用线。半身是上限。

## 图生图 / 重绘

| 目标 | denoise | 说明 |
|---|---|---|
| 保留构图，只换细节 | 0.35–0.5 | 原图信息占上风 |
| 大幅换场景/服装 | 0.72–0.8 | 姿势会松 |
| 局部蒙版重绘 | 0.3–0.5 | 位置稳；太低换不动 |

实测：用 0.55 想把床上场景换成海边，模型被拉回床上；0.62 换衣服失败，0.78 + 权重 1.4 + cfg 7.5 成功。

### 整图编辑 / 去物（Qwen-Image-Edit 2509，2026-12-25 实测）

- 去物、替换、局部改优先用 `pfw.py edit`（20 步 / cfg 4.0 / euler-simple，无 LoRA，约 4–5 分钟/张）；内置 `edit_image` 的 zhipu 通道 404，当前不可用。
- 提示词四段式：改动目标 → 被遮挡区域补全 → 保留清单 → 禁止项；多图用 `Picture 1..N`，第一张定画布。
- 整图重绘非无损：出图后做前后对比，检查被牵连的小物件（实测去垂带时工装口袋一起消失）。完整流程见 `motion.md` 的「图像编辑（去物/替换/局部改）」。

### 遮罩要准

- **不要用"接近白 = 背景"猜**：白裙子会被一起挖掉重画。
- 用带 alpha 的 PNG：不透明=人物、透明=背景，边缘准确。
- **别用 `VAEEncodeForInpaint`**：SD1.5 时代逻辑，会重写整张图（实测人物区 77% 像素被改）。
- 正确做法：alpha 做遮罩 → `SetLatentNoiseMask` 只往背景加噪声 → 生成后把原 PNG 原样叠回去。验证指标：不透明像素与原图差异 0（0.0000%）。

## ControlNet

- 本机：`controlnet-openpose-sdxl-xinsir`（2.33 GB）。
- 骨架：黑底、COCO-18 关键点、OpenPose 标准配色，`pose-skeleton.png` 放 ComfyUI input。
- 流程：`ControlNetLoader → ControlNetApplyAdvanced → KSampler`；strength 0.95、起止 0–85%；32 步、cfg 6、euler_ancestral。
- 姿势由骨架决定，提示词只管外观。

## 放大 / 脸部 / 手部

**两步 hires**：896×1184 denoise 1.0 30 步 → latent 放大到 1216×1608 → denoise 0.5、20 步。衣服和背景细节回来，脸只到"偏柔和"。

**脸部重绘**：裁顶部头部区 1216×448 → 放大 1.5× 到 1824×672 → denoise 0.45 → 缩回贴回。

**视频中的脸部漂移**：不要逐帧生成式重绘（会闪、会二次漂）；出片后用逐帧 inswapper 固定身份向量，参考照片选法、YuNet 跟踪、ONNX 环境与验收见 `face-lock.md`。本机实测 480×832、328 帧约 27 秒。

**手部修复（单帧）**：
1. 裁手部 220×280 → 放大到 832×1056（约 1 MP）
2. NoobAI 图生图 denoise 0.42
3. 缩回原尺寸，用羽化蒙版贴回
- 单帧约 20 s；124 帧全修 40 min。
- 控制网版：openpose 控制强度 0.55 + 原帧手部区域做底图 denoise 0.7 → 五指分开、走向正常、保持皮肤/袖口。纯控制网 0.9 会画成扁平鸭蹼。
- 视频整帧重绘：768×1280、24 步、denoise 0.38 → 手悬空时变好，手压身上时变灰块，且有帧间闪烁。**不划算，别用。**

## 踩过的坑

- `value_not_in_list`：模型文件在盘上但 ComfyUI 没扫到 → curl `/object_info/LoraLoader` 触发重扫，别重下。
- 本机请求走了代理导致连不上 127.0.0.1:8188 → 本地地址要走 no_proxy。
- SDXL 的 LoRA 与 Krea2 不兼容（不同架构）。
- Krea2 的 nvfp4 权重需要 Blackwell。
- 视觉复核 gemma4 有时会拒答，需要换成中性提问（只问构图、发色、背景）。
- 贴回坐标别用参考视频的位置推算；生成片的构图和机位不同，手的位置会差一百多像素。
