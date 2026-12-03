# Prisma 资源目录

## 项目工作流

路线图的「项目工作流」打开 Workshop。添加或复制节点后，点击输出口再点输入口接线。节点可以拖动，画布空白处可框选。选中的普通节点可封装成 Group，外部连线自动映射到公开端口。展开 Group 后可编辑子图，改动适用于该图中同一类型的所有 Group 实例。高级编辑可直接修改图 JSON。现有项目打开时可继续使用旧路线图。保存图沿用已有实例 ID 和审核历史，替换或恢复会创建新修订。已开始的运行保留原图版本。

`pipeline_graph` 读取当前图，指定 `template: "visual-novel"`、`"empty"` 或 `"portrait-review"` 可预览模板，指定 `revision` 可读取项目的历史图。调用 `pipeline_graph_save` 时传 `project_id`、`base`（没有已保存版本时用空字符串），再传其中一项 `graph`、`template`、已保存的 `template_id` 或要恢复的 `revision`。从已保存模板编辑后应用时，一并传 `graph` 和 `source_template`。图包含以下字段。

| 字段 | 结构 |
| --- | --- |
| `instances` | 实例数组。每项包含稳定的 `id` 和 `type`，可加 `title` 与主操作的默认 `parameters`。内建类型使用 `prisma:<类型ID>`，插件类型使用 `<插件ID>:<类型ID>`。 |
| `connections` | 连线数组。每项使用 `source`、`output`、`target`、`input` 指定两端的实例和端口，可加 `feedback: true`。旧清单的默认连线可以从模板预览取得。 |
| `layout` | Workshop 中的位置，以实例 ID 映射到 `{x, y}`。运行路线图根据拓扑自动排版。 |
| `groups` | 可选的子图定义，以类型 ID 映射到 `title`、`graph`、`inputs`、`outputs` 和 `review`。外层实例类型为 `group:<类型ID>`。 |

节点清单里的 `method.returns` 声明具名输出。`method.bindings` 以参数名映射到 `{"port": "输入口"}` 时，使用该输入口收到的已通过 JSON 值。加上 `kind` 和 `field` 则从已通过的相应资源取字段。一个输入口可连接多个候选输出。若同一来源实例有多条候选连线，选项使用 `来源实例.输出口`。

`pipeline_run` 接收实例 ID、可选的 `input_sources` 和覆盖默认值的 `arguments`，返回 `workflow_run_id`。用 `pipeline_run_read` 按项目和运行 ID 读取锁定的图修订、执行器标识、实参、输入端口和结果。已有专用面板的实例沿用原工作台。新增的可执行实例可在通用工作台填 JSON 参数、运行及查看结果。

对可直接审核的运行，调用 `pipeline_action` 的 `pass` 并传 `run_id`。运行产生的已声明字段成为具名输出。手动审核可以用 `outputs` 将本次通过的资源分配到具名输出口。重试会记录新版本，已发布结果继续供下游使用，直到通过新成果或明确退回发布。停用插件时，已保存的图、端口与审核历史仍可查看。

### Group 与模板交换

Group 的公开输入可映射到一个或多个子节点的具名输入，公开输出映射到一个子节点的具名输出。每个 Group 实例下的节点通过 `<Group 实例>--<子节点实例>` 寻址。一个 Group 定义可供多个实例复用，第一版子图支持普通节点。默认 `review: "internal"` 在相关内部成果均通过后发布公开输出。使用 `"group"` 时，内部审核完成后还要在父节点点「通过」。重跑期间，父图仍可读取上次发布的结果。

内建 `portrait-review` 可分别以在线模型和 ComfyUI 为模型来源，两个 Group 共用通过的角色设计。每组依次合成提示词、生成候选及选图。WebUI 可打开下一步或显式运行它。MCP 的 `pipeline_group_next` 读取下一步，`pipeline_group_step` 启动一个就绪操作，`pipeline_run` 可直接运行指定子节点。候选图和日志保留在各自任务。在线路径和 ComfyUI 路径分别配置。[ComfyUI 连接器](comfyui-local-image.md#prisma-立绘-group)

`pipeline_workshop_validate` 使用运行时编译器检查草稿、端口兼容和循环，并报告需要插件或类型版本的实例。`pipeline_group_pack` 负责框选后的封装。`pipeline_template_save` 创建不可变模板，`pipeline_templates` 列出模板，`pipeline_template_export` 和 `pipeline_template_import` 交换 JSON。导入后可以将同一模板应用到多个项目，各自保存独立图版本。缺插件时图仍可打开，启用兼容版本后可以运行。

### 场景依据与运行用量

「章节梗概」读取已通过的 Scenario。默认按场景提取关键位置的原文，作为可校订提纲。调用 `pipeline_run` 时，`chapter_id` 选择章节，`summaries` 以场景 ID 映射到 `{summary, line_ids}` 以提交校订。每条引用须来自该场景。梗概登记 Scenario 文档和节点版本，供人工确认后通过。制作稿发布时，场景背景、BGM 需求、CG 及角色设计也会记录 Scenario 文档及可对应的台词 ID。

「运行用量」和 `pipeline_usage` 可查看近期工作流运行，也可按实例或运行 ID 查。报告记录服务商实报 Token、粗略输入估算、未知用量、重试、缓存命中、请求及落盘图像数、配音输入字符和关联的通过成果。按章制作复用已通过原文中未变化的批次，前置上下文也是批次输入。选中「本次重新请求模型」或传 `fresh: true` 可另做一次，不覆盖已有缓存。

### 演出绑定与导出验收

WebUI 演出绑定中的「播放音乐」可选择声道默认、循环或只播放一次。通过 MCP 使用 `script_bind` 时，`{"music":{"file":"theme.wav","loop":true}}` 表示循环，布尔值 `false` 表示只播放一次。旧的文件名字符串保持声道默认，`{"music":null}` 停止播放。配音仍通过稳定台词 ID 定位，插入新配音可在该台词替换旧配音。

无模型验收使用同一段 Scenario 导出纯文字和含素材的 ZIP，检查台词位置、素材打包、BGM 播放方式和配音替换。Ren’Py SDK 的 Lint 和运行可从脚本 IDE 使用 `renpy_sdk_start` 启动。播放器应使用实际安装的 SDK 和目标素材验收。

## 按章制作 Scenario

从 Scenario 节点的「按章制作」读取已通过的原文章节。程序保留原文字句和行号，模型输出编号锚定的场景、说话人、视角、表情、音乐和事件 CG 标注，以及角色的叙事分级。成功批次按输入、模型和参数记录，可用同样参数接着处理。已生成的制作稿从脚本 IDE 审查。源树中的 `production/scenario.json` 是可移植 Scenario，`production/staging.json` 保留演出标注与角色分级，Ren’Py 源码把标注放在对应台词或叙述之前。

作品风格、角色设计、场景与事件 CG 声明属于当前项目。背景提示词结合场景声明和作品风格。同一场的音乐切换和事件 CG 都保留原文起点和理由。CG 只为有代表性、情绪强烈且有画面表现力的瞬间声明，制作提示词结合事件构图和 CG 整体风格。角色仅短暂出场且对主线影响有限时，可标为次要角色。次要和待定角色保留对白与角色记录，制作名单只包含明确进入立绘流程的角色。

`scenario_production_review` 的 `cg` 是当前制作稿的完整 CG 列表，每条填写原文行 `at`、`title`、`composition` 和 `reason`。省略 `cg` 会沿用已有标记，传空列表可清空。通过 `character_roles` 按已登记名称填写 `role` 和 `reason`，分级允许 `primary`、`secondary`、`unreviewed`。发布后可用 `scenario_production_registry` 的 `cg-design` 查看 CG 声明，或用 `character-design` 加 `portraits_only: true` 读取立绘制作名单。在验证一份模型制作稿后，可用 `scenario_production_defaults_save` 保存该次模型和实际参数。

「场景背景」传出背景提示词和场景 BGM 需求。「背景生成」收到已通过的场景背景和一个可用的图像模型来源后，通过 `scenario_background_prompt` 载入提示词，把返回的 `prompt_id` 和 `pipeline_node: "background-generation"` 随 `image_generate` 提交。背景生成和事件 CG 节点通过时须关联已可用的图片文件。「音乐生成」的 `pipeline_inputs` 提供整体曲风、场景 BGM 和角色曲参考，场景草稿可以预览。

Scenario 和配音节点的生成日志按项目与运行保存，可用 `generation_log` 按 `run_id` 查询，或用 `include_history: true` 列出近期运行。每次模型请求都记录模型、接口、耗时、服务返回的 Token 和停止原因。Scenario 按章制作还会记录分批的原文范围和缓存命中。文本接口支持流式返回时可预览最近 1,200 个正文字符，思考正文只计字符数，不保存内容。发生解析或校验失败时，可用 `request_id` 和 `include_response: true` 读取对应的失败正文，最多保留 262,144 字符。在线图片的 Provider 和响应统计随任务保存，通过 `image_job` 查询。

每个 Prisma 工作目录有自己的 `catalog.sqlite3`，默认位于 `build/prisma-images/`。项目、剧本、演出绑定、提示词、素材、工具、模型、训练数据、任务和导出使用同一个目录。SQLite 保存可搜索的记录和关系，任务的完整参数及日志可通过任务 ID 查看。

每条资源有一个可空的 `project_id`。打开项目后，资源目录和任务历史按项目查询。底模和工具使用共享目录，图像工作室的训练和生成选择器也可使用共享数据集与 LoRA。将共享素材加入项目或另存项目时，会登记该项目的素材记录。相同的媒体内容共用原文件。

## 浏览与维护

- 在左侧打开「素材」，下方的「资源目录」可在当前项目和共享库之间切换，支持按类别、名称、ID、路径或参数搜索。打开记录可查来源和引用。手动放入 Prisma 可发现目录的资源可用「重新扫描本机目录」登记。
- 在「项目」创建工作区并导入原文；打开项目后编辑会自动写入版本。「另存为新项目」可以从已打开的内容开始一个新项目。
- 项目卡片的「删除项目」将项目移入回收站。在回收站点「恢复项目」可以找回原项目、历史和文件。对应 MCP 工具为 `project_list`、`project_delete` 和 `project_restore_deleted`。
- 打开项目后编辑内容会自动写入版本；顶部提供「写入」「历史记录」和「撤回」。历史版本可以恢复，恢复会新建一个版本以保留完整来路。MCP 提供 `project_history`、`project_undo` 和 `project_restore`。
- 项目工作区的「项目配置」按用途设置文本模型、图像模型和训练底模。文本模型是项目全局 LLM；每个 LLM 任务默认继承它，只有任务的 `llm_overrides.<task>.enabled` 为 `true` 时才合并该任务的 `settings` 覆盖。当前 LLM 调用是 `scenario`。图像生成可分别配置本地底模与在线模型，LoRA 训练有独立训练底模。其他参数包括 LLM Temperature/Token 上限/请求超时/系统提示词、图像 LoRA/权重/尺寸/采样器/步数/CFG/Seed/候选数、训练数据集/续训来源/步数/保存间隔/Rank/学习率/重复次数/Seed、Ren’Py 输出分辨率与默认字体，以及资产提示词默认风格和负面提示词。图像与训练设置会作为该项目新任务的默认值；MCP 可在 `project_save` 的 `config` 中保存这些分组，未传入的字段使用默认值。
- 「API Provider」集中维护连接。OpenAI 兼容接入 Chat Completions、图像生成和语音合成，Anthropic 兼容接入 Messages。域名后没有路径时使用 `/v1`，有路径时将其作为网关的 API 前缀。Fetch Models 保存 `/models` 返回的 metadata。目录不可用或用途识别有误时，可手动声明或编辑模型。连接测试检查模型接口权限。
- 选中服务商后可直接搜索模型并查看能力。思考、多模态、图像／音频／视频输入、工具调用和结构化输出读取 API metadata；缺失时标为未知，可在「详情」手动修正并保留原始 metadata。每个模型的「发送测试」发出一次实际请求，可能消耗额度。最近一次结果记录接口、耗时、HTTP 状态及服务商返回的用量（若提供）。
- 页面下方可分别保存工作区文本、图像和音频默认模型。节点选择 Provider 时默认继承对应模型，也可在节点内选择其他已声明的 Provider 和模型。改选保存在当前浏览器会话，按项目和节点隔离。试跑配置不会写回项目默认参数，运行记录保存实际用到的模型和参数。配音节点的本地路径用于导入已生成的音频。
- Provider、Key、工作区默认和最近一次模型测试保存在 `catalog.sqlite3`。WebUI 和 MCP 共用 `api_providers`、`api_provider_save`、`api_provider_delete`、`api_provider_models`、`api_provider_model_save`、`api_provider_model_test`、`api_provider_test`、`api_model_defaults_save` 和 `speech_generate`。旧项目仍可读取已保存的 API 地址，Key 保存在工作区。
- 原文转写、稳定台词 ID、手动保存 Scenario 与演出绑定、场景提示词和出图都会登记。图像任务保留实际使用的提示词及所选底模、LoRA 和项目。R1–R3 的旧 LoRA 数据关系来自工作目录配置的 `lora-transfer.json`。
- 上传的图片、音频和字体按 SHA-256 存在 `media/`。复用生成图时引用任务原件。导出登记实际使用的 Scenario、演出绑定和素材，数据集、LoRA 和 Ren’Py 导出都可在资源目录找到。

## 脚本工作台

在「剧本」中点选一行，再点「为此句安排演出」，会打开「演出」并定位到相应台词。也可在「演出」直接生成脚本预览，再点选代码中的台词。右侧可预览当前项目的图片或试听音频，插入或替换演出动作。应用后会更新演出绑定和脚本预览。

侧栏一级入口「脚本 IDE」打开当前项目的全量工作区。路线图仍保留脚本节点、直接上下游和通过记录，两处读取同一个工程草稿。未选项目时，先选定入口再打开项目。窄屏用「项目导航」展开入口。

从「演出绑定」点「在脚本 IDE 中编辑」，会在同一工作台打开当前项目。已有工程则打开原源码，首次使用时可把生成的演出预览载为草稿。带 `project` 的页面地址可以在刷新或新标签页中重新打开同一个项目和节点。

「工程」菜单可以创建可运行的起始工程、从 Scenario 生成 `script.rpy`，或导入整个 Ren’Py 工程及素材。工程树以 `game/` 为根，保留导入的相对路径。「源码」支持多标签、语法高亮、缩进、撤销、查找替换、符号跳转和全工程搜索。素材栏可预览媒体并插入已通过资产。「保存全部」或 `Ctrl+S` 保存整份源码与素材映射。

- 「剧情」可跨文件编辑场景、角色、台词、选项、跳转和演出素材，或跳到对应的源码。自定义 Ren’Py 逻辑仍可在源码中编辑。「分支」显示可识别的静态去向。「剧情预览」从 `start` 或剧情页当前场景开始。
- 「界面」可拖动文本、按钮、图片和色块，调整尺寸、可见条件和按钮动作，也可将一个界面作为组件复用。变量可绑定到控件文本，由按钮更新。界面和变量分别写入 `prisma_ui.rpy` 和 `prisma_variables.rpy`。手写或导入的界面可直接编辑源码。
- 「本地化」用 SDK 生成 `tl/<language>/` 翻译模板，载入后作为源码修改。语言素材替换保留原资源路径，并由 Ren’Py 在运行时查找对应语言的替换文件。
- 「版本」可查看每次保存后的源码与素材差异，把历史版本载成新草稿。「工程 → 合并最新版本」会合并分别修改的文件，并逐个询问有冲突的文件要保留哪份内容。
- 「发布」可以在同一工作区检查、通过和下载工程 ZIP。通过记录会把脚本版本交给路线图的导出节点。启动 Prisma 时用 `PRISMA_RENPY_SDK` 指定 SDK 目录，可运行原生 Lint、实机试玩并构建 Windows、Linux 或 macOS 发行包。安装 SDK 的 Web 支持后也会提供 Web 选项。
- 发行变体在 `prisma-variants.json` 中定义截止场景和排除路径。构建任务保留所用版本、目标平台、变体和日志。需要签名更新时，用 `PRISMA_RENPY_UPDATE_KEYS` 指定密钥目录。SDK 从目录读取该项目的 `<project_id>.pem` 并产出独立更新 ZIP。构建不会把更新包上传到外部。 [Ren’Py 命令行用法](https://www.renpy.org/doc/html/cli.html)

MCP 用 `script_editor_open` 读取草稿或指定 `revision`，用 `script_editor_save` 保存 `files`、`project_assets`、`managed_assets` 和所基于的 `base`。`files` 把相对路径映射到源码，`project_assets` 把相对路径映射到已登记的素材 ID。旧版 `text` 参数仍可更新 `script.rpy`。`script_editor_check` 检查工程。在脚本节点通过保存的版本后，`renpy_export` 接受 `script_id`，`renpy_sdk_start` 接受 `revision` 和 `mode`，两者均需 `project_id`。

`script_editor_story` 读取全工程的场景与分支，`script_story_edit` 可用 `files` 和 `file` 编辑支持的跨文件跳转，也兼容原来的单文件 `text`。调用 `script_editor_screens` 和 `script_editor_variables` 生成界面与变量源码，`script_editor_history` 和 `script_editor_diff` 读取保存记录和差异，`script_editor_merge` 可预览草稿合并结果。用 `script_editor_variants` 读取或写出变体配置。构建、翻译任务通过 `renpy_sdk_start` 提交，用 `image_job` 查询状态，分别用 `renpy_sdk_builds` 和 `renpy_sdk_translations` 获取结果。

CodeMirror 构建产物随仓库提供，启动 WebUI 时直接加载。修改编辑器引擎后，可在 `web/editor-build/` 运行 `npm ci --ignore-scripts` 和 `npm run build` 重新生成浏览器包及许可证清单。

## 从 Scenario 制作素材并交付

新项目直接使用默认视觉小说路线图。有已保存图的项目可在「项目工作流」预览最新内建「视觉小说」模板，确认修改后保存。使用同一实例 ID 的节点历史可查回。自定义图可以逐项增添上述节点与端口，保留原连线和布局。[图版本与模板](#项目工作流)

| 工作台 | 从输入到通过 | MCP 节点方法 |
| --- | --- | --- |
| CharaDesign 母版及立绘差分 | 通过角色设计，导入完成的 PNG 或选择上游 Group 成品。细化、局部修脸和表情差分分别审核，候选可叠图。 | `production_portrait_master` · `production_portrait_submit` · `production_portrait_review` |
| 事件 CG | 发布 Scenario 制作稿并登记事件需求。按需求生成候选或导入成图，可选择已通过的立绘、背景作为来源。在线生图会加入参考素材已登记的文字描述，预览和审核保留实际参考图 ID。 | `production_cg_submit` · `production_cg_take` |
| 声音基准和配音 | 为已通过的角色登记音色、语速和说话方向，可关联已通过的人声样例。在配音工作台选择原台词后生成或导入。可填日文读法，同一版输入内重做一句会替换该句的配音。 | `production_voice_profile` · `production_voice_take` |
| BGM 和音效 | 选 Scenario 台词位置，导入 WAV、MP3、OGG 等支持的音频，或配置 ElevenLabs 后生成并试听。BGM 可用已通过的场景音乐提示词，支持循环。 | `production_audio_take` |
| 演出与导出 | 演出绑定选择上游已通过素材与台词。通过后打开脚本 IDE，在「发布」检查并导出 Ren’Py ZIP。无素材时可从 Scenario 直接导出纯文字工程。 | `production_bind_asset` · `script_editor_check` · `renpy_export` |

声音基准选择「在线服务商」时使用工作区配置的语音模型，人声样例和表演方向供制作时核对。选择「导入音频」可登记外部配音，无需服务商密钥。BGM 和音效在线入口读取服务进程的 `ELEVENLABS_API_KEY`。已有音频可直接导入。候选生成可能使用服务商额度，选择生成后才发起请求。[立绘制作说明](local-inpainting.md)

上表的 `production_*` 写入方法通过 `pipeline_run` 传 `project_id`、实例 `node`、`operation` 和 `arguments`。用 `production_media_options` 查询可选台词和资源。生成任务用 `image_job` 查看，CG 和立绘候选可用 `image_replay` 复跑。登记结果用工作流运行 ID 调 `pipeline_action` 通过，节点发布后才会出现在下游。

例如给已有的已通过音乐绑定开场句：

```json
{
  "project_id": "<project-id>",
  "node": "cues",
  "operation": "production_bind_asset",
  "arguments": {
    "line_id": "station-open",
    "asset_id": "<approved-music-asset-id>",
    "action": "music",
    "loop": true
  }
}
```

## 项目路线图

每个路线图节点有独立工作台。顶部用小图显示当前节点和直接上下游，点击邻接节点即可切换。左栏显示输入来源、工具和参数，右栏集中显示运行过程、日志、成果和节点版本。窄屏依次显示输入和成果。脚本 IDE 等需要完整横向空间的编辑器可以横跨两栏。项目中已导入的原文会直接出现在原文节点。

节点清单可用 `panel_areas` 为已登记的面板指定 `parameters`、`results` 或 `wide`。子步骤的面板也使用同一规则。通过和重试仍作用于整个节点。

路线图与工作台共用连线图例。绿色表示下游已接入该来源，蓝色表示上游已放行且下游可选用，灰色表示等待上游放行。实线是普通连接，虚线是回流，首次运行无需等待回流。悬停或聚焦节点会突出它的邻接连线。

底部「重试」用当前参数重新运行本节点，或回到本节点手动调整。「通过」把当前结果自动传给所有直接下游。

| 状态 | 含义 |
| --- | --- |
| 未完成 | 本节点没开始操作，也没有收到上游数据。 |
| 等待上游 | 所需的上游输出还没到齐。节点工作台列出缺少的来源。 |
| 等待处理 | 所需的上游输出已到齐，可以开始运行或重新处理。 |
| 处理中 | 本节点的工具正在运行。 |
| 等待审核 | 已有产物可检查，由作者选择「重试」或「通过」。导入的已有产物也可以进入审核。 |
| 已通过 | 当前产物已人工放行，所有直接下游可使用。 |
| 被跳过 | 本节点没有可放行的产物，直接下游都已用其他数据完成，且这些下游的通过版本仍与其输入一致。 |

每个必需输入口都须收到一个已通过的来源。同一口有多个来源时任一来源通过即可，工作台在多个来源就绪时提供选择。输入缺失会禁用节点工具和「重试」「通过」，后端也会拒绝运行。反馈边仍传递已通过的产物，并且不影响首次运行。用 `pipeline_state.statuses` 或 `pipeline_inputs.status` 查看输入口、已通过来源和缺项。MCP 可用 `pipeline_check` 在运行前校验输入，传 `input_sources` 指定输入口所用的来源。节点版本记录实际选用的来源和版本。

「图像生成」有一个必需的「图像模型」输入口。点击「在线图像 API」通过即可使用 Provider。启用「本地图像与 LoRA」插件后，「本地模型与工具」也可向该输入口提交本地模型或 LoRA。只有一个来源就绪时自动选用，两者都就绪时在输入口切换。提示词可以手写、载入样例或沿用已通过的资产提示词。训练仍须同时收到已通过的模型和数据集。

下游只接收已通过且选中本节点的上游版本。更新输入后，旧结果不会自动流入下游。每个版本记录所属项目、使用的上游版本和产物引用，可从资源目录追溯来源。

在仓库根目录的 `pipeline-nodes.json` 注册内建节点。清单中的每项都继承 `MetaNode`，共用路线图排版、节点工作台、输入状态、版本历史和「重试」「通过」操作。左侧「路线图」按注册顺序列出节点。修改线路时改目标节点的 `depends_on`，有意的回流用 `{"node":"train","feedback":true}` 表示。节点 ID 用于关联历史版本，改名时保留 ID。

MCP 可用 `pipeline_state` 查看拓扑和当前版本，`pipeline_inputs` 获取指定节点接收的上游版本，`pipeline_reusable` 查找可复用产物。`pipeline_action` 与 WebUI 共用 `retry`、`pass` 和 `withdraw` 操作。更新节点时传最近版本的 `id` 作为 `base`，通过时可用 `inputs` 核对上游版本。已有成果可用 `withdraw` 退回，方便撤回当前发布。

### 用清单添加节点

节点可以用 `method.operation` 绑定已注册的 MCP 操作，用 `method.actions` 声明同一节点的辅助操作。 `method.parameters` 由输入口编译而来，`method.returns` 声明通过后可供下游接收的具名结果。带 `type` 的输入口会在注册表编译时校验来源的方法返回类型，工作台读取同一份签名。

在项目中运行节点时，WebUI 和 MCP 都使用 `pipeline_run`，传入 `project_id`、`node` 和方法的 `arguments`。可以用 `input_sources` 指定输入口来源，或用 `operation` 选择该节点声明的辅助操作。`pipeline_describe` 返回签名和各操作的 JSON 参数结构。声明了 `method.bindings` 的参数可以从已通过的输入资源读取，例如 `{"raw":{"port":"raw","kind":"source","field":"text"}}`。自动取值使用的上游版本在调用前会重新核对。运行返回工具结果，发布仍使用 `pipeline_action` 的 `pass`。只有人工步骤的节点使用同样的参数和结果定义，通过审核发布。

扩展节点可以放在单独的 JSON 清单里。以下节点接收已通过的 Scenario，作者在通用工作台提交审阅说明，也可关联目录中的剧本资源。

```json
{
  "version": 1,
  "extends": "MetaNode",
  "nodes": [
    {
      "id": "example-script-review",
      "title": "剧本复核",
      "input": "已通过的 Scenario。",
      "output": "审阅说明和复核过的剧本。",
      "kind": "partial",
      "depends_on": ["scenario"],
      "reuse": ["scenario"]
    }
  ]
}
```

将清单保存为 `review-nodes.json` 后，用 `python webui.py --node-manifest review-nodes.json` 启动或重启服务。可以重复传入 `--node-manifest`。启动时会合并内建和附加节点，并检查重复 ID、未知依赖和未标记为回流的环。WebUI 与所连接的 MCP 使用同一个注册表。

必填字段为 `id`、`title`、`input` 和 `output`。省略 `kind` 时为 `live`，省略 `reuse` 时可选用原文和素材。旧写法 `depends_on` 为每个普通上游各创建一个必需输入口。要为一个输入口提供可替换来源，可在节点上声明 `"input_ports": [{"id":"model","title":"图像模型","sources":["online","models"]}]`。可选输入口声明 `"required": false`。未指定 `panels` 时使用通用工作台。可用 `retry_control` 指定已有重试控件。

### 插件管理

从侧栏「插件管理」用开关启用或停用插件，状态对当前工作区生效。「设置」可编辑插件支持的选项，例如本地图像的底模、工具及缓存路径，重启 Prisma 后应用。用「删除」可以把插件从当前工作区列表和路线图移除，已有成果、节点版本和安装文件仍保留。在「已删除的插件」可以恢复，恢复后再通过开关启用。

附加的 MetaNode 清单可在顶层添加 `"plugin": {"id":"example-review","title":"审阅工具","description":"提供剧本复核节点。"}`，再通过 `--node-manifest` 登记为可启停的插件。MCP 使用 `plugin_list` 查询、`plugin_set_enabled` 切换状态、`plugin_settings` 和 `plugin_save_settings` 查看及保存设置、`plugin_delete` 与 `plugin_restore` 移除及恢复插件。

## 已通过资产

打开项目后，从侧栏进入「已通过资产」。资产按图片、音频、文档、提示词、模型、数据集和导出包等类型展示，可以按来源节点再筛选。同一资产只列一次，详情显示各来源节点及版本，可预览图片、试听音频或读取文档。直接上游版本变化的来源标为「待复核」。选择「退回修改」会停止传递对应来源，并保留版本记录。已停用插件的通过结果仍可在这里查看。

MCP 用 `pipeline_approved_assets` 读取按类型归类的资产和来源，传 `project_id`。`pipeline_approved` 提供节点成果视图，可加 `node` 读取单个节点的完整说明。选择资源后用 `library_item` 查看详情。退回可用 `pipeline_action` 的 `withdraw`，并将当前版本 ID 传给 `base`。

## MCP

| 工具 | 参数示例 |
| --- | --- |
| `library_list` | `{"kind":"lora","query":"prisma","limit":20,"offset":0}` |
| `library_list`（按项目） | `{"project_id":"<项目 ID>","kind":"asset"}` |
| `library_item` | `{"kind":"lora","id":"<查询返回的 ID>"}` |
| `library_refresh` | `{}` |
| `project_save` | 传入 `title`、`scenario_draft` 返回的 `scenario` 对象和可选的 `assets` |
| `project_open` | `{"id":"<项目 ID>"}` |
| `asset_import` | `{"library_id":"<已有素材 ID>"}` |
| `scenario_save` | 传入 Scenario JSON 和可选的 `cues` |
| `script_preview` | 传入 Scenario JSON 和可选的 `asset_ids` |
| `script_bind` | 传入预览使用的 Scenario、cues 和 asset_ids，再指定 `scene`、`index` 与 `cue` |

保存已有项目时，传入项目 `id` 及上次返回的 `revision`，避免覆盖其他设备或客户端保存的新版本。`image_generate` 支持 `prompt_id` 和 `project_id`。`renpy_export` 可以通过 `asset_ids` 传入文件名到素材 ID 的映射。现有 `image_job`、`image_artifact` 等入口仍可读取完整任务和文件。

命令行的 `prisma.py draft` 和 `prisma.py build` 也登记输入与产物。可用 `python prisma.py --workspace <目录> draft ...` 选择目标资源目录。

## 迁移与恢复

新持久化功能和后续目录迁移遵循 [Prisma 数据存储规范](storage-standard.md)。下文描述当前工作区的恢复方式。

首次打开工作目录会导入已有记录。旧数据库升级时会保留已有项目和可明确归属的记录，无项目归属的历史资料进入共享库。项目版本和文档的可迁移清单在 `records/`，复用的上传素材在 `media/`。训练任务、数据集和导出继续使用各自的清单。迁移整个项目工作目录时把所需的 `records/`、`media/`、任务及数据集一并带走，SQLite 可由这些清单重建。LoRA 迁移 ZIP 仍可单独解压为工作目录。工作目录外的本机共享模型和历史引用按本机路径登记。
