# Scenario、演出与命令行

[返回 README](../README.md)

## 返工与演出对照

只处理本地文件时用 `python -m prisma_toolkit`。以下命令从两场短篇开始，输出目录和草稿文件须使用新路径。保留工作区任务、资产登记和导出历史时用 `python prisma.py`，两者共用同一套解析器与编译器。

```sh
python -m prisma_toolkit draft examples/crossing/raw.md build/first.json --speakers examples/crossing/speakers.json
python -m prisma_toolkit review build/first.json > build/first-review.json
python -m prisma_toolkit draft examples/crossing/raw.md build/revision.json --previous build/first.json
```

在 `build/revision.json` 中把第三条文本改成 “That was the fare home.”，保留其 `id`。然后运行下列命令。第一次比较应只有该句的 `text` 变化。

```sh
python -m prisma_toolkit review build/revision.json --before build/first-review.json --changes-only
python -m prisma_toolkit build build/revision.json build/crossing-revision
```

- **从原文重排**时，规则解析器的 `--previous` 读取旧 Scenario JSON。在同章名、同场景 ID 下，整场文本完全一致就逐项复用，否则只复用前后各出现一次的相同文本。复用台词 ID 和已有的对白说话人，新行号映射优先。跨场移动、改写、重复句的歧义需人工核对。此选项不合并旧稿的演出备注或模型批次缓存。用 `by_line_id` 保留演出。旧的按位置绑定仍随位置移动。
- **有素材时**给两次 review 和各自的 build 传入对应的 `--cues` 与 `--font`。完整报告的 `timeline` 按台词列出本句动作、持续的背景、角色与音乐，还有本句配音、音效及实际打包路径。路径包含内容哈希，原地替换同名素材也能比较。`script_line` 指向生成脚本中该句的定位注释。比较忽略单纯的行号变化。
- **检查配音**时，`voice_unchanged_after_edit` 表示改词或换人后仍引用同一份音频，需复听。工作区有录制来源记录时，`voice_source_mismatch` 表示明确冲突。导出时会拦截已知冲突。重录后请明确绑定新录音再导出。已通过的声线与端口不变时，重新通过配音会保留仍匹配的其他录音。
- **范围**限于线性 Scenario 和声明的演出动作。报告不预测阅读速度、音频何时自然结束，也不执行自定义脚本或辨听声音。IDE 另在检查和交付时核对能静态识别的托管配音与对白。没有来源信息的音频仍需人工复核。

MCP 规则解析使用 `scenario_draft` 的 `mode="rules"` 和 `previous`。只读工具 `script_review` 与 HTTP `POST /api/script/review` 共用实现。可传 `scenario`、`cues`、`asset_ids`、`font` 和上次完整报告 `before`，或直接指定项目与旧项目修订。下面的 ID 为占位符，使用 `project_history` 返回的项目修订，区别于脚本版本或节点版本。

```json
{"project_id":"0123456789abcdef","before_revision":"<revision>","changes_only":true}
```

`changes_only` 省略整份时间轴，因此不能作为下一次的基线。审阅 JSON v1 是本地可重建的临时对照，包含原文和素材名，建议放在 `build/`。项目继续以已有 Scenario、演出绑定、素材和项目修订为准。备份这些输入即可，旧报告可删除后重建，无需迁移项目。若要比较同名素材被覆盖前后的变化，覆盖前请保留基线报告。

## 运行基础流水线

构建需要 Python 3.11 或以上版本，仅使用标准库。从仓库根目录运行，先把 `path/to/novel.txt` 换成实际文件路径。中文预览可用 `--font` 指定覆盖所需字符的字体，示例使用 Windows 的微软雅黑。

```powershell
python prisma.py draft 'path/to/novel.txt' build/scenario.json
# 在 WebUI 的「场景与台词」中校对说话人，再构建。
python prisma.py build build/scenario.json build/novel --font C:/Windows/Fonts/msyh.ttc
```

`draft` 保留原文顺序，识别 `#` 章节标题，把 `---`、`◇◇◇` 和缩进的数字分节转换为 JSON 场景。整段用 `「」` 包住的文字在未指定说话人时标记为 `speaker: "？"`，须在构建前校对。`--speakers` 接收原文行号到角色名的 JSON 映射，值为 `null` 时原文引号会作为旁白保留。带卷首简介的小说可以用 `--from-heading '# 章节名'` 指定起点，说话人仍按原文行号填写。

`build` 检查说话人并生成 `game/script.rpy`。省略 `--cues` 就生成纯文字版。要挂载已有素材，可按下例创建 `cues.json`，填入实际文件路径，再用 `--cues cues.json` 构建。`1:1` 指第一章第一场，`1` 和 `4` 指该场的第一条和第四条展示文本。此例假设第四条是周明的第一句对白。每条列表里的动作在对应文本显示前依次执行。相对素材路径以 JSON 文件所在目录为基准，输出工程只复制用到的文件。

```json
{
  "1:1": {
    "1": [{ "background": "assets/station.png" }],
    "4": [
      { "show": { "actor": "周明", "file": "assets/zhouming.png" } },
      { "voice": "assets/zhouming-line-1.wav" }
    ]
  }
}
```

现有动作包括 `background`、`show`、`hide`、`music`、`sound` 和 `voice`。`music: null` 停止音乐，每句有署名的对白最多挂一条 `voice`。换场只推进剧情顺序，画面和音乐延续到相应的演出指令。每条文本都有稳定 ID。演出 JSON 可用 `{"by_line_id":{"line-1":[{"voice":"assets/zhouming-line-1.wav"}]}}` 引用稿件中的 `line-1`。旧的编号绑定可在 WebUI 固定到 ID。重复运行时请为 `draft` 选用新的输出文件，为 `build` 选用新的输出目录。

### 分层立绘与站位

独立 Toolkit 支持在一条 `show` 中组合透明素材。下面的角色站在画面左侧，头顶距画面上边缘 6%，身体从原图的第 460 像素开始。

```json
{
  "show": {
    "actor": "茜",
    "size": [768, 1024],
    "pos": [0.29, 0.06],
    "height": 1,
    "layers": [
      {"file": "akane/body.png", "at": [0, 460]},
      {"file": "akane/concerned.png", "at": [0, 0]}
    ]
  }
}
```

`size` 是组合画布的宽高，`at` 是图层左上角的像素坐标。素材按列表顺序叠放。可选的 `pos` 指定画布顶部中心在屏幕上的相对坐标，默认 `[0.5, 0]`。可选的 `height` 是画布相对屏幕的高度，默认 1。换表情时沿用演员名和站位，再发一次完整的图层列表。相同文件在导出时只打包一份。旧式 `actor` 加 `file` 仍按原规则居中显示。

`review` 的 `actors` 对单图保留文件名，对分层立绘保留完整的 `show` 参数。时间线的 `files` 包含所有可见图层。检查差分时可只改一个表情文件，再用 `review --before` 核对所有受影响的台词，包括立绘沿用到下一句的情况。仍需通过实机画面检查发梢、颈部接缝和站位。

预览需要单独安装 Ren’Py SDK。在 Launcher 里将项目目录设为 `build` 的绝对路径，选择生成的 `novel` 工程。Windows 也可从 SDK 目录运行语法检查，将下例的路径替换为实际工程目录。

```powershell
.\lib\py3-windows-x86_64\python.exe renpy.py 'C:\path\to\Prisma\build\novel' lint --error-code
```

目前已用车站样例、Bukiyou 小说片段和《转生了的大圣女》的序章验证 Scenario 和 `.rpy` 生成。Bukiyou 片段也验证了素材挂载。Ren’Py 的 lint 和实际播放仍待验证。

## Scenario 格式

Scenario v1 是一个 JSON 对象。章节、场景和文本的排列顺序由各自的数组决定。`speaker: null` 表示旁白，`viewpoint`（叙述视角）和 `direction`（动作或语气）是可选的编辑信息。`source` 保存可选的原文或旧版剧本行号，`kind` 分别为 `raw` 和 `legacy`。在 WebUI 可按章节、场景和台词编辑和重排，演出绑定随文本 ID 保留。

```json
{
  "version": 1,
  "chapters": [{
    "id": "1",
    "title": "第一章　末班车",
    "scenes": [{
      "id": "1:1",
      "lines": [
        {"id": "line-1", "speaker": null, "text": "雨敲着玻璃。", "source": {"kind": "raw", "line": 3}},
        {"id": "line-2", "speaker": "林岚", "text": "你还知道回来。", "direction": "压着火"}
      ]
    }]
  }]
}
```

旧版 Markdown 可以直接导入 WebUI 或传给构建命令。Prisma 会保留已有的台词 ID，随后可下载 JSON 或把它保存在项目新版本里。

## 本地参考

`Reference/` 存放本地参考游戏、小说和素材。`examples/` 可放待试跑的本机 TXT 原文。这两处本机数据由 Git 忽略。

Bukiyou 的第一话可以对照小说与 Ren’Py 脚本。罗伊先说话，稍后才显示立绘，这段已用于验证配音和立绘可以挂在不同位置。游戏还用 `layeredimage` 将小春的底图与同画布的脸部差分叠加，可作为后续立绘差分的参考。
