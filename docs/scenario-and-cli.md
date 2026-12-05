# Scenario、演出与命令行

[返回 README](../README.md)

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
