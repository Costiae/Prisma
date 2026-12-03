# 本地图像与 LoRA

在左侧「插件管理」启用「本地图像与 LoRA」。项目路线图随即显示「本地模型与工具」「训练数据集」「LoRA 训练」，并在「图像生成」「背景生成」提供本地图像模型来源。插件按当前工作目录启停。WebUI 和 MCP 操作同一套资源、任务和节点结果。

其他项目直接复用本机底模与 LoRA 的方法见 [Windows 独立生图调用手册](standalone-image-generation.md)。

## 已有权重，直接生图

1. 打开项目的「本地模型与工具」，查看「安装与权重」。Windows x64 首次使用可点「拉取推理工具与底模」，安装 Vulkan 版 stable-diffusion.cpp 和 Anything V3。Apple Silicon 使用「拉取所选 LoRA 工具链」准备 MPS 或 MLX 环境及对应底模。
2. 在该节点点「通过」。已有 LoRA 可以从「使用已有 LoRA」选择，或先选底模系列并点「导入权重文件」。浏览器单文件上限为 45 MiB。更大的文件放到工作目录的 `loras/`（SD 1.x）、`loras/sdxl/` 或 `loras/anima/`，然后点「刷新权重列表」。
3. 打开「图像生成」，在「图像模型」选已通过的「本地模型与工具」。输入提示词、选择「底模」或兼容的 LoRA，再设置尺寸、Seed 和采样参数。也可点「用于本地生成」带入选中的 LoRA。需要比较时可用相同 Seed 对照底模和 LoRA，或比较两个兼容权重。
4. 在「任务与候选」查看进度、日志和候选图。选定图片后可下载或点「加入素材」。提交生成前可随时修改参数，也可从已有任务复跑，复跑会核对原任务记录中的本地输入。

## 训练与迁移

1. 在「本地模型与工具」选训练底模并点「拉取所选 LoRA 工具链」。安装任务会登记工具和底模版本。完成后通过该节点。
2. 到「训练数据集」，选择参考目录、上传图片与同名标注，或「恢复数据集 ZIP」。核对选图、标注和触发词，保存并通过节点。
3. 在「LoRA 训练」选数据集和底模，填写输出名称、步数、保存间隔、Rank、学习率及 Seed，点「开始训练」。SD 1.x 和 SDXL 可选一个已有兼容 LoRA 作为续训起点。完成后检查 checkpoint 并通过训练节点。
4. 在图像工作台选中 LoRA 后可「导出所选 LoRA 与训练资料」。导出包包含权重及可用的训练记录和数据集，底模单独准备。MCP 也可批量导出。详见 [LoRA 迁移](lora-transfer.md)。

Windows 支持 SD 1.x 本地出图，SD 1.x 与 SDXL 训练需要 NVIDIA CUDA。Apple Silicon 支持 SD 1.x、SDXL 的 MPS 训练与本地预览，以及 Anima 的 MLX 训练和出图。Iris-3B 目前是 MCP 可安装、可训练的 MLX 底模。Anima 底模及衍生权重仅限非商业用途。

## 本地角色立绘

先通过「角色概览」中的角色设计和「本地模型与工具」，再打开「本地角色立绘」。该节点把三个步骤放在同一个工作台，由底部的「通过」一次审核。

1. **合成提示词**。从上游选择一个已通过的角色。模型预设保存底模、LoRA、强度、尺寸、步数、采样器、CFG 和风格正负提示词。可以从已有预设开始，调整后保存为新版本。合成时先放风格提示词再接角色提示词，正面和负面分别合成。角色外貌、服装和身份由角色设计提供。
2. **生成候选**。生成前核对完整正负提示词和参数。任务使用已保存的合成结果，不重新读取被编辑的预设。上游角色或模型节点更新后，需要重新合成。每次可生成 1–4 张，Seed 可固定或留空。
3. **选用并通过**。优先在候选里为每个角色选一张图。选用的图片登记为持久素材，保留角色、来源任务、合成记录和预设版本。底部「通过」发布这批已选立绘，可直接作为「立绘表情差分」的基准立绘来源。

本机起始预设取自 R5 第 144 步的单角色立绘评审。保留了当时的 SD 1.x、0.35 强度、20 步、512×896、Euler a、CFG 6.5，以及通用画风、站姿和构图限制。实验中针对单个角色的性别、发色和制服词留给角色输入。这是可调整的起点，具体角色仍需看候选图审核。

MCP 可用 `image_preset_save` 保存预设，`image_portrait_options` 列出当前可选输入，依次调用 `image_portrait_prepare`、`image_portrait_generate`、`image_portrait_select`，最后用 `pipeline_action` 通过 `local-portrait`。三个步骤和选图共用同一份节点版本记录。

## 安装位置

全新检出的仓库可以直接运行 `python webui.py`，启用插件再按需安装。默认工作目录是 `build/prisma-images/`。可用 `--image-workspace` 选择已有工作目录。`jobs/`、`datasets/`、`loras/` 和资源目录数据库保存在工作目录，切换工具安装位置时可沿用同一份工作目录和历史。

如要复用已有安装或单独管理大文件，在当前工作目录中创建 `local-image.json`，然后重启 WebUI。配置接受绝对路径，也接受相对该工作目录的路径。以下示例假定工作目录和 `models`、`tools`、`installers` 在同一父目录下。

```json
{
  "models_dir": "../models",
  "tools_dir": "../tools",
  "downloads_dir": "../installers"
}
```

| 配置项 | 用途及默认值 |
| --- | --- |
| `models_dir` | 底模目录，默认为工作目录下的 `models/`。 |
| `tools_dir` | 推理和训练工具、虚拟环境与运行时缓存，默认为 `tools/`。Windows 识别其中的 `sd-cpp/sd-cli.exe` 或 `stable-diffusion.cpp/sd-cli.exe`。 |
| `downloads_dir` | 校验并复用提前准备的安装包，默认为 `downloads/`。未放入缓存的文件由安装任务按需下载。 |
| `pilot_dir` | 可选。登记已有 R1/R2/R3 的旧实验目录，读取其权重、数据集和可用训练环境。 |
| `legacy_media_dir` | 可选。兼容旧版平铺媒体目录及其中的语音工具登记，也可用环境变量 `PRISMA_MEDIA_HOME` 指定。 |

在「本地模型与工具」可以查看识别出的模型、引擎及训练环境。MCP 的 `image_catalog` 同时返回实际使用的模型、工具和安装包目录。`lora_export.py --image-workspace` 会读取相同配置。

MCP 常用入口为 `plugin_list`、`plugin_set_enabled`（ID 为 `local-image`）、`image_install`、`dataset_save`、`dataset_restore`、`lora_import`、`lora_train`、`image_generate`（`mode: "local"`）、`image_job`、`image_artifact`、`image_replay` 和 `lora_export`。项目流程使用 `pipeline_action` 通过节点，参数示例见 [可复跑流程](reproducible-workflow.md)。
