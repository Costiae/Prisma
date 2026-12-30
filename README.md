# Prisma · 视觉小说制作管线

**简体中文** · [English](README.en.md)

Prisma 为不同作品复用同一套剧本、演出、审阅和导出工具。创作从独立作品目录开始，Agent 能直接处理文件。需要图形化制作和素材管理时可接入 Studio。

## 从作品目录继续

已有作品在 `direction/edition.json` 指向正式 Scenario，可选演出、角色差分、媒体和交接说明。使用 Python 3.11+ 即可生成离线 HTML 与 Ren’Py 工程，再按需打包到其他设备。作品文件留在各自目录。[从零试做、跨设备接手与校验](docs/portable-edition.md)

```sh
python -B -m prisma_toolkit --project works/my-novel edition both
python -B -m prisma_toolkit --project works/my-novel edition pack
```

跨设备继续制作时，用 `python -B -m prisma_toolkit --project works/my-novel edition portable --next "审阅第二场"` 生成带工具的 v2 工程。完整包可按 ZIP 解压，打开 START.html 试读。交接包会收录候选素材、批注和决策，转发前请核对清单。[增量传输和分叉检查](prisma_toolkit/bundle/README.md)

用 `edition assets` 生成离线图像检查页，对照同一角色的差分、核对图层、跳转出场位置并导出批注。制作版含未出场的登记图片，普通试读版按 I 可检查已出场图片。

用 [配音盲听与语料准备](docs/voice-lab.md) 比较同一台词的多份录音，试听配乐并导出评审。也可以在独立环境中本地生成日语候选。

## Agent 制作目录

正式制作前运行 `python -B -m prisma_toolkit init works/my-novel`。后续在子命令前加 `--project works/my-novel`，草稿、审阅和试构建自动进入独立运行目录。用 `status`、`runs`、`inspect --untracked` 检查，`clean --dry-run` 只预览。作品目录不随工具仓库提交，请独立备份。[多步制作与清理](docs/storage-standard.md#agent-作品目录与清理)

## 直接用文件试做一段

Python 3.11+ 即可。独立工具包只用标准库，无需启动 Studio、建项目或安装模型。下面的短篇包含两场戏，可在没有历史素材的克隆里试跑。

```sh
python -m prisma_toolkit draft examples/crossing/raw.md build/v1.json --speakers examples/crossing/speakers.json
python -m prisma_toolkit review build/v1.json > build/review.json
python -m prisma_toolkit build build/v1.json build/crossing
```

编辑 Scenario 时保留台词 ID。运行 `python -m prisma_toolkit review build/v1.json --before build/review.json --changes-only` 查看受影响的台词。MCP 可用 `script_review`。需要追踪项目历史时，继续使用下方的工作区 CLI 或 Studio。[返工与演出对照](docs/scenario-and-cli.md#返工与演出对照)

## 快速开始

在仓库根目录运行。WebUI、CLI 和 MCP 服务需要 Python 3.11 或更高版本，基础流程仅使用标准库。

```sh
python webui.py
```

1. 打开 [项目库](http://127.0.0.1:8765/#project-manager)，新建项目，在「原文」节点导入 UTF-8 的 TXT 或 Markdown 并通过。
2. 从路线图打开 Scenario 节点，生成或导入稿件并校对说话人。台词有稳定 ID，重排时演出绑定随台词保留。
3. 在各节点生成或导入素材。在脚本 IDE 编辑演出、剧情选项和跳转，通过脚本版本后导出 Ren’Py ZIP。用单独安装的 Ren’Py SDK 打开解压后的工程。

右上角打开「外观设置」，可选择跟随浏览器、简体中文或 English。浏览器会记住选择。端口冲突时可用 `python webui.py --port 8766`。

## 制作工具

- **工作流**　从「项目工作流」打开 Workshop，编辑节点、连接具名端口、封装 Group、交换模板并查看运行用量。
- **文本与图像**　在「模型服务商」配置在线模型，在「项目设置」分别选用文本模型、图像默认值和训练底模。Scenario 可以使用本地规则解析，也可以使用项目 LLM 或任务 Override。
- **本地生成与训练**　在「插件管理」启用所需插件，连接已有的 ComfyUI 服务，或用本地图像工具箱安装底模和工具、保存数据集、训练或导入 LoRA。在线 API 可以独立使用。
- **版本与复跑**　项目历史可恢复。任务记录保存输入版本、参数和产物。WebUI 与 MCP 共用工作区和后端。

## CLI 与 MCP

```sh
python prisma.py draft path/to/novel.txt build/scenario.json
# 在 WebUI 校对 Scenario，再构建
python prisma.py build build/scenario.json build/novel
```

用 `--cues cues.json` 加入演出和素材，用 `--font path/to/font.ttf` 指定覆盖稿件文字的字体。首次构建使用新的输出目录。纯文字版可直接构建。

启动 WebUI 后，MCP 客户端可直接连接 `http://127.0.0.1:8765/mcp`，也可把 `python mcp_stdio.py` 配置为 stdio 入口。两种入口都支持项目、Scenario、提示词、模型安装、数据集、训练、生成、审核和导出。详见[从零开始与 MCP 配置](docs/reproducible-workflow.md)。

## 文档

- [Scenario、演出 JSON 与 CLI 参考](docs/scenario-and-cli.md)
- [工作流、资源库与项目交付](docs/resource-library.md)
- [本地图像与 LoRA](docs/local-image-plugin.md) · [ComfyUI](docs/comfyui-local-image.md) · [LoRA 迁移](docs/lora-transfer.md)
- [数据存储规范](docs/storage-standard.md) · [开发路线图](docs/development-roadmap.md)

`Reference/` 和 `build/` 用于本机参考和工作数据。从干净克隆即可启动，无需预装模型或历史产物。
