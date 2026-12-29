# 耗时、显存、下载与成本

## 实测耗时表

| 任务 | 分辨率 / 规模 | 时间 | 备注 |
|---|---|---|---|
| SD3.5 文生图 | 1024²，28 步 | 50 s | |
| SD3.5 文生图 | 512²，2 张 | 21 s | 试错档 |
| SD3.5 + 二阶段精修 | 512²，45 步 + 22 步 | 51 s | |
| Illustrious | 512×1216 | 13 s | 会崩 |
| Illustrious | 832×1216 | 26 s | 下限可用 |
| Krea2 | 832×1216，8 步 | 25–29 s | |
| Krea2 | 1024×1024，8 步 | 34.7 s | |
| NoobAI + LoRA | 896×1184，30 步 | ~30 s | |
| H3 视频 | 5 s 480p 4 步 | ~1 min | 124 帧 |
| H3 Ref2VA 单角色白模 | 736×1312/141 帧测试，C 版 **6 步无 Turbo** | **624.08 / 665.31 s**（旧生产同段 791.72 s；C+D 无稳定收益） | 参考先缩到 288×512；`--steps 8` 回退 E；4 步脸部异常；旧 N6 768×1024/124 帧 408 s、8 步 548 s 保留；见 `video.md` |
| H3 视频 | 30 s 480p 4 步 | 7–9 min | 719 帧，训练范围外 |
| H3 视频 | 30 s 480p 8 步（6 段） | 11 分 58 秒 | 文件 5.39 MB |
| H3 视频 | 30 s 720p 8 步（6 段） | 42 分 41 秒 | 文件 11.5 MB |
| H3 视频 | 328 帧 480×832，8 步，单段 depth 控制 | 18 分 44 秒 | 文件 4.78 MB |
| 云端 Seedance 2.0 Mini | 4 s 480p 9:16，静音 | 108–125 秒 | 496×864、24 fps、97 帧 |
| inswapper 面部锁定 | 328 帧 480×832 | ~27 秒 | ONNX Runtime CUDA；CPU 约 3.8 秒/帧 |
| H3 视频 | 5 s 720p 12 步 | ~20 min | 不推荐 |
| Wan Animate | 5 s，8 步 | 9 min | 480×832、81 帧、16 fps |
| Wan Animate | 5 s，20 步 | 22 min | |
| Qwen-Image-Edit Q4_K_M | 单张 | 18 分 34 秒 | 11.96 GB 溢到内存 |
| Qwen-Image-Edit Q3_K_M | 单张 | 4 分 41 秒 | 9.0 GB 全进显存 |
| Qwen-Image-Edit Q3_K_M + Lightning 4 步 | 832×1248，4 步，cfg 1.0 | 45–50 秒/张 | 同参考三张合计 2 分 24 秒；20 步同图合计 16 分 10 秒，约 6.7×；配 Multiple-angles 0.8 + Lightning 1.0；`character` 默认档 |
| MoGe 深度 | 328 帧 | ~7 min | |
| 3D 深度控制全流程 | 124 帧 | ~13 min | 重建到出片 |
| 视觉模型 gemma4:latest | 冷 / 热 | 9.3 s / 0.3 s | |
| 视觉模型 26B | 冷 / 热 | 30–96 s / 2–3 s | 和 ComfyUI 抢显存 |
| 视觉模型 glm-ocr | 冷 / 热 | 30.8 s / 16–21 s | 只认字，不能判断内容 |

## 显存（12 GB，Blackwell）

- H3 33B 剪枝量化 + 4 步 LoRA 靠 DynamicVRAM / block swap 运行，显存几乎顶满（11.4–11.9 GB）。
- 同时开 Ollama 26B 视觉会和 ComfyUI 抢显存 → 实测 26B 栈溢出 (0xc0000409)。**先调 ComfyUI `/free`**（`{"unload_models":true,"free_memory":true}`），或设 `OLLAMA_KEEP_ALIVE=-1` 只付一次冷启动，或改用 gemma4:latest（6.5 GB）。
- Wan Animate 14B int8 17.15 GB 在 12 GB 上靠内存往返；显存闲 6.5–7.8 GB，内存吃掉 ~20 GB。
- Qwen-Image-Edit Q4_K_M 12 GB 权重在 11.9 GB 显存上溢出到内存 → 慢 4 倍；换 Q3 才全进显存。
- SDXL 跑完不会马上释放，Illustrious+ControlNet 占 8–10 GB。

## 下载与代理

- 代理：Clash Verge（`C:\software\Clash Verge\clash-verge.exe`），端口 7897。直连慢/断时先启代理。
- 通道实测：ModelScope 9–25 MB/s（推荐）；HuggingFace 6.9–21.6 MB/s；hf-mirror 之前只有 168 KB/s。2026-12-20 复查：HuggingFace/GitHub 直连超时，hf-mirror 反而可用（inswapper_128 555 MB、ArcFace 174 MB、YuNet 232 KB 均完整下载），通道状态随日期变，先测再选。
- 断点续传 `curl -C -`；**下载完必须校验字节数**（curl 报 200 但实际可能只下载了一部分；HuggingFace 有精确 size 可比对）。
- pip 默认源有时卡在 0 字节/编译；`onnxruntime-gpu` 157.8 MB 改用清华源后约 19 MB/s。Python 3.13 上 `pip install insightface` 会卡十几分钟，面锁只需要 `onnx` + `onnxruntime-gpu`，不需要完整 insightface。
- Civitai 需要登录（401），找 HuggingFace 镜像。
- 本机请求注意 no_proxy，否则 127.0.0.1:8188 会被代理吞掉。

## 软件优化

- 步数蒸馏 LoRA（4–8 步）是最大一笔（提速 4–8 倍）——但必须配套换对应步数的 LoRA。
- 量化：fp8 / nvfp4（Blackwell 原生）比 bf16 稳；GGUF Q4/Q5 能把 14B 塞进 12 GB，但速度砍半。
- 分辨率：480p 生成再放大到 1080p，比直接 720p 生成快得多。
- TeaCache 再省 1.5–2 倍。
- block swap 是 12 GB 跑 14B 的唯一办法。
- 先用便宜的档位验证动作/参数，再上高分辨率出片；动作对不对在 480p 看得清。
- H3 Ref2VA 单角色白模默认走 C（E 接线）：白模参考帧先 `ImageScale area` 降到 **288×512**（输出 736×1312、32 像素对齐、无裁切），特定角色按 §0 四件套正面/侧面/背面/脸部（front→side→back→face）接入；**原生 6 步无 Turbo**、cfg1、`res_multistep/simple`。141 帧历史基准同种子同三图：旧生产 791.72s，C 624.08/665.31s，用户肉眼未见明显差异；C+D（加显存预留）653.17/641.42s 无稳定收益，不改显存预留。`--steps 8` 回退 E，15/25 步仅在质量需要时显式加；4 步（原生/LoRA）均出现脸部异常，不设默认。141 帧只是测试长度，默认 124 帧可覆盖。

## 成本（token）

- 最大的开销是上下文长度：每一轮都要把整段历史重读一遍。长会话里聊天成本≈技术问题成本。
- 省成本：开新会话，带关键参数（模型名、工作流、定稿参数、结论），别带过程。
- 定时主动消息每次要搜索+长回复，是另一个开销点。
- 能一句说清的不写三段；拿不准先验证再开口。

## 可靠性做法

- 所有产物写进 `workspace\...`，参数写进记忆文件，不指望上下文。
- 同一个提示词/seed，只改一个变量再对比（分辨率、步数、LoRA 强度三者分开测）。
- 视觉核验：gemma4:latest 做粗筛，细节判断用 26B；问法要中性，否则模型会拒答。
- 生成前确认输入：原图能看到多少身体（半身图的下半身是模型编的）、参考视频是不是全身、参考里有没有文字/水印。
- 失败时先查：模型是否在盘上、VAE 版本对不对（Wan Animate 必须用 Wan 2.1 VAE）、尺寸是否 32 的倍数、节点参数枚举值是否正确。
