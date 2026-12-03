# Windows 独立生图调用手册

其他项目可以直接调用 `sd-cli.exe` 自动出图，也可以自行启动 `sd-server.exe` 使用本机 HTTP 接口。两者使用独立目录这一侧的底模和 LoRA。需要 Prisma 的候选审阅、任务记录或项目素材管理时，才走 Prisma WebUI 或 MCP。

## 本机实际布局

| 内容 | 当前路径 |
| --- | --- |
| 独立生图根目录 | `E:\LLM\image-generation` |
| Anything V3 底模（SD 1.x） | `E:\LLM\image-generation\models\Anything-V3.0-pruned-fp16.safetensors` |
| Windows x64 Vulkan 推理程序及 DLL | `E:\LLM\image-generation\tools\stable-diffusion.cpp\`，其中有 `sd-cli.exe` 和 `sd-server.exe` |
| 工作区训练出的 LoRA | `E:\LLM\image-generation\loras\trained\<任务ID>\`，每个任务下有 checkpoint 和最终权重 |
| 旧实验 LoRA | `E:\LLM\image-generation\loras\legacy\`，包括 R1、R2、R3 |
| Prisma 正式工作区 | `E:\Projects\Codex\Prisma\build\prisma-images\`，包含数据库、数据集、任务、历史记录和安装包缓存 |

当前引擎提交为 `b521db4`，对应 [Windows Vulkan 发布包](https://github.com/leejet/stable-diffusion.cpp/releases/tag/master-1098-b521db4)。当前底模 SHA-256 为 `ed376204fb1e93cde85757de92c9f737dfb53cef97e7fadb33b99f94e2423469`。

独立目录现有 40 个 LoRA 副本，其中 30 个来自训练任务、10 个来自旧实验。底模、推理引擎和 LoRA 各自有完整文件，Prisma 一侧可以单独移动或清理。新训练的权重先归 Prisma 任务管理，需要给其他项目使用时再复制选中的 `.safetensors`，或连同训练资料一并导出。

## PowerShell 直接出图

在调用方项目目录打开 PowerShell。下面先为本机设置运行时根目录。其他机器使用同一套示例时，把第一行改成该机器准备好的 ASCII 路径，底模文件名和目录布局按实际安装调整。建议将生成结果放在调用方项目自己的输出目录。

```powershell
$env:IMAGE_GENERATION_ROOT = 'E:\LLM\image-generation'
$root = $env:IMAGE_GENERATION_ROOT
$engineDir = Join-Path $root 'tools\stable-diffusion.cpp'
$cli = Join-Path $engineDir 'sd-cli.exe'
$model = Join-Path $root 'models\Anything-V3.0-pruned-fp16.safetensors'
$out = Join-Path (Get-Location).Path 'outputs\images'
New-Item -ItemType Directory -Force -Path $out | Out-Null

$prompt = 'anime illustration, a quiet railway platform at dusk, detailed background, soft light'
$common = @(
    '-m', $model,
    '-n', 'blurry, low quality, watermark, text',
    '-W', '512', '-H', '512', '--steps', '20',
    '--sampling-method', 'euler_a', '--cfg-scale', '7', '--clip-skip', '2',
    '-s', '1065270805', '-b', '1'
)
& $cli @common -p $prompt -o (Join-Path $out 'anything-base.png')
if ($LASTEXITCODE -ne 0) { throw "sd-cli 出图失败：$LASTEXITCODE" }
```

成功后在 `outputs\images\anything-base.png` 找到结果。同名路径用于重复输出同一个文件时可能覆盖，批处理应按请求或任务给输出单独命名。`-b` 大于 `1` 时可以在输出名使用 `image-%03d.png` 区分结果。

| 常用参数 | 含义 |
| --- | --- |
| `-m` | 单文件底模路径 |
| `-p` / `-n` | 正向提示词 / 负向提示词 |
| `-W` / `-H` | 宽度 / 高度。首次调用用 `512 × 512` 便于排查 |
| `--steps` / `--sampling-method` | 采样步数 / 采样器 |
| `--cfg-scale` / `--clip-skip` | 提示词引导强度 / CLIP 跳层 |
| `-s` | 固定 Seed。比较不同 LoRA 时保持 Seed、采样和尺寸一致 |
| `-o` | 输出 PNG 路径。调用方负责创建目录和保存结果 |

### 加载一个 LoRA

`--lora-model-dir` 传权重**所在的目录**。正向提示词中的 `<lora:文件名去掉扩展名:权重>` 选择具体文件。下面的 R9 最终权重来自本机现有训练任务，训练数据集登记的触发词是 `prismaCel`。其他 LoRA 按各自数据集或说明填写触发词。

```powershell
Get-ChildItem -LiteralPath (Join-Path $root 'loras') -Recurse -File -Filter '*.safetensors'

$loraDir = Join-Path $root 'loras\trained\0c221ec989f442eb'
$loraName = 'prisma-cel-r9-diverseclean'
$stylePrompt = "prismaCel, $prompt"
& $cli @common -p $stylePrompt -o (Join-Path $out 'style-base.png')
if ($LASTEXITCODE -ne 0) { throw "底模对照出图失败：$LASTEXITCODE" }

$loraPrompt = "$stylePrompt <lora:${loraName}:0.35>"
& $cli @common --lora-model-dir $loraDir -p $loraPrompt -o (Join-Path $out 'style-r9.png')
if ($LASTEXITCODE -ne 0) { throw "LoRA 出图失败：$LASTEXITCODE" }
```

对照图保留相同的普通提示词、触发词和 Seed，第二张额外加载 LoRA。可以从日志检查权重的应用数量，Prisma 也会执行此检查。继续比较中间权重时，把 `$loraName` 改成带 `-step...` 的文件名。Anything V3 使用兼容 SD 1.x 的 LoRA。

## 其他项目从 Python 调用

从当前 PowerShell 启动 Python 时，它会继承 `IMAGE_GENERATION_ROOT`，也可以在调用方配置里设置该环境变量。传入参数列表，图和错误输出由调用方管理。

```python
import os
from pathlib import Path
import subprocess

root = Path(os.environ['IMAGE_GENERATION_ROOT'])
cli = root / 'tools' / 'stable-diffusion.cpp' / 'sd-cli.exe'
model = root / 'models' / 'Anything-V3.0-pruned-fp16.safetensors'
out = Path('outputs/images').resolve()
out.mkdir(parents=True, exist_ok=True)

def render(prompt: str, output: Path, lora: Path | None = None) -> None:
    args = [str(cli), '-m', str(model), '-W', '512', '-H', '512',
            '--steps', '20', '--sampling-method', 'euler_a', '-s', '1065270805']
    if lora is not None:
        args += ['--lora-model-dir', str(lora.parent)]
        prompt += f' <lora:{lora.stem}:0.35>'
    args += ['-p', prompt, '-o', str(output)]
    subprocess.run(args, check=True)

render('anime illustration, a quiet railway platform at dusk', out / 'scene.png')
```

调用方需要复现结果时，随图保存底模及 LoRA 文件名与 SHA-256、引擎提交、提示词、Seed、尺寸和采样参数。多个项目可以用同一份磁盘模型文件，但同时启动的推理进程可能各自占用显存。

## 给其他项目提供本机 HTTP 接口

在一个 PowerShell 窗口启动独立服务。这里用明确的模型和 LoRA 目录，并把监听地址设为 `127.0.0.1`。示例端口为 `17865`，运行后保持该窗口打开，按 `Ctrl+C` 停止。

```powershell
$root = 'E:\LLM\image-generation'
$server = Join-Path $root 'tools\stable-diffusion.cpp\sd-server.exe'
$model = Join-Path $root 'models\Anything-V3.0-pruned-fp16.safetensors'
$loras = Join-Path $root 'loras'
& $server -m $model --lora-model-dir $loras --listen-ip 127.0.0.1 --listen-port 17865
```

在调用方窗口查询模型并请求一张图。`GET /v1/models` 可以确认模型是否已加载。生成接口同步返回，图像在 `data[0].b64_json`。保存前先解码。字段以 [当前发布版本的服务 API](https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/b521db4/examples/server/api.md) 为准。

```powershell
$api = 'http://127.0.0.1:17865'
Invoke-RestMethod -Uri "$api/v1/models"
$body = @{
    prompt = 'anime illustration, a quiet railway platform at dusk'
    size = '512x512'
    n = 1
    output_format = 'png'
}
$result = Invoke-RestMethod -Uri "$api/v1/images/generations" -Method Post `
    -ContentType 'application/json' -Body ($body | ConvertTo-Json -Compress)
$output = Join-Path (Get-Location).Path 'http-image.png'
[IO.File]::WriteAllBytes($output, [Convert]::FromBase64String($result.data[0].b64_json))
```

HTTP 加载 LoRA 时，先查 `GET /sdapi/v1/loras`，使用返回的 `path`。选择需要的条目后，把下面这段加在发送请求前。命令行使用 `<lora:...>` 标签，服务 API 接受结构化的 `lora`。[当前版本的 LoRA 字段](https://raw.githubusercontent.com/leejet/stable-diffusion.cpp/b521db4/examples/server/api.md)

```powershell
$selected = @(Invoke-RestMethod -Uri "$api/sdapi/v1/loras") |
    Where-Object { $_.name -eq 'prisma-cel-r9-diverseclean' } |
    Select-Object -First 1
if (!$selected) { throw '服务的 LoRA 列表里没有选定的权重。' }
$extra = @{ lora = @(@{ path = $selected.path; multiplier = 0.35 }) } |
    ConvertTo-Json -Depth 5 -Compress
$body.prompt = "prismaCel, $($body.prompt) <sd_cpp_extra_args>$extra</sd_cpp_extra_args>"
```

## Prisma 的独立插件安装

Prisma 本机配置在 `build/prisma-images/local-image.json`。`models_dir`、`tools_dir` 和 `downloads_dir` 使用各自在 Prisma 工作区中的目录。插件读取自己的底模、引擎和训练 checkpoint。`E:\LLM\image-generation` 可独立供其他项目使用；两边升级和新增权重分别管理。

- **通过 WebUI 使用。** 在「插件管理」启用「本地图像与 LoRA」，打开「本地模型与工具」查看底模和引擎。使用项目路线图时通过该节点，在「图像生成」或「背景生成」选择本地模型来源，再选择底模或 LoRA。
- **通过 MCP 调用。** 连接 Prisma 的 `http://127.0.0.1:8765/mcp`。用 `plugin_list` 查看状态、`image_catalog` 获取模型和 LoRA ID，再调用 `image_generate`，指定 `mode: "local"` 和 `base_model: "sd1"`。使用 `image_job` 查询任务，完成后用 `image_artifact` 取回结果。项目节点的输入通过规则见 [本地图像与 LoRA 插件指南](local-image-plugin.md)。
- **把外部出图导回 Prisma。** CLI 或 HTTP 的结果先存在调用方项目，再使用 Prisma 的素材上传将选中的图片登记进 Prisma。直接运行 `sd-cli.exe` 和 `sd-server.exe` 时，由调用方维护自己的文件与任务记录。

## 排查顺序

1. **程序启动失败**：运行 `& $cli --version` 和 `& $cli --list-devices`，确认完整保留发行目录中的 DLL，并检查设备列表中的 Vulkan 设备。
2. **找不到模型或 LoRA**：先用 `Test-Path -LiteralPath $model` 检查底模，再确认传的是 LoRA 所在目录、提示词里填的是文件名去掉扩展名。HTTP 以服务枚举出的 `path` 为准。
3. **显存不足**：先做一张 `512 × 512` 图，避免 Prisma 和独立推理同时占用显卡。需要减少 VAE 解码的显存用量时，可给 CLI 加 `--vae-tiling`。用 `--list-devices` 查看实际设备名后再指定 `--backend`。
4. **HTTP 无法访问**：确认服务窗口仍开着、模型已加载、调用端口与启动端口一致。`17865` 是本文的独立服务示例端口，`8765` 是 Prisma WebUI/MCP 端口。
