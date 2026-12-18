# 从零开始使用 Prisma

克隆项目后，从仓库根目录启动。WebUI 和 MCP 服务都只需要 Python 3.11 或以上版本，使用同一个后台进程。单独用 MCP 时也运行这条命令，可以不打开浏览器。

```powershell
python webui.py
```

| 入口 | 地址或命令 |
| --- | --- |
| WebUI | `http://127.0.0.1:8765/#projects` |
| MCP Streamable HTTP | `http://127.0.0.1:8765/mcp` |
| MCP stdio | `python /absolute/path/to/Prisma/mcp_stdio.py` |

MCP 使用标准 JSON-RPC，支持 `2025-11-25`、`2025-06-18` 和 `2025-03-26` 初始化协议。配置支持 HTTP 的 MCP 客户端时填入 `/mcp` 地址。只支持 stdio 的客户端可以用下面的配置示例，将脚本改成实际的绝对路径。stdio 桥会从默认图像工作目录读取正在运行的服务地址，因此支持自定义端口；如服务使用其他工作目录，可传入 `--image-workspace`。重复启动 `webui.py` 时会显示已运行服务的 WebUI 和 MCP 地址并正常退出。

```json
{
  "mcpServers": {
    "prisma": {
      "command": "python",
      "args": ["C:/path/to/Prisma/mcp_stdio.py"]
    }
  }
}
```

## 路径一 · 调用在线图像 API

1. 在「API Provider」选择兼容格式，填写 API 地址和 Key。使用 Fetch Models 同步 metadata，目录不可用时手动填入模型 ID 并指定用途。连接测试读取 `/models`。在下方设置默认图像模型，或在图像生成节点指定 Provider 中的模型。
2. 在项目的「在线图像 API」节点通过当前模型，再进入「图像生成」。MCP 可用 `image_catalog` 查询 `online.ready`，用 `pipeline_inputs` 检查模型输入，随后调用 `image_generate`。在线模式会把提示词发送给选定的 Provider，并按账号计费。这条路线无需下载底模和本地工具。
3. 用 `image_job` 查询任务 ID，等 `state` 为 `done`。WebUI 可以直接预览，MCP 可以用 `image_artifact` 读取图片或获取下载地址。

下面的 `image_generate` 请求会生成一张横向背景图。

```json
{
  "mode": "online",
  "prompt": "A cozy library at dusk, bright flat cel colors, visual novel background",
  "size": "1536x1024",
  "quality": "medium",
  "count": 1
}
```

重提在线任务会创建新的 API 请求。在线结果受服务端模型版本和行为影响，记录可以还原请求参数，重提可能得到不同图片。

## 路径二 · 安装本地模型并训练 LoRA

先在「插件管理」启用「本地图像与 LoRA」，也可以调用 `plugin_set_enabled` 并传 `{"id":"local-image","enabled":true}`。在项目内运行时，先通过「本地模型与工具」和「训练数据集」，再运行 LoRA 训练。出图时可以在「图像模型」输入口选择已通过的本地来源。

本地推理支持 Windows x64 与 Vulkan；Apple Silicon 支持 MPS 与原生 MLX。本机动漫风格训练优先使用 **Anima Base + MFlux / Apple MLX**：Anima 是动漫与插画专用的 2B 模型，Base 变体适合 LoRA 训练；MFlux 训练全部 28 个 transformer block 的注意力、MLP 和 AdaLN 模块，训练 LoRA 输出 ComfyUI 兼容权重。该路径使用 512 分辨率、Rank 16、batch size 1、梯度检查点和 2 GB MLX 缓存。MFlux 固定为官方提交 `02b92461ec246ec44f5149b5dc3f69817a263a67`；Anima Base 固定为仓库提交 `457fbf842cb86e96af72c65bdd13e3f1c448de84`，模型/VAE/文字编码器约 5.7 GB。Qwen3 和 T5 tokenizer 在安装时解析并固定各自修订，所有文件哈希写入安装与训练任务记录。Anima 模型与其衍生权重仅限非商业用途；生成图片的使用权依模型卡条款处理。Iris-3B 也使用该 MLX 环境；其 Base 权重和 Qwen3-VL 文本编码器约 20 GB。SD 1.x 与 SDXL 训练仍支持 Windows x64/CUDA 12.4 和 Apple Silicon/MPS：SD 1.x 使用 512 分辨率，SDXL 使用 1024 分辨率并训练 U-Net LoRA。Animagine XL 4.0 Opt 固定到 `cagliostrolab/animagine-xl-4.0` revision `2b7c1b397761bf5bd3cc42e5b39ec99314a75a96`，SHA-256 为 `6327eca98bfb6538dd7a4edce22484a1bbc57a8cff6b11d075d40da1afb847ac`。SD 1.x/SDXL 使用隔离的 Python 3.10.20 和固定版 sd-scripts；MFlux 使用独立 Python 3.13。

1. **安装组件。** 在工具箱选择训练底模后点「拉取所选 LoRA 工具链」，或调用 `image_install` 并传 `{"target":"training","base_model":"anima"}`；`base_model` 可选 `sd1`、`sdxl`、`iris3b` 或 `anima`。Windows CUDA 上的 `anima` 使用 RTX 兼容 TrainFlow；Apple Silicon 上使用 MFlux / MLX。`anima` 安装 Anima Base、VAE、文字编码器和 tokenizer；模型权重约 5.7 GB。`iris3b` 复用 MFlux 环境并下载 Iris Base 与 Qwen3-VL 文本编码器。SDXL 使用 Animagine XL checkpoint 和分词文件；SD 1.x 使用 Anything V3。选择 `{"target":"inference"}`（Windows）安装 Vulkan 推理工具和 Anything V3。`image_job` 记录仓库、准确提交、文件哈希、依赖版本、下载阶段和日志。失败后可再次提交同一目标。
2. **准备自己的图。** 将 PNG、JPEG 或 WebP 和同名 UTF-8 `.txt` 标注放入 `Reference/Img`，或启动时传入 `--reference-dir "D:/my-art"`。WebUI 也支持同时上传图片和标注。图库为空时，可以先跑底模生成候选图并下载，编写好标注后，再作为自备训练数据导入。画风 LoRA 可设置一个共用触发词，在每张图的标注里分别记录发色、服装、构图等内容。
3. **保存快照。** 先调用 `dataset_source` 并传 `{"source":"reference"}`，用 `dataset_image` 看图，再用 `dataset_save` 传入选择的文件名和修改后的标注。若调用方手上只有文件内容，可以在各条目上加 `data`，传对应图片的 Base64。`dataset_export` 返回清单、下载地址和本地目录。WebUI 的「下载数据集 ZIP」也会导出图片、标注和校验值。
4. **训练。** 用返回的数据集 ID 调用 `lora_train`，并把 `base_model` 设为 `sd1`、`sdxl`、`iris3b` 或 `anima`。Anima 默认 Rank 16；Windows CUDA 路线默认学习率 2e-5、最大边长 320，可将 `resolution_max_side` 设为 512 或 768 以保留更多输入细节；高分辨率会增加内存用量和训练时间。Apple Silicon 路线使用 MFlux / MLX 和 1e-4 默认学习率；Anima 不支持从已有 LoRA 续训。Iris 同样默认 Rank 16。MLX 路线的 `steps` 表示期望更新步数，系统按数据集张数取整为完整轮次，并在 `options.epochs` 记录实际轮数。SD 1.x 默认 Rank 4；SDXL 默认 Rank 8，可用 `parent_lora` 从同系列权重继续训练。`image_job` 会保留有效参数、数据集与模型哈希、配置文件、工具版本、预览图和 checkpoint；用 `image_artifact` 下载预览或权重。
5. **出图和对照。** 调用 `image_generate`，设 `mode` 为 `local`。用 `base_model: "anima"` 选 Anima Base，`loras` 传 `[""]` 使用底模或传一个 LoRA ID。使用风格 LoRA 时在提示词中写入训练时的触发词。Apple Silicon 使用 MFlux / Apple MLX，可传两个兼容选项按相同种子对照。Windows CUDA 使用 TrainFlow，每次一个模型，每档一张，可传 `weights` 对照不同权重。任务完成后可用 `image_artifact` 预览或下载图片。WebUI 中点「加入素材」即可挂到当前工程。

   Windows TrainFlow 采样开始时检查系统可用提交额度。低于 9216 MiB 时交换 20 个 DiT 块，以较长采样时间换取较低的进程提交量。余量充足或读取失败时尝试让 DiT 全部驻留 GPU。该阈值来自本地 RTX 2060 的测试，不能保证在所有机器上都能出图。任务 `runtime` 记录 `host_commit_free_mib_at_start` 与 `blocks_to_swap`。复跑时优先沿用原任务记录的交换数量，并按原有规则核对文件和工具版本。采样进程从字节加载 safetensors 格式的 LoRA，避免 Windows 映射文件的读取故障。训练流程不变。

   Windows Anima 的 TrainFlow 采样器需要可用的训练模板。可在 ER-SDE 下勾选「1.5 倍细化」，或在同一生成请求中加 `"hires": true`。例如 `{"mode":"local","base_model":"anima","loras":[""],"prompt":"a blue cape on a white background","count":1,"width":640,"height":928,"sampler":"er_sde","steps":30,"cfg":4,"seed":124,"hires":true}`。首轮总像素上限为 640 × 960，细化时两边须为 32 的倍数。第二轮先解码首轮结果，将画面双三次插值至 1.5 倍，再用 VAE 编码，以首轮种子加 2 和 flow shift 1 再采样 8 步，示例输出为 960 × 1392。「二次采样起始噪声」对应 `hires_sigma`，取值 0.01 至 1，默认 0.4。对照时保持首轮参数不变，单独传入 `"hires_sigma": 0.16` 测试较弱的重绘。任务只保存最终图，去掉 `hires` 并固定其他参数即可另出底图。细化默认关闭，沿用原有任务存储和清理规则，参数见 `options.hires` 和 `inputs.generation.refinement`。

   **同画布参考（实验）。** 在 Windows Anima TrainFlow 环境用 ER-SDE 生成一张角色候选图。将这张图所属的单图任务 ID 填入「参考图任务 ID」并选择「同画布参考」，或在 `image_generate` 传 `reference_job`。仅支持同项目中已完成的单张 RGB PNG 生成任务。先试宽 448、高 640 的肖像，或宽 896、高 480 的横幅设定图。提示词应描述左边的参考图和右边的新视角。每个视角都引用原始候选图，避免把前一张推测出的特征逐次带到后面。

   **独立参考（实验）。** 同样先生成一张同项目的 RGB PNG。在 WebUI 填写「参考图任务 ID」，选择「独立参考（单图）」。MCP 的 `image_generate` 使用同一 `reference_job`，增加 `"reference_mode": "attention", "reference_start": 0.20`。提示词只描述目标图，支持 640×928 单人立绘。仅用于 Windows Anima ER-SDE 单图，与第二参考图、权重对比、固定顶部、局部细化和二次细化互斥。默认仍为同画布参考。

   参考图等比缩放至 384×560 并补白，单独编码。以 30 步为例，起点 0.20 表示前 6 步独立构图，第 7 至 27 步将参考图在模型第 3 至 22 层（从 0 起算）的自注意力键和值追加到目标图，最后 3 步独立收尾。两条 CFG 分支使用相同的参考信息。参考噪声种子为目标种子加 3。起点可在 0 至 0.8 之间调整。此方式增加计算量，不能保证角色一致。复验时固定种子、目标提示词和尺寸，移除全部参考参数做对照。任务 `job.json` 的 `inputs.generation.reference_attention` 记录原任务、文件哈希、变换和采样阶段，复用已有的来源关系。备份或重跑时保留源任务和派生任务，清理按普通生成任务执行。旧记录无需迁移。

   **降低参考干预。** 独立参考下可调整 `reference_strength`（0 至 1，默认 1）和 `reference_layers`（默认 `wide` 是第 3 至 22 层，`middle` 是第 9 至 16 层）。在选定层中，用同一层的原始自注意力输出与联合注意力输出做线性插值。0 跳过共享，1 沿用联合输出。0.35 表示在各选定层混入 35% 联合输出，并不代表最终像素中参考图占 35%。中间值需额外计算。先固定其它条件，仅改变强度，再比较层范围。实际参与的层序号和强度随任务保存。旧任务未设置这两项时使用默认值。

   **局部校色。** 从同一项目的两个单图 RGB PNG 生成任务开始。第一张提供要保留的结构，第二张提供目标颜色。可以使用同一张图，也可以继续使用上次校色的结果。在 WebUI 候选图下打开「局部校色」，或调用本地 MCP 工具 `image_palette_match`。传入项目 `project_id`、原图 `source_job`、色样图 `palette_job`，以及原图范围 `box`（左上角 x、y、宽、高），原图取样点 `source_point` 和色样图取样点 `palette_point`（各为 [x,y]）。按原图像素从左上角开始计数。两个点都应距边缘至少一像素，选平涂区内的点。校色框面积至多 100 万像素，单图上限 1600 万像素。

   两个取样点分别计算 3×3 邻域的 RGB 通道中位数。框内只调整和源样本最大通道差小于 `tolerance`（1 至 128，默认 36）的像素，越接近阈值改动越弱。相似色的其它物件也可能被选中，因此先缩小范围再调容差。此步骤使用本地 Pillow，无需 GPU 或在线服务。每次生成独立的 `palette_match` 任务，在 `job.json` 内保存两个来源及校验值、区域、取样值、算法与版本和输出校验值。沿用任务来源关系和普通候选图的清理、备份约定，旧记录无需迁移。复跑时保留整个来源链，定稿后再加入素材。

   **分层绘制**　安装 Pillow 后，打开单张 RGB PNG 候选的「分层绘制」，或用 MCP `image_cel_pass` 提交 `source_job`、原图所属的 `project_id` 和 `operations`。可从生成、校色或分层候选开始，画布最多 400 万像素。每次提交 1 至 64 个步骤，按顺序处理。以下数组演示在至少 128 × 128 的画布中向上移动局部，再给相近色块添加阴影。

   ```json
   [
     {"box":[20,20,80,80],"dy":-2,"feather":12},
     {"polygon":[[24,26],[90,37],[80,55],[32,50]],"sample":[58,41],"color":"#EBCED8","tolerance":18}
   ]
   ```

   坐标以左上角为原点。`box` 表示 x、y、宽、高，最多 50 万像素。正 `dy` 向下，过渡宽度至少为位移绝对值的两倍且小于短边的一半。填色取当前步骤开始时 `sample` 的单像素颜色，以最大通道差筛选，超过一半容差后逐渐减弱。容差为 1 至 96，多边形为 3 至 512 个顶点，外接框至多 150 万像素。

   黑白线稿可先用 `[{"threshold":200,"seeds":[[30,40,"#2D5AA8"],[90,50,"#F7E1AB"]]}]` 铺色。每次操作取 1 至 256 个点，按亮度阈值（100 至 245）将较暗的像素视为边界。避开边界及相邻一像素，填色点应落在亮区内。同一区域先填色的点优先，白色跳过，纯黑保留给线条。颜色与原稿逐通道相乘，保留黑线。未闭合的线条可能串色，窄小区域可能留白，需检查后再添加阴影。

   白底三视图可先取正面为标尺，逐张标记头顶、下巴、腰带、裙摆和脚底。下面的例子适用于 320 × 640 画布，将头部整体下移 10 像素，腰线与脚底不动。背面看不到下巴时，可用同一发型的发尾作辅助标记。请检查裁边、接缝和肢体比例。

   ```json
   [{"axis":[166,160],"levels":[[0,0,1000],[20,30,1000],[120,130,1000],[240,240,980],[620,620,1000],[640,640,1000]]}]
   ```

   `axis` 指原中轴和目标中轴的横坐标。`levels` 的每行给出原纵坐标、目标纵坐标和相对原宽的千分比（500 至 1500）。使用 2 至 32 行整数，两列纵坐标都从 0 严格递增到画布高度。每段在两条标记线之间插值，画布尺寸固定，超出源图的区域补白。为避免头型变化，头部上下两行应采用相同宽度比例，并与这段高度的缩放比例一致。

   位置需逐图标注。每次提交生成一个合成后的 `cel_pass` 候选，需要保留中间版本时分开提交。任务记录保留父图校验值、操作序列、代码校验值、Pillow 版本与输出校验值。备份和清理规则与校色任务一致，无需迁移。可将其任务 ID 作为本地 Anima 的参考或局部细化输入。

   采样器在左侧增加参考栏。栏宽取画面高度的三分之二，取整到 16 的倍数，最小 128。参考图等比缩放并补白，编码后在每步去噪中固定左栏，最终只解码右栏。总像素限制含参考栏。此方式没有锁定右栏的人物特征，需核对脸型、发饰左右、衣装和转身方向。与固定上部、权重对比和二次细化互斥。沿用现有生成任务的 `job.json`、来源关系与清理规则，旧任务无需迁移。`inputs.generation.reference_panel` 记录源图 ID、文件名、哈希、栏宽和适配方法。归档和复验时同时保留源图任务。

   **双参考试稿。** 首先在同项目生成两个不同的单图任务，每张使用 RGB PNG。在 WebUI 增填「第二参考任务 ID」，或在 `image_generate` 的 `reference_job` 旁增加 `second_reference_job`。左栏上下等分，第一张居上，第二张居下，白色补边。用相同的种子、提示词、宽高、采样器和 LoRA 权重跑一份只有第一张参考的对照。总像素预算不变，每张参考的有效尺寸会变小。生成器没有为人脸或衣装分配专用权重。检查发饰换边、重复、领口、袖口和裙长后再决定是否采纳。任务记录的 `reference_panel` 增加 `layout=left_stacked`、`split_y` 和 `secondary` 的来源与校验值。两张原图均按来源关系登记，重跑或备份时保留两份源任务。

   **固定上部换姿。** 在可用的 Windows Anima TrainFlow 环境中先用 ER-SDE 在纯色背景生成一张候选图。此功能适合头部位置、朝向和表情都不动的半身立绘。选择同项目中已完成且只有一张 RGB PNG 的生成任务，保持画布尺寸一致，在 WebUI 填「换姿或局部细化源图任务 ID」和「保留顶部像素高度」。MCP 在 `image_generate` 的普通请求中增加 `pose_source`（源任务 ID）和 `keep_top`（从画布顶端数起，单位为像素）。例如 640 × 928 立绘的下巴位于第 470 行时，可先试 476。源图需保留，关闭权重对比和二次细化，先检查原尺寸差分再做超分。

   **局部细化（实验）。** 与固定上部使用相同的 `pose_source` 和画布。将 `keep_top` 换为 `"detail_boxes": [[120,160,64,48]], "detail_sigma": 0.32`。WebUI 在「局部细化区域」每行填写一组数字，用逗号分开。按原图像素从左上角量取 x、y、宽、高，支持 1 至 4 个内接椭圆，宽高均至少 16。ER-SDE 以源图编码为起点，局部起始噪声 0.01 至 1，默认 0.32，局部 flow shift 为 1。采样与解码使用同一组椭圆，外侧 30% 半径向内羽化，矩形之外的像素在登记前与原图比对。建议先试 12 步，并在原尺寸检查小范围颜色偏移。与同画布参考、固定顶部、二次细化和权重对比互斥。区域、噪声、羽化和源图校验值随 `inputs.generation.pose` 保存。沿用生成任务的备份和候选清理规则，原任务保持不变，历史任务无需迁移。

   每步采样都用源图上部的编码约束去噪结果，边界下方 24 像素逐渐解除约束。输出时复用上部原始像素，在其下 8 像素内过渡。任务会校验保留区的 RGB 像素完全相同，`inputs.generation.pose` 登记源任务、文件名、哈希及边界。沿用现有任务清单，无需迁移。备份与清理时同时考虑源任务和派生任务。人工检查颈肩接缝、被遮挡发尾、衣领与手指。转头、俯仰和手遮脸需另选对应角度的母版。

   **独立动漫超分。** 在 Windows x64 的本地工具箱点「安装动漫超分」，或调用 `image_install` 并传 `{"target":"upscale"}`。安装器校验 [Real-ESRGAN 官方 Windows 包](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) 的 SHA-256，提取 NCNN Vulkan 20220424 和两套动漫权重，不需要安装训练环境。先完成一次普通出图，再在候选图下点「动画超分 2×」或「插画超分 4×」。也可调用 `image_upscale`，将 `source_job` 和 `source_name` 设为先前任务的 `id` 和 `images[i].name`，`model` 选 `realesr-animevideov3`（2×）或 `realesrgan-x4plus-anime`（4×）。可选整数 `gpu` 指定日志中列出的 Vulkan 编号，留空由程序选择。输入支持已登记的 PNG、JPEG 和 WebP，输出 PNG 至多 4000 万像素。每次生成独立任务，可通过 `image_job`、`image_artifact` 和 `image_replay` 查询、取图和复跑。

   超分沿用现有任务清单，不用迁移旧任务。`jobs/<id>/job.json` 登记源任务、文件名、源图哈希、工具及模型版本、分块尺寸、设备选项和输出哈希。备份复跑资料时同时保留源任务和超分任务。工具与权重位于本地工具目录下的 `realesrgan-ncnn-vulkan-20220424-windows`，可重装。确认安装成功后可清理下载目录的同名 ZIP。请先将要保留的结果加入项目素材，再清理任务目录。

下面分别是 `dataset_save` 和 `lora_train` 的参数。训练时将 `dataset` 替换为上一步返回的 ID。

```json
{
  "name": "style-snapshot-1",
  "source": "reference",
  "trigger": "myCelStyle",
  "items": [
    {"name": "portrait.png", "caption": "woman with short brown hair, teal jacket, head and shoulders"},
    {"name": "garden.jpg", "caption": "two women walking, bright garden, full figure composition"}
  ]
}
```

```json
{
  "dataset": "0123456789abcdef",
  "name": "my_anima_style_r1",
  "base_model": "anima",
  "steps": 1925,
  "save_every": 500,
  "rank": 16,
  "resolution_max_side": 512,
  "lr": 0.00002,
  "seed": 1065270805
}
```

本地推理时，将 `<checkpoint-id>` 替换为 `image_job` 返回的 checkpoint `id`。此例用同一 Seed 对照底模与新权重。

```json
{
  "mode": "local",
  "prompt": "myCelStyle, two women in a garden, crisp flat cel shadows",
  "base_model": "anima",
  "negative": "worst quality, low quality, score_1, score_2, score_3, blurry, text, watermark",
  "loras": ["", "<checkpoint-id>"],
  "width": 512,
  "height": 896,
  "steps": 30,
  "cfg": 4.5,
  "sampler": "er_sde",
  "seed": 271828,
  "count": 2
}
```

## 从 Scenario 到成品

1. `scenario_draft` 接收 `raw` 和可选的说话人映射。返回的 `scenario` 是 JSON 对象，带稳定的文本 ID 和原文行号。用 WebUI 按章节、场景与台词校对，或由程序直接读取。用 `scenario_inspect` 可取得每场的文本和 ID，也可把旧版 Markdown 转成标准 JSON。
2. `scenario_asset_prompt` 接收 `scenario`、场景 ID、`kind`（`background`、`sprite` 或 `cg`）和可选的 `line`、`brief`、`trigger`。它返回提示词和附近的剧本台词，供确认构图与人物细节后生成。
3. 在在线或本地路线挑图后，调用 `renpy_export`。`cues` 和 WebUI 同格式，每个生成素材通过 `image_assets` 映射到任务与文件。`renpy_export` 返回磁盘路径和下载地址。

已有 Scenario 可以调用 `scenario_anchor`，传入 `scenario` 和可选的 `cues`。它按当前条目编号转换绑定，并返回须一起保存的 `scenario` 和 `cues`。导出时可用 `by_line_id` 保存以文本 ID 为键的动作列表，插入文本或调整场景次序后仍指向原条目。重新填写一句已配音的台词时，复核该 ID 上的配音。若删除了仍有绑定的 ID，导出会指出该 ID。

要在 `1:1` 的第一句切换背景，可以给 `renpy_export` 传以下字段，并带上完整的 `scenario`。

```json
{
  "cues": {"1:1": {"1": [{"background": "garden.png"}]}},
  "image_assets": {
    "garden.png": {"job_id": "0123456789abcdef", "name": "local-1-000.png"}
  }
}
```

## 保存与复跑

默认工作目录是 `build/prisma-images`。数据集清单保留标注、顺序和图片 SHA-256，任务记录保留所选底模及哈希、训练分辨率、有效参数、输入数据、工具版本、分词文件哈希、checkpoint 和图像。WebUI 的「恢复数据集 ZIP」会恢复同一个数据集 ID。超过 45 MiB 的 ZIP 可以解压后用 `--reference-dir` 指向含 `dataset.json` 的目录，再调用 `dataset_restore` 并省略 `data`。迁移完整历史时，同时复制所需任务目录和导入的 LoRA。`image_replay` 或 WebUI 的「复跑本地任务」会复用旧参数，在 GPU 工作前核对新记录的输入。旧任务可能没有完整的校验记录。更换显卡、驱动或推理后端仍可能影响结果。

纯净环境可以用 `python webui.py --no-existing-media --image-workspace build/fresh-prisma` 启动。若已准备官方发布文件，可放入该工作目录的 `downloads`，安装器会校验后使用。没有缓存时会从发布源下载。训练 Python 包版本分别记录在 `requirements-lora-win-cu124.txt` 和 `requirements-lora-macos-mps.txt`；Apple MPS 使用 PyTorch 2.8.0 与 torchvision 0.23.0，以支持 FP16 GradScaler，Windows CUDA 版本独立固定。模型、推理工具和训练源码的版本与校验值在 `image_toolkit.py` 中。
