# AIGC

本地 ComfyUI 生产脚本、可视化工作流和 DeepSeek Harness 技能。按制作阶段查找入口。可复用代码保留在 production_workflow，独立示例按类型放在 workflows。

## 工作流目录

| 制作阶段 | 运行入口或示例 | 使用说明 |
| --- | --- | --- |
| 角色全身、三视图、特写 | [Qwen Image Edit 2509](production_workflow/pwlib/edit.py) | [角色锁定与 Lightning 4 步](skills/aigc-workflow/SKILL.md) |
| 场景与图像 | [Krea 2 · 5 LoRA 可视化图](workflows/image/krea/krea2-5lora.json) | [图像工作流](skills/aigc-workflow/references/image.md) |
| 全景与运镜 | [全景](production_workflow/pwlib/pano.py) · [2.5D 环绕](workflows/scene/orbit) | [环绕镜头](skills/aigc-workflow/references/25d-orbit.md) |
| 深度与动作预演 | [MoGe](production_workflow/pwlib/moge.py) · [动作提取、Blender 渲染和镜头配置](production_workflow/previz) | [动捕与预演](skills/aigc-workflow/references/previz-mocap.md) |
| MiniMax H3 单镜头 | [Ref2VA 可视化图](production_workflow/visual_workflows/h3_ref2va_whitebox_c_736x1312.json) · [生产脚本](production_workflow/pwlib/h3_ref2va.py) | [H3 提示词技能](skills/h3-prompt-writing/SKILL.md) |
| H3 参考与长视频 | [示例](workflows/video/h3) · [分段与拼接](workflows/video/h3/long-video) · [6／8 步对照](workflows/video/h3/benchmarks) | [动作控制](skills/aigc-workflow/references/motion.md) |
| 云端 Seedance | [参考视频](workflows/video/seedance) · [深度参考](workflows/video/seedance-depth) · [SeedAPI 节点](ComfyUI-SeedAPI) | [云端配置](skills/aigc-workflow/references/seedance.md) |
| 人脸、配音与交付 | [人脸处理](_facefix) · [VoiceStudio](production_workflow/pwlib/voice.py) · [合成](production_workflow/pwlib/assemble.py) · [质检](production_workflow/pwlib/qc.py) | [生产流程](skills/aigc-workflow/references/production-pipeline.md) |

## 使用

1. 阅读 [生产脚本说明](production_workflow/README.md)。在已有 ComfyUI 环境中使用对应的 Python。按机器设置 PFW_COMFY_URL、PFW_COMFY_SHARED、PFW_COMFY_PYTHON 等变量，详见 [路径配置](production_workflow/pwlib/common.py)。
2. 将上表的可视化图拖入 ComfyUI。其余 API 格式 JSON 用于脚本调用和回归测试。加载后重新选择本机模型、图片及视频。H3 单角色白模默认使用原生 6 步，8 步可作对照。历史示例有独立参数。
3. DSH 可按需将 [skills](skills) 下的完整子目录复制到 ~/.dsh/skills/，保留 references 和 assets。另附 [Blender 角色建模](skills/blender-character-modeling/SKILL.md) 与 [Blender 界面操作](skills/blender-computer-use/SKILL.md)。
4. 示例中的 USERNAME、dsh.example.com、项目路径和素材名需按环境替换。云端任务需自行配置 SEED_API_BASE_URL 和 SEED_API_KEY，服务端型号不同可通过 SEED_API_MODEL_MAP 映射，提交会向服务方传输素材并可能计费。

在仓库根目录用已配置的环境检查入口与测试。

~~~powershell
python production_workflow/pfw.py --help
Set-Location production_workflow
python -m unittest discover -s tests
~~~

仓库不含模型、密钥、原始项目素材、生成结果、运行日志或完整 DSH 环境。Blender 技能自带的教学截图保留。部分历史笔记引用本机工程或预览图，需另行准备。
