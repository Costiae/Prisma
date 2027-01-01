# 一份作品，多台设备

Prisma 负责读取剧本、组装演出、预览、校验和打包。作品目录保存小说、选材、角色、演出、已确认的决策和下一步。作品可放到仓库外，用自己选的方式传输。无需提交到 Prisma Git，也无需注册 Studio 项目。

## 从零跑一次

在仓库根目录用 PowerShell 和 Python 3.11+ 执行。示例选用仓库里的五行测试文本。实际工作请把 $work 换成新的作品目录。已有作品只需配置入口，无需再次 init。

```powershell
$work = 'build/ferry'
python -B -m prisma_toolkit init $work
$draft = python -B -m prisma_toolkit --project $work draft examples/crossing/raw.md --speakers examples/crossing/speakers.json | ConvertFrom-Json
Copy-Item -LiteralPath $draft.output -Destination "$work/scenario/main.json"
'{"version":1,"scenario":"scenario/main.json","title":"Last crossing","handoff":"direction/next.md"}' | Set-Content "$work/direction/edition.json" -Encoding utf8
'已校对台词。下一步给第二场添背景。' | Set-Content "$work/direction/next.md" -Encoding utf8
$out = python -B -m prisma_toolkit --project $work edition both | ConvertFrom-Json
Join-Path $out.output index.html
Join-Path $out.output renpy
```

用浏览器打开 index.html，点击或按空格推进。目录可以跨场，拆层可以隐藏图层、查看视点与脚本行号、给当前台词写意见。拆层的导出包含台词 ID、当时的舞台状态和意见。存读页可导出和导入阅读进度、书签与意见。浏览器以作品 ID 区分本机存储，以台词 ID 定位内容。台词编辑请保留原 ID。浏览器数据需主动导出，若要随工程传走，可把导出的文件放入 direction 并写进 include。

## 迁移一次

```powershell
$pack = python -B -m prisma_toolkit --project $work edition pack | ConvertFrom-Json
$zip = Join-Path $pack.output edition.zip
$other = 'build/ferry-restored'
Expand-Archive -LiteralPath $zip -DestinationPath $other
python -B -m prisma_toolkit --project $other edition verify
python -B -m prisma_toolkit --project $other edition both
```

用新目录接收自己生成的 ZIP。不要把它解压到另一份正在修改的作品上。到另一台设备时只需将上面最后三步的路径换成本机路径。verify 逐文件核对迁移时的 SHA-256，应在继续修改之前跑。修改后可重新 check 和 pack。verify 比较清单里已有的文件，允许在新设备增加新文件。校验值用于发现漏传和变化，不能证明包的来源。需要两台设备同时写作时请另行协调版本，没有增量同步或自动冲突合并。

## 一个入口

默认打开作品内的 `direction/edition.json`。也可以在目标后传 `--spec direction/v2/edition.json`。所有引用相对于作品根，分隔符用 /，大小写与磁盘一致。唯一的路径前缀是 media，它作用于演出指令、角色图层和 images 里的媒体名。旧 cues 若与素材放在 game/v1 下，就将 media 设为 game/v1。字体路径直接相对于作品根。

```json
{
  "version": 1,
  "title": "渡口",
  "scenario": "scenario/main.json",
  "cues": "direction/cues.json",
  "media": "assets",
  "style": "ja",
  "hide_viewpoint": true,
  "resolution": {"width": 1440, "height": 810},
  "cast": {
    "ferryman": {
      "name": "澪",
      "size": [400, 1000],
      "pos": [0.32, 0],
      "height": 1.05,
      "layers": [{"file": "body.png", "at": [0, 300]}],
      "expressions": {
        "quiet": [{"file": "quiet.png", "at": [0, 0]}],
        "smiling": [{"file": "smiling.png", "at": [0, 0]}]
      }
    }
  },
  "handoff": "direction/next.md",
  "include": ["source/original.md", "direction/feedback.json"]
}
```

只要求 version 和 scenario。font 可指定作品内的 ttf、otf 或 ttc，确认授权并把所需许可列入 include。handoff 指向作品自己的交接文档，建议用几行记录当前版本、用户已确认的规则、待解决问题、下一步和相关台词 ID。不要放聊天记录、凭据或本机环境。确认的决策文件可放在 .prisma/decisions 下并单独列入 include。

沿用 [Scenario 和 cues](scenario-and-cli.md)。speaker、viewpoint、show.actor、hide 和 cast 键采用同一个角色标识，name 指定显示名。没有映射时保留原称呼。原有单图和分层 show 仍可用。以台词 ID 指定表情的写法如下。

```json
{
  "by_line_id": {
    "greeting": [{"background":"pier.jpg"}, {"show":{"actor":"ferryman","expression":"quiet"}}],
    "reply": [{"show":{"actor":"ferryman","expression":"smiling"}}]
  }
}
```

- 表情建立在固定 layers 之上。每次 show 产生完整姿态，单次可覆盖 pos、height。坐标以原图像素计，pos 与 height 分别按屏幕和屏高归一化。制图阶段仍须对齐底图、肤色和表情区域。
- 默认 verbatim 保留原文。ja 给出声对白加「」。无说话人的旁白和当前视点的心声清空姓名框，其他角色的心声显示姓名并用（）包裹。心声由 direction 字段值 thought 指定，不猜姓名切分或心理活动。
- 默认保留在场角色。hide_viewpoint 可隐去当前视点角色，切换时恢复尚未退场的角色及最新表情。
- 场景和声音切点由作品指定。每句可加一个 voice 指令，例如在 by_line_id 中写入 `"reply": [{"voice":"voice/ja/ferryman/reply.ogg"}]`。音频文件相对 media 定位，music 持续到下个切点，sound 和 voice 只对本页生效。

## 图像资产检查器

```powershell
$check = python -B -m prisma_toolkit --project $work edition assets | ConvertFrom-Json
Invoke-Item -LiteralPath (Join-Path $check.output index.html)
```

制作版打开后直接进入图像资产。它包含整部正文、音频及已登记但未出场的差分，适合内部审稿。旁边的 `assets.json` 列出图层、偏移、媒体映射和出场区间，供脚本检查。普通 `web` 和 `both` 的播放器只索引实际出场的图像。有图时可从首页、演出表上方或快捷键 I 进入。纯文本作品隐藏入口。

- 检查器读取 cast、演出与播放器的 event 标记。要额外检查一张尚未使用的图，可在 edition.json 加 `"images": ["props/letter.png"]`。路径相对 media，图片随 pack 迁移。检查器不会遍历目录或导入 include 里的任意图片。
- 在立绘页按角色、出场状态或文件名过滤。命名差分按角色 ID 和表情名区分，换站位不增加差分。点卡片看完整画布，可更换衬底、放大、保存合成 PNG，点图层文件名查看源图。解码失败或图层越界时会提示。
- 选定基准后切换并排、滑动对比或变化区域。对比模式下用左右键在同角色的筛选结果里切换，Esc 回列表。滑动和像素比较要求画布等大。橙色标记预乘 RGB 或透明度变化达到 12/255 的像素，正常表情变化也会点亮。脸型、肤色及画风是否合理需要人工判断。
- 同场连续出场合并为一段。选择使用位置可从该段第一句预览，按 I 回到素材。演出表的「检查本镜素材」可反查镜头起始页所用的图片。
- 「资产批注」针对素材本身，保存在本机浏览器。换设备或重建网页前请导出 `asset-review.json`，到新页面按同作品 ID、资产 ID 导入。文件带有图层和使用区间，冲突时确认是否覆盖。台词或镜头用错差分时用「写意见」，其 `review.json` 与资产批注分别管理。

## 离线播放器模板

执行 edition web 时，框架把 player.html、shell.css、reader.js、home.js、staging.js、inspector.js、inspector.css 和 mixer.js 组合为一个离线文件。作品只交付数据与素材。模板不运行作品脚本。edition.json 可选填 `"player":"direction/player.json"`。该 JSON 会随 pack 迁移，下面是一个完整示例。

```json
{
  "version": 1,
  "cover": "greeting",
  "highlights": {"reply": "渡船启程"},
  "actors": {"ferryman": "Mara"},
  "scenes": {"1:1": "渡口"},
  "backgrounds": {"pier.jpg": "傍晚的栈桥"},
  "music": {"theme.ogg": "归航"},
  "lines": {
    "greeting": {"alternate": "「こんばんは」", "alternateSpeaker": "マラ", "particles": 1},
    "reply": {"event": true, "fadeMs": 900}
  }
}
```

仅 version 必填。cover 用已有台词编号选择标题画面，缺省使用第一页。titleBreak 可指定标题在第几个字符后断行。`palette` 按 70/25/5 色彩构成定义整套作品的 UI 设计语言（可写在 `player.json`、`edition.json` 或 Studio 项目配置中，同时作用于离线播放器、Ren’Py 主题、`START.html` 与配音盲听页）：支持 `tone`（`"dark"` 黑底 / `"light"` 白底）、`font`（`"sans"` 现代黑体 / `"serif"` 文库宋体）、`primary`（主色 `#RRGGBB`）、`secondary`（次要氛围与基底微染色 `#RRGGBB`）与内建题材预设 `preset`（`nocturne`、`sakura`、`ivory`、`cyber`、`crimson`、`vermilion`、`forest`、`ocean`）；省略时默认 `nocturne`，兼容旧字段 `accent`。highlights 用编号和显示名指定首页试听场景，建议选两幕。试听期间保留正篇进度，可在存读中切换到正篇。lines 按台词 ID 索引。fadeMs 指定这一页换曲时的淡入淡出毫秒数，默认 550，范围 0 到 5000，0 直接切换。alternate 为已排版的日文，缺省时显示原文。alternateSpeaker 缺省时姓名框留空，正文原位不动。thought 标识心声，event 标识 CG，center 指定单页居中，particles 为 0、1 或 2。上述选项只用于网页，Ren’Py 和网页共享基本场面、表情、原文与音轨。

- 通用快捷操作：`Space` / `Enter` / `→` / 滚轮下推进，`←` / `Backspace` 返回上句，`B` / `PgUp` / 滚轮上打开回看，`F5` (`Q`) 快速存档，`F9` (`Shift+Q`) 快速读档，`S` (`F2`) 存档，`L` (`F3`) 加载，`A` 自动阅读，长按 `Ctrl` 或 `Tab` 快进，`H` 或右键隐藏对话框，`V` 重播配音，`M` 静音，`G` 鉴赏，`C` 设置，`F11` / `Alt+Enter` 切换全屏。
- 制作审查操作：阅读中按 `N` 或 `Shift+D` 呼出非遮挡右侧拆层与意见停靠坞（舞台不变暗，支持实时开关图层与按台词 ID 写意见），`R` 打开演出表，`I` 打开图像资产检查器，`[` / `]` 逐镜跳转。演出表支持导入/导出 `review.json`，存读支持多页缩略图槽位及跨设备 `progress.json` 导入导出。
- 有配音时首页显示「配音连听」。开启声音后，可按正文顺序只听已配音的台词，播放结束回到首页并保留正篇进度。点击「看原场景」停在这一句，之后按原顺序翻页。按 V 或点姓名框旁的「重听」可重播本句。连听模式可用左右键切换语音，用 A 关闭或恢复自动推进。
- 音乐与配音可独立试听曲目、选择切入点并跳转。导出 voice-lines.json 可获得所有有姓名的对白、第二语言文本和预期文件名。批量导入以台词 ID 命名的音频即可临时试听，刷新即清除。正式发布仍将录音置于作品的 media 下，按台词 ID 绑定 voice 后重新编译。

## 运行和交接边界

| edition 目标 | 输出 |
|---|---|
| check | 校验剧本、角色、素材引用，写 review.json |
| assets | 写内部图像检查页 index.html、资产索引 assets.json 和审阅时间线 |
| web | 写单文件离线网页和审阅时间线 |
| renpy | 写原生工程和审阅时间线 |
| both | 同一次编译生成上述两份产物 |
| pack | 写可编辑工程 edition.zip 和审阅时间线 |
| verify | 核对解压后的文件清单，返回原入口位置 |

check 检查路径、媒体扩展名和图层结构，不替代媒体解码或引擎测试。缺省每次单独运行，结果在返回的 output 目录。指定 --run 时目标目录已存在会拒绝覆盖。审阅文件与已有 review 格式兼容，原有 draft、review、build 命令无需迁移。

pack 带走作品身份、入口、Scenario、cues、可选播放器配置、引用素材、全部已登记的表情、字体、handoff 和 include 中的文件。其他版本、原文、草稿、工具、模型、运行历史均不会自动带走。需要继续生成时，显式带上必要输入和制作脚本。只有明确列出的单个文件会纳入，不能引用运行目录。分享前请核对返回的 inputs。完整灾备仍按[存储规范](storage-standard.md#agent-作品目录与清理)保留整个作品目录。

Studio 通过 agent_edition 或 POST /api/agent/edition 调用同一后端，参数为 project_id、target、spec、run_id。只接受该 Studio 项目范围内的 Agent 目录。迁移包可由独立 CLI 打开，Studio 的资源登记和数据库不在包中。
