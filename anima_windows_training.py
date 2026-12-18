"""Windows CUDA Anima training through Prisma's shared image-job backend."""

from __future__ import annotations

from datetime import datetime, timezone
import ctypes
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha(path: Path) -> str:
    from image_toolkit import sha256_file
    return sha256_file(path)


def _replace_path_assignment(text: str, name: str, path: Path) -> str:
    pattern = rf"(?m)^{re.escape(name)}\s*=\s*Path\([^\r\n]*\)\s*$"
    replacement = f"{name} = Path({path.as_posix()!r})"
    updated, count = re.subn(pattern, lambda _: replacement, text, count=1)
    if count != 1:
        raise ValueError(f"TrainFlow 模板缺少 {name} 路径配置，未启动训练。")
    return updated


def _enable_qwen_cache_device(trainer_root: Path) -> str:
    """Require TrainFlow's Qwen cache path to support CPU or CUDA placement."""
    from image_toolkit import sha256_file

    script = trainer_root / "training" / "sd-scripts" / "anima_train_network.py"
    text = script.read_text(encoding="utf-8")
    if "PRISMA_QWEN_CACHE_DEVICE" not in text:
        raise ValueError("TrainFlow 的 Qwen 缓存设备补丁未安装，未启动训练。")
    return sha256_file(script)


def _available_ram_bytes() -> int | None:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullAvailPhys)
    except (AttributeError, OSError):
        pass
    return None


def _free_vram_mib() -> int | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return int(result.stdout.splitlines()[0].strip())
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return None


def _template_job(images: object) -> tuple[Path, dict]:
    candidates = []
    for manifest in images.jobs.root.glob("*/job.json"):
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
            folder = manifest.parent
            if (record.get("kind") == "train" and record.get("state") == "done"
                    and record.get("options", {}).get("base_model") == "anima"
                    and all((folder / name).exists() for name in
                            ("run_prisma_r1_direct.py", "qwen_chunked_bootstrap.py",
                             "resize_training_images.py", "config-template"))):
                candidates.append((record.get("ended") or record.get("started") or "", folder, record))
        except (OSError, ValueError, AttributeError):
            continue
    if not candidates:
        raise ValueError("找不到已验证的 Windows Anima TrainFlow 运行模板。")
    _, folder, record = max(candidates, key=lambda item: item[0])
    return folder, record


def start_anima_windows_training(images: object, data: dict, *, original: dict | None = None) -> dict:
    from image_toolkit import JOB_ID, number, string, sha256_file

    dataset_id = data.get("dataset")
    if not isinstance(dataset_id, str) or not JOB_ID.fullmatch(dataset_id) or dataset_id not in images.sources():
        raise ValueError("请先保存并选择一个有效的数据集。")
    manifest = images.dataset_manifest(dataset_id, verify=True)
    if not manifest.get("items"):
        raise ValueError("训练数据集为空。")
    name = data.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", name):
        raise ValueError("LoRA 名称须由字母、数字、下划线或短横线组成。")
    requested_steps = number(data.get("steps", 200), "训练步数", 1, 5000, integer=True)
    save_every = number(data.get("save_every", requested_steps), "保存间隔", 1,
                        requested_steps, integer=True)
    rank = number(data.get("rank", 16), "Rank", 2, 64, integer=True)
    learning_rate = number(data.get("lr", 0.00002), "学习率", 0.000001, 0.001)
    seed = number(data.get("seed", 1065270805), "训练 Seed", 0, 2_147_483_647, integer=True)
    resolution_max_side = number(data.get("resolution_max_side", 320), "训练图片最大边长", 320, 768,
                                 integer=True)
    if resolution_max_side not in (320, 512, 768):
        raise ValueError("Windows Anima 训练图片最大边长目前支持 320、512 或 768。")
    if requested_steps // save_every > 30:
        raise ValueError("请增大保存间隔，每次训练最多保存约 30 个中间权重。")

    template_task, template_record = _template_job(images)
    template_settings = json.loads((template_task / "settings.json").read_text(encoding="utf-8"))
    settings_source = json.loads((template_task / "settings.json").read_text(encoding="utf-8"))
    model_paths = {key: Path(settings_source[key]) for key in ("dit_path", "qwen_path", "vae_path")}
    if any(not path.is_file() for path in model_paths.values()):
        raise ValueError("Anima 底模文件不完整，请检查 E: 上已安装的训练模型。")
    trainer_root = images.tools / "anima-trainflow-r1"
    qwen_cache_script_sha256 = _enable_qwen_cache_device(trainer_root)
    trainer_python = trainer_root / "python_embeded" / "python.exe"
    environment_file = trainer_root / "environment.json"
    if not trainer_python.is_file() or not environment_file.is_file():
        raise ValueError("RTX 兼容的 Anima TrainFlow 环境未安装完整。")
    environment = json.loads(environment_file.read_text(encoding="utf-8"))
    model_input = template_record.get("inputs", {}).get("base_model", {})
    expected = {item.get("name"): item.get("sha256") for item in model_input.get("files", [])}
    for path in model_paths.values():
        if expected.get(path.name) and _sha(path) != expected[path.name]:
            raise ValueError(f"Anima 模型校验失败：{path.name}")
    free = shutil.disk_usage(images.home).free
    if free < 1024 ** 3:
        raise ValueError("E: 剩余空间低于 1 GiB，未启动训练。")

    available_ram = _available_ram_bytes()
    free_vram = _free_vram_mib()
    # Qwen is cached before DiT loads, then its encoder is released.
    qwen_cache_device = "cuda" if (
        available_ram is not None and available_ram < 6 * 1024 ** 3
        and free_vram is not None and free_vram >= 3000
    ) else "cpu"

    prompt = "prismaCel, anime illustration, youthful woman, full-body, vivid colors, crisp cel shading"
    negative = "worst quality, low quality, score_1, score_2, score_3, artist name"
    options = {
        "name": name, "base_model": "anima", "base_model_name": "Anima Base V1.0",
        "base_model_repository": "circlestone-labs/Anima",
        "base_model_revision": model_input.get("revision"),
        "dataset": dataset_id, "dataset_name": manifest["name"],
        "steps": requested_steps, "requested_steps": requested_steps,
        "save_every": save_every, "rank": rank, "lr": learning_rate,
        "learning_rate": learning_rate, "optimizer": "AdamW", "batch_size": 1,
        "gradient_accumulation": 1, "repeats": 1, "seed": seed,
        "resolution_max_side": resolution_max_side, "training_resolution": resolution_max_side,
        "precision": "fp16", "trigger_word": "prismaCel", "style_trigger": "prismaCel",
        "prompt": prompt, "negative_prompt": negative,
        "sample_resolution": [512, 768], "sample_steps": 30, "sample_cfg": 4.0,
        "sample_seed": 314202, "sample_during_training": False,
        "sample_skip_reason": "Disabled during RTX 2060 training; compare samples after saving the LoRA.",
        "blocks_to_swap": int(template_settings.get("blocks_to_swap", 26)),
        "qwen_cache_device": qwen_cache_device,
        "host_available_ram_bytes": available_ram,
        "gpu_free_vram_mib": free_vram,
        "qwen3_max_token_length": 128, "vae_chunk_size": int(template_settings.get("vae_chunk_size", 8)),
        "tagging_overwrite": False, "training_dataset_path": "dataset",
    }
    if original:
        options["replay_of"] = original["id"]
    created = _utc_now()

    def work(job: object) -> None:
        task = job.directory
        job.phase("校验 Anima 输入并准备隔离的训练数据")
        copied_template = task / "config-template"
        shutil.copytree(template_task / "config-template", copied_template)
        old_root, new_root = template_task.as_posix(), task.as_posix()
        for file in copied_template.rglob("*"):
            if file.is_file() and file.suffix.lower() in (".toml", ".txt"):
                file.write_text(file.read_text(encoding="utf-8").replace(old_root, new_root), encoding="utf-8")
        dataset_configs = list(copied_template.glob("configs/*_dataset.toml"))
        if len(dataset_configs) != 1:
            raise ValueError("TrainFlow 模板中的数据集配置数量不正确，未启动训练。")
        dataset_config = dataset_configs[0]
        dataset_text = dataset_config.read_text(encoding="utf-8")
        dataset_text, resolution_count = re.subn(
            r"(?m)^resolution\s*=\s*\d+\s*$",
            f"resolution = {resolution_max_side}", dataset_text, count=1)
        if resolution_count != 1:
            raise ValueError("TrainFlow 数据集配置缺少分辨率字段，未启动训练。")
        dataset_config.write_text(dataset_text, encoding="utf-8")
        prompt_file = next(copied_template.glob("configs/*_prompts.txt"))
        prompt_file.write_text(
            f"{prompt} --n {negative} --w 512 --h 768 --l 4.0 --s 30 --d 314202\n", encoding="utf-8")

        preprocess = (template_task / "resize_training_images.py").read_text(encoding="utf-8")
        preprocess = _replace_path_assignment(preprocess, "TASK", task)
        source = images.dataset_root / dataset_id
        preprocess = _replace_path_assignment(preprocess, "SOURCE", source)
        preprocess, max_side_count = re.subn(
            r"(?m)^MAX_SIDE\s*=\s*\d+\s*$",
            f"MAX_SIDE = {resolution_max_side}", preprocess, count=1)
        if max_side_count != 1:
            raise ValueError("训练图片预处理模板缺少最大边长设置，未启动训练。")
        preprocess, dataset_id_count = re.subn(
            r'(?m)("dataset_id"\s*:\s*)"[^"]*"',
            lambda match: match.group(1) + json.dumps(dataset_id),
            preprocess,
            count=1,
        )
        if dataset_id_count != 1:
            raise ValueError("训练图像清单模板缺少 dataset_id 字段，未启动训练。")
        preprocess_path = task / "resize_training_images.py"
        preprocess_path.write_text(preprocess, encoding="utf-8")
        (task / "dataset").mkdir(parents=True, exist_ok=True)
        prepared = subprocess.run([sys.executable, str(preprocess_path)], capture_output=True,
                                  text=True, timeout=120)
        if prepared.returncode:
            raise ValueError("训练图片预处理失败：" + (prepared.stderr or prepared.stdout)[-2500:])
        prepared_summary = json.loads(prepared.stdout.strip().splitlines()[-1])

        runtime_settings = dict(template_settings)
        runtime_settings.update(
            dataset_path=str(task / "dataset"), network_rank=rank,
            blocks_to_swap=options["blocks_to_swap"], learning_rate=f"{learning_rate:.8g}",
            resolution_max_side=resolution_max_side, training_resolution=resolution_max_side,
            side_min=resolution_max_side, side_max=resolution_max_side,
            training_steps=requested_steps, save_steps=save_every, sample_steps=save_every,
            pos_prompt=prompt, neg_prompt=negative, train_seed=seed,
            resume_from_checkpoint=None, resume_completed_steps=0)
        runtime_settings["qwen_cache_device"] = qwen_cache_device
        (task / "settings.json").write_text(
            json.dumps(runtime_settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        runner = (template_task / "run_prisma_r1_direct.py").read_text(encoding="utf-8")
        runner = _replace_path_assignment(runner, "TASK", task)
        run_label = f"RUN_LABEL = {json.dumps(name, ensure_ascii=False)}"
        label_assignment = re.compile(r"(?m)^RUN_LABEL = [^\r\n]*$")
        label_count = len(label_assignment.findall(runner))
        if label_count:
            if label_count != 1:
                raise ValueError("TrainFlow 模板的版本标签不唯一，未启动训练。")
            runner = label_assignment.sub(run_label, runner, count=1)
        else:
            task_id_line = "TASK_ID = TASK.name"
            if runner.count(task_id_line) != 1:
                raise ValueError("TrainFlow 模板缺少唯一的任务 ID 标记，未启动训练。")
            runner = runner.replace(task_id_line, task_id_line + f"\n{run_label}", 1)

        run_id_pattern = re.compile(r'(?m)^(?P<indent>[ \t]*)run_id = f"[^"\r\n]*_direct_')
        runner, run_id_count = run_id_pattern.subn(
            lambda match: f'{match.group("indent")}run_id = f"{name}_direct_', runner, count=1)
        step_label_pattern = re.compile(
            r"(?m)^(?P<indent>[ \t]*)label = [^\r\n]*int\(step\[1\]\)[^\r\n]*if step else [^\r\n]*$"
        )
        runner, step_label_count = step_label_pattern.subn(
            lambda match: f'{match.group("indent")}label = f"{{RUN_LABEL}} · {{int(step[1])}} 步" '
                          f'if step else f"{{RUN_LABEL}} · final"', runner, count=1)
        sample_label_pattern = re.compile(
            r"(?m)^(?P<indent>[ \t]*)label = [^\r\n]*\{target\.stem\}[^\r\n]*$"
        )
        runner, sample_label_count = sample_label_pattern.subn(
            lambda match: f'{match.group("indent")}label = f"{{RUN_LABEL}} · {{target.stem}}"',
            runner, count=1)
        if (run_id_count != 1 or step_label_count != 1 or sample_label_count != 1
                or runner.count("RUN_LABEL") < 3):
            raise ValueError("TrainFlow 模板的版本标记与记录标签不匹配，未启动训练。")
        cache_env_pattern = re.compile(
            r'(?m)^(?P<indent>[ \t]*)"PRISMA_QWEN_CACHE_DEVICE"\s*:\s*"[^"]*",\s*$'
        )
        cache_env_matches = list(cache_env_pattern.finditer(runner))
        if len(cache_env_matches) > 1:
            raise ValueError("TrainFlow 启动模板的 Qwen 缓存设备设置不唯一，未启动训练。")
        if cache_env_matches:
            runner = cache_env_pattern.sub(
                lambda match: f'{match.group("indent")}"PRISMA_QWEN_CACHE_DEVICE": '
                              f'"{qwen_cache_device}",', runner, count=1)
        else:
            cache_env_anchor = '"PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",'
            if runner.count(cache_env_anchor) != 1:
                raise ValueError("TrainFlow 启动模板缺少唯一的缓存设备环境配置，未启动训练。")
            runner = runner.replace(
                cache_env_anchor,
                cache_env_anchor + f'\n            "PRISMA_QWEN_CACHE_DEVICE": "{qwen_cache_device}",',
                1,
            )
        runner_path = task / "run_prisma_r1_direct.py"
        runner_path.write_text(runner, encoding="utf-8")
        shutil.copy2(template_task / "qwen_chunked_bootstrap.py", task / "qwen_chunked_bootstrap.py")

        processed = json.loads((task / "training-images.json").read_text(encoding="utf-8"))
        processed.update(created_at=created, dataset_manifest_sha256=sha256_file(source / "dataset.json"))
        (task / "training-images.json").write_text(
            json.dumps(processed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        by_name = {item["name"]: item for item in processed["items"]}
        dataset_identity = {
            "id": dataset_id, "name": manifest["name"], "revision": manifest.get("revision", 1),
            "manifest_sha256": sha256_file(source / "dataset.json"), "count": len(manifest["items"]),
            "items": [{"name": item["name"], "original": item["original"],
                       "original_sha256": item["sha256"],
                       "training_sha256": by_name[item["name"]]["training_sha256"],
                       "training_size": by_name[item["name"]]["training_size"]}
                      for item in manifest["items"]],
            "processing": f"Bicubic resized to max side {resolution_max_side}, aspect preserved, no crop; trigger prefix is restored by TrainFlow.",
            "template_source_job": template_task.name,
        }
        inputs = {
            "dataset": dataset_identity,
            "base_model": model_input,
            "trainer": {"repository": environment.get("trainer", {}).get("repository"),
                        "revision": environment.get("trainer", {}).get("revision"),
                        "python": environment.get("python", {}).get("version"),
                        "python_executable": str(trainer_python),
                        "packages_path": environment.get("python", {}).get("site_packages"),
                        "torch": environment.get("packages", {}).get("torch"),
                        "cuda_runtime": environment.get("hardware", {}).get("cuda_runtime"),
                        "gpu": environment.get("hardware", {}).get("gpu")},
        }
        job.update(schema_version=1, created_utc=created, inputs=inputs,
                   trainer={"repository": environment.get("trainer", {}).get("repository"),
                            "revision": environment.get("trainer", {}).get("revision"),
                            "launch_route": "Direct single-process Windows CUDA training with Anima block swapping",
                            "runner": "run_prisma_r1_direct.py", "qwen_loader": "qwen_chunked_bootstrap.py",
                            "preprocess_script": "resize_training_images.py",
                            "preprocess_manifest": "training-images.json",
                            "memory_patch": f"Qwen text outputs cached on {qwen_cache_device} before DiT load; 26 DiT blocks offloaded; RTX 2060 FP16.",
                            "qwen_cache_device": qwen_cache_device,
                            "qwen_cache_script_sha256": qwen_cache_script_sha256},
                   runtime={"hardware": environment.get("hardware"),
                            "torch": environment.get("packages", {}).get("torch"),
                            "prepared_images": prepared_summary.get("count"), "max_side": resolution_max_side,
                            "host_available_ram_bytes": available_ram,
                            "gpu_free_vram_mib": free_vram,
                            "qwen_cache_device": qwen_cache_device})

        job.phase(f"Anima TrainFlow · {requested_steps} 步 · RTX 2060")
        try:
            job.run([str(trainer_python), str(runner_path)], cwd=trainer_root,
                    env={"CUDA_VISIBLE_DEVICES": "0", "ACCELERATE_USE_CPU": "False",
                         "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
                         "PYTHONFAULTHANDLER": "1", "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"})
        finally:
            try:
                latest = json.loads((task / "job.json").read_text(encoding="utf-8"))
                job.data.clear()
                job.data.update(latest)
                job.update()
            except (OSError, ValueError):
                pass

    return images.jobs.start("train", options, work)
