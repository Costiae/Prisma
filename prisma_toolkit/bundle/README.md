# Prisma 便携工程 v2

完整包使用 ZIP 容器。用支持 ZIP 的工具解压到新目录，或把 .prisma 后缀改为 .zip 再解压。保留隐藏的 .prisma 目录和整个目录结构。打开 START.html 查看交接进度、任务和离线预览。只读评审无需网络、Studio、Python 或原电脑。只打开可信来源的文件。

## 第一次接手

用编辑器或 Agent 打开整个目录。在目录内使用 Python 3.11 或更新版，Windows 上可把 python3 换成 py -3。CLI 使用标准库。保存脚本和 JSON 时使用 UTF-8。

    python3 go.py status
    python3 go.py verify
    python3 go.py preview

status 检查本机 Python 和 FFmpeg 命令，按任务声明提示缺少或未确认的能力。verify 检查工程入口摘要、清单内文件和新增的可收录素材。校验用于发现变化，不能验证来源。改稿后看到差异是正常的。preview 在独立运行目录生成单文件 HTML，内嵌已出场的媒体，可另行交付。自带的 play.html 是交接时的快照，音频使用相对路径，须与 work/ 一起保留。

## 结束这轮工作

更新 work/.prisma/tasks.json。每项使用唯一 id、title、status 和可选的 needs。状态为 todo、doing、done 或 blocked。能力可填 python、browser、ffmpeg，未识别的工具或模型需人工确认。新的摘要与下一步用以下命令传入。

    python3 go.py pack --summary "已确认最后一句" --next "检查第二场的配乐切点"
    python3 go.py pack --delta --summary "已确认最后一句" --next "检查第二场的配乐切点"

二选一。每次 pack 都从当前目录的接收版本派生一个新版本，输出路径见终端，位于 work/.prisma/runs 下。版本与源目录分开，避免覆盖。改过作品却未更新 handoff 或提供 --next 时，打包会停止。程序无法判断文字说明是否准确。首次从旧版导入时只能读取现有说明。原目录里的说明与预览不会自动改写，继续下一轮请打开新版本。

完整包可独立使用。增量包只给已有完全一致、未改动底本的设备。按文件传输，变更的大文件通常会整份重传。只改台词且预览页的媒体及脚本尾段完全相同时，增量包会复用底本里的这一段。增量包不能直接解压使用。将包放在底本外，用以下命令比较和恢复到不存在的新目录。

    python3 go.py compare ../update.delta.prisma
    python3 go.py restore ../update.delta.prisma --to ../next
    python3 ../next/go.py verify

完整包也可以用 restore。compare 的 identical 表示版本相同，incoming-newer 表示对方更新，local-newer 表示本机更新，diverged 表示分叉，unrelated 表示作品不同。compare 对比的是版本清单，可同时报告当前目录的未交接更改。收到完整包后用 restore 或解压并 verify 核对实际字节。增量恢复拒绝版本不匹配或底本已修改的情况。遇到分叉请保留两个完整包，比较修改后人工取舍。没有自动合并、自动上传或云端锁。

## 迁移既有作品

在本目录执行，--project 接收带 .prisma/project.json 的原作品目录、v1 解压目录或已解压的 v2 目录。自定义入口和盲听配置使用作品内的相对路径。

    python3 go.py pack --project "/path/to/work" --next "继续审阅"
    python3 go.py pack --project "/path/to/work" --spec direction/edition.json --voices direction/voices.json --next "盲听后选择方案"

正式入口引用的文件和 include 明列的文件会带走。另自动收录 work 下 assets、scenario、direction、reviews 和 .prisma/decisions 内常用文本、图像、音视频等格式，具体后缀见 prisma_toolkit/portable.py 中的 EXT。原文和参考资料按需列入 include。浏览器内的批注需要主动导出到 reviews。隐藏文件、缓存、运行目录、未登记的其他目录或格式不会自动收录。新目录中的全部文件未必都适合分享，请核对清单，过滤规则不能识别所有敏感信息。

需要盲听时显式传 --voices，后续自动沿用。生成盲听页需要带 loudnorm 和 libmp3lame 的 FFmpeg。缺少 FFmpeg 时保留候选录音和配置，只有相关输入未变才沿用校验过的旧盲听页，否则标为 pending，换台设备再生成。此时不代表音频通过了解码或完整业务校验。

## 文件契约

- project.prisma 是 v2 JSON 入口，含项目身份、版本、父版本与祖先摘要、制作入口、状态路径及所有交付文件的 SHA-256。每次交接产生一个版本，工具仅记录祖先，不保存祖先的完整内容。
- work/.prisma/project.json 保留原有作品身份，direction/edition.json 或自定义 spec 引用正式稿。state.json 记录本轮摘要、下一步和变动路径，tasks.json 可编辑，requirements.json 记录通用工具需求。CLI 的 --next 优先于旧交接文档。
- work/.prisma/history/transfer.json 保留原版正式输入校验格式。v2 总清单另覆盖批注、进度、工具和预览。旧版文件请另存。需要恢复所有历史时，应备份整个原工程及已发布版本。
- 随包工具来自 Prisma Toolkit。原工具参考 docs/portable-edition.md 和 docs/voice-lab.md。
