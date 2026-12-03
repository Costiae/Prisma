# Prisma 本地立绘工作流：ComfyUI

Prisma 的本地角色立绘预设已迁移出一个可由 ComfyUI 执行的 API 工作流。模型和权重复制到 ComfyUI 的共享模型目录；原始副本仍保留在 `E:\LLM\image-generation`。本机 ComfyUI MCP 已识别 Anything V3 checkpoint 和 40 个 LoRA。

## 资源与工作流

- 底模：`Prisma/Anything-V3.0-pruned-fp16.safetensors`，SD 1.x。
- ComfyUI 中保留并改名的 LoRA：`Prisma/trained/22b27633395b4c4d/Prisma_VN_Portrait_Style_R5_144.safetensors`。它对应 Prisma 记录中的 R5 第 144 步；ComfyUI 共享副本的 SHA-256 未变，Prisma 内部资产未改名。
- ComfyUI 画布工作流：[portrait-r5-144-ui.json](../examples/comfyui/portrait-r5-144-ui.json)。
- ComfyUI MCP 执行图：[portrait-r5-144-api.json](../examples/comfyui/portrait-r5-144-api.json)。
- 预设来源：R5 第 144 步的本地记录 `R5-144 VN sprite baseline`，是目前有明确历史基准记录的权重。保留 0.35 LoRA 强度、512 × 896、20 步、Euler a、CFG 6.5 和原有正负提示词。其他实验 LoRA 暂不改名或删除。

ComfyUI 共享权重位置为 `E:\Comfy-Desktop\ComfyUI-Shared\models\checkpoints\Prisma` 和 `E:\Comfy-Desktop\ComfyUI-Shared\models\loras\Prisma`。工作流只引用相对模型名，不依赖机器绝对路径。

## 通过 ComfyUI MCP 操作

MCP 可见本机 ComfyUI 时，先用 `server_info` 确认连接，再用 `search_models` 检查 `checkpoints` 和 `loras`。画布工作流把提示词分成四个多行输入：`9` 正面模型调优、`10` 正面图片要求、`12` 负面模型调优、`13` 图片专属负面约束；`11` 和 `14` 分别合成完整正面和负面文本，再交给 `3`、`4` 编码。角色描述只写在正面图片要求中；额外角色限制写在图片专属负面约束中。示例中的测试角色描述可以直接替换。需要复现时设置 `6.inputs.seed`；多个角色分别生成时使用对应计划记录中的 Seed。

将工作流文件路径传给 ComfyUI MCP 的 `validate_workflow`，确认有效后用 `run_workflow(wait=false)` 提交，随后用 `job(action="wait")` 查询并用 `fetch_outputs` 取回结果。Prisma 节点的审核记录不会因 ComfyUI 任务结束而自动通过；选出的图片仍应回到 Prisma 立绘节点登记和审核。

为避免手改 API JSON，可将四部分提示词分别保存为 UTF-8 文本文件，再生成一份运行图：

```powershell
python examples/comfyui/build_portrait_workflow.py `
  --positive-style-file build/portrait-positive-style.txt `
  --positive-image-file build/portrait-image-requirements.txt `
  --negative-style-file build/portrait-negative-style.txt `
  --negative-image-file build/portrait-image-constraints.txt `
  --seed 314202 --count 1 `
  --output build/comfyui/portrait-plan.json
```

将输出路径传给 ComfyUI MCP 的 `validate_workflow` 和 `run_workflow`。Seed 与候选数量来自调用方计划；不需要固定 Seed 时，先指定本次要记录的 Seed。四个提示词文件和每次输出图放在 `build/`，属于本机工作数据，不提交到版本库。

ComfyUI API JSON 是给 API 提交的图结构，MCP `run_workflow` 会直接执行它，但不会装进桌面画布。要查看或编辑 Graph，请在 ComfyUI 选择 **Menu → File → Open**，打开 UI 文件，然后点 **Fit View**。Prisma 自身 WebUI/MCP 目前仍通过 stable-diffusion.cpp 执行原节点；ComfyUI MCP 是独立的工作流提交入口，不会被 Prisma 服务内部调用。该迁移先让同一模型和 R5 预设可在 ComfyUI 上独立运行。

2026-11-27 已在这台 RTX 2060 6 GB 设备上成功运行一张 512 × 896 测试立绘：R5-144 LoRA、0.35 强度、20 步、Euler a、CFG 6.5、Seed 314202。该次输出位于本机 `build/comfyui-r5-test-output/`，只作为 ComfyUI 冒烟产物，没有登记进 Prisma 的素材数据库或审核节点。ComfyUI MCP 负责独立执行工作流；Prisma 自身的 WebUI/MCP 仍记录 Prisma 项目节点、输入版本、任务及审核结果。
