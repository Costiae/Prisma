# Prisma 项目约定

## Agent 制作文件

- 制作前先读 [Agent 作品目录与清理](docs/storage-standard.md#agent-作品目录与清理)。每部作品使用独立目录，优先在工具仓库外，仓库内用 `works/<作品名>/`。试验放在 `build/<试验名>/`。禁止向源码根目录、原文目录和 `Reference/` 写过程文件。
- 用 `python -B -m prisma_toolkit init <目录>` 初始化一次。后续用 `--project <目录>`。多步制作先 `start`，复用 `--run <id>`。外部工具使用返回的 cwd 和按子进程合并的 env。所有脚本、候选、预览、日志和临时文件放到本次运行对应子目录。外部工具的持久输入以 `start --input` 登记。密钥、完整环境变量、私人对话和内部推理不得写入清单或日志。
- 只将明确采用的成果复制进正式目录，保留旧版。所有子进程退出后执行 `finish <id>`，失败加 `--failed`。检查 `outside_run`、`unexpected` 和 `inspect --untracked`。只清理已核对的 `clean --dry-run` 清单。禁止按通配符清空作品、历史、素材或旧工作区。

## 制作接口

- 接手已有作品时先找 `direction/edition.json`，读取其中的 handoff 和所引用的正式稿。[通用预览与迁移](docs/portable-edition.md)使用 `edition check`、`edition both` 和 `edition pack`。保留稳定台词 ID。新作品的文本、素材、角色设定和特殊演出留在作品目录。通用行为用与真实作品无关的测试验证，不在工具仓库写入私有作品数据。

- 制作流程中的操作都要有 MCP 入口，包括 Scenario、资产提示词、工具和模型安装、数据集、训练、生成、任务与产物、工程导出。WebUI 和 MCP 应复用同一套后端操作及任务记录。
- 新增工作流时，以没有模型和先前生成文件的克隆为起点。在线 API 与本地安装是两条独立入口。记录本地工具版本、生成和训练参数、输入数据和产物，让他人能重跑。
- `Reference/` 与 `build/` 是本机数据。项目运行和文档示例不依赖某台机器已有的模型、图片、密钥或训练权重。
- 新增或变更持久化数据时，按 [Prisma 数据存储规范](docs/storage-standard.md) 定义存储归属、权威记录、版本和引用，并明确如何迁移、备份和清理。WebUI、MCP 和 CLI 共用写入规则。
- 制作路线图从项目输入向各分支扩散。每个节点有独立工作台。顶部以路线图同款简图显示可点击的直接上下游。中间的左栏放输入、工具和参数，右栏放运行过程、日志和成果，窄屏依次向下排列。底部使用「重试」「通过」，通过后成果自动流入所有直接下游。
- 在 `pipeline-nodes.json` 或插件清单注册节点类型和具名端口。`depends_on` 提供旧清单的默认连线，项目图以实例 ID 和具名输入、输出端口连接。WebUI 根据拓扑自动排版。MCP 和 WebUI 共用实例的运行、审核与已通过版本。
- 项目配置按用途保存文本 LLM、图像模型和训练底模。LLM 调用通过 `resolve_llm_settings(config, task)` 读取项目全局 `llm`；只有 `llm_overrides[task].enabled` 为真时才应用该任务的 Override。
