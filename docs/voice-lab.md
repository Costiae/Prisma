# 配音盲听与训练语料

已有录音可以直接盲听。构建需要 Python 3.11+ 和带 loudnorm、libmp3lame 的 FFmpeg。CLI、MCP 的 `agent_edition` 以及 Studio 的 `/api/agent/edition` 共用 target 和 spec。传入作品 ID 或 CLI 项目目录，spec 内的路径从作品根目录起算。操作返回的 output 指向本次运行的输出目录。

## 先听后选

```sh
python -B -m prisma_toolkit --project works/my-novel edition voices --spec direction/voices.json
```

```json
{
  "version": 1,
  "edition": "direction/edition.json",
  "reference": "greeting",
  "methods": {"old":"已发布", "take":"新录"},
  "tests": {"goodbye":{"old":"@edition", "take":"assets/voice/new.wav"}}
}
```

以正式演出的台词 ID 为准。可选 reference 必须有配音，且不参与投票。@edition 取该句原声。其余输入可来自任意引擎或真人录音。每句需要覆盖所有方法，支持 2–8 种。试听副本用固定增益接近 −18 LUFS，增益受原始真峰值 −2 dBTP 上限约束，保留句内动态。显示的是转码前估算值。配乐从该段曲目开头起播，便于比较遮蔽程度，未复刻游戏时间轴和混音自动化。

双击打开 index.html。每句独立洗牌，数字键试听，方向键换句，空格停止。先盲选，再看来源。揭晓后改选的条目不计入盲选统计。可记录错读、气息和其他问题，按字母写批注。换设备前导出 voice-review.json，带上同一 HTML。显示顺序和录音摘要随评审保存。浏览器本地存储只用于恢复现场。评审不会自动覆盖台词、正式配音或更新模型。

## 生成候选

用独立 Python 环境安装匹配显卡的 PyTorch 和 `qwen-tts==0.1.1`，按 [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) 准备 12Hz Base 的完整本地快照，包括 speech_tokenizer。保留模型修订、权重摘要和依赖版本。以下命令在 Prisma start 返回的运行目录执行，python 使用隔离环境。准备 scripts/plan.json 与一段允许使用的 24 kHz 单声道 WAV。

```json
{
  "reference_id":"greeting", "ref":"intermediate/reference.wav",
  "ref_text":"こんにちは。", "language":"Japanese",
  "lines":[{"id":"goodbye","text":"また明日。","seed":413}]
}
```

```sh
python /path/to/prisma_toolkit/qwen_voice.py scripts/plan.json /path/to/model candidates/render --cpu-decode
```

ref 相对于命令工作目录。speaker 仅提供音色特征，icl 还带有参考音频编码和转写。每句用同一 seed，随机生成轨迹仍可能不同。输出分文件夹存放，renders.jsonl 记录实际输入和耗时。仅选用的文件复制到作品 assets，再写入盲听 spec。可用 --mode speaker 或 --mode icl 单独重跑，输出目录必须是新目录。--cpu-decode 将解码放到 CPU，--device cpu 强制全程使用 CPU。正式播放器无需安装模型。

## 微调前准备

```sh
python -B -m prisma_toolkit --project works/my-novel edition voice-data --spec direction/dataset.json
```

```json
{
  "version":1, "speaker":"reader", "training_allowed":true,
  "records":[
    {"id":"r", "speaker":"reader", "split":"reference", "file":"references/r.wav", "text":"こんばんは。"},
    {"id":"t", "speaker":"reader", "split":"train", "file":"references/t.wav", "text":"お待たせ。"},
    {"id":"e", "speaker":"reader", "split":"eval", "file":"references/e.wav", "text":"行こうよ！"}
  ]
}
```

示例仅展示格式。确认录音允许用于训练后才设置 training_allowed。逐句校对转写与表演，按场次分组留出测试台词，同一句的不同录法放在同组。每份清单限定一个声线、一条固定参考、独立训练与测试集。工具检查跨组文本、相同 PCM、空白、峰值与时长（0.5–30 秒），不能识别所有近似重复、错读或授权问题。

输出 audio、manifest.json、train_raw.jsonl 和 eval_raw.jsonl。按[官方微调流程](https://github.com/QwenLM/Qwen3-TTS/tree/main/finetuning) 在输出目录运行 prepare_data.py 编码 train_raw.jsonl，再用 sft_12hz.py 训练。只把训练分组交给编码器和训练器。对每个 checkpoint 合成相同留出集，在盲听页和同一底模零样本结果比较。按错读次数、角色声音一致性、每种情绪的胜票及全弃次数判断是否值得替换。备份采用的结果后，先用 clean --dry-run 核对再清理缓存。
