"""Windows CUDA Anima sampling through Prisma's shared image-job backend."""

from __future__ import annotations

import json
import numpy as np
from PIL import Image
import re
import shutil
from pathlib import Path

from anima_windows_training import _template_job

def _commit_free_mib():
    """Windows commit headroom. CUDA allocations can exhaust commit before VRAM."""
    import ctypes
    import sys

    if sys.platform != "win32":
        return None

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("physical", ctypes.c_uint64), ("free", ctypes.c_uint64),
                    ("limit", ctypes.c_uint64), ("available", ctypes.c_uint64),
                    ("virtual", ctypes.c_uint64), ("virtual_free", ctypes.c_uint64),
                    ("extended", ctypes.c_uint64)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status.available // 1048576
    return None


def _swap_count(available_mib, original):
    if original and "blocks_to_swap" in original.get("runtime", {}):
        return original["runtime"]["blocks_to_swap"]
    # RTX 2060 probes: about 7.9 GiB private at full residency, 5.2 GiB with 20 swapped.
    return 20 if available_mib is not None and available_mib < 9216 else 0


SAMPLE_VAE_CHUNK_SIZE = 2  # Known-good VAE decode setting for the current 512×768 workflow.
SAMPLE_VAE_DISABLE_CACHE = False
SAMPLE_VAE_TILE_SIZE = 128
SAMPLE_VAE_TILE_STRIDE = 64
SAMPLE_FLOW_SHIFT = 3.0  # Anima TrainFlow defaults to 3.0; do not inherit training's discrete shift.


def _sample_image_variation(path: Path) -> float:
    """Return mean per-channel pixel standard deviation for a generated sample."""
    try:
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
        return float(pixels.std(axis=(0, 1)).mean())
    except (OSError, ValueError, TypeError):
        return 0.0


def _toml_string(value: str) -> str:
    return json.dumps(value.replace("\\", "/"), ensure_ascii=False)


def _set_toml(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"(?m)^{re.escape(key)}\s*=.*$")
    line = f"{key} = {value}"
    return pattern.sub(line, text, count=1) if pattern.search(text) else text.rstrip() + "\n" + line + "\n"


def _config_paths(record: dict) -> tuple[Path, Path]:
    command = record.get("trainer", {}).get("command", [])
    try:
        config = Path(command[command.index("--config_file") + 1])
        dataset = Path(command[command.index("--dataset_config") + 1])
    except (ValueError, IndexError, TypeError):
        raise ValueError("训练记录中缺少 Anima 配置文件来源。")
    if not config.is_file() or not dataset.is_file():
        raise ValueError("已完成训练的 Anima 配置文件不完整。")
    return config, dataset


def start_anima_windows_sampling(images: object, options: dict, *, lora_path: Path | None,
                                 lora_id: str, lora_label: str, weights: list[float],
                                 original: dict | None = None) -> dict:
    """Run matched samples using TrainFlow's tested block-swapped sampler."""
    template_task, source_record = _template_job(images)
    settings = json.loads((template_task / "settings.json").read_text(encoding="utf-8"))
    source_training = _config_paths(source_record)
    trainer_root = images.tools / "anima-trainflow-r1"
    python = trainer_root / "python_embeded" / "python.exe"
    bootstrap_source = template_task / "qwen_chunked_bootstrap.py"
    environment_file = trainer_root / "environment.json"
    if not python.is_file() or not bootstrap_source.is_file() or not environment_file.is_file():
        raise ValueError("RTX 兼容的 Anima TrainFlow 采样环境未安装完整。")
    model_paths = {key: Path(settings[key]) for key in ("dit_path", "qwen_path", "vae_path")}
    if any(not path.is_file() for path in model_paths.values()):
        raise ValueError("Anima 底模文件不完整，请检查 E: 上已安装的训练模型。")
    if lora_path is not None and not lora_path.is_file():
        raise ValueError("要比较的 Anima LoRA 文件不存在。")
    if not weights or any(type(weight) not in (int, float) or not 0.0 <= weight <= 1.5 for weight in weights):
        raise ValueError("Anima LoRA 对比权重须在 0 到 1.5 之间。")

    env_info = json.loads(environment_file.read_text(encoding="utf-8"))
    source_inputs = source_record.get("inputs", {})
    model_record = source_inputs.get("base_model", {})
    model_files = model_record.get("files", [])
    for path in model_paths.values():
        expected = next((item for item in model_files if item.get("name") == path.name), None)
        if expected and path.stat().st_size != expected.get("bytes", path.stat().st_size):
            raise ValueError(f"Anima 底模文件大小与训练记录不符：{path.name}")

    prompt = options["prompt"]
    negative = options.get("negative", "")
    training_config_text = source_training[0].read_text(encoding="utf-8")
    width, height = int(options["width"]), int(options["height"])
    steps, cfg, seed = int(options["steps"]), float(options["cfg"]), int(options["seed"])
    sampler = str(options.get("sampler", "euler")).strip().lower()
    if sampler not in {"euler", "er_sde"}:
        raise ValueError(
            f"Windows Anima 采样目前支持 Euler 与 ER-SDE；当前请求的 {sampler!r} 尚未接通。"
        )
    flow_shift = 1.0 if options.get("detail_boxes") else SAMPLE_FLOW_SHIFT
    prompts = [{
        "prompt": prompt,
        "negative_prompt": negative,
        "width": width,
        "height": height,
        "sample_steps": steps,
        "scale": cfg,
        "flow_shift": flow_shift,
        "prisma_sampler": sampler,
        "seed": seed,
        "enum": index,
        "prisma_lora_weight": float(weight),
    } for index, weight in enumerate(weights)]
    output_width, output_height = width, height
    pose_path = None
    second_path = None
    pose = None
    reference_width = options.get("reference_width", 0)
    attention_ref = options.get("reference_mode") == "attention"
    source_id = options.get("pose_source") or options.get("reference_job")
    def checked_reference(ident):
        from image_toolkit import sha256_file
        source_job = images.jobs.get(ident)
        target = source_job["images"][0]
        pose_path = images.artifact(source_job["id"], "images", target["name"])
        digest = sha256_file(pose_path)
        if target.get("sha256") and target["sha256"] != digest:
            raise ValueError("参考图与原任务校验值不一致。")
        with Image.open(pose_path) as source_image:
            if source_image.mode != "RGB" or source_image.format != "PNG":
                raise ValueError("请选择 RGB PNG 参考图。")
            if not options.get("reference_job") and source_image.size != (width, height):
                raise ValueError("固定上部需要相同尺寸的参考图。")
        return pose_path, dict(job=source_job["id"], name=target["name"], sha256=digest)

    if source_id:
        pose_path, pose = checked_reference(source_id)
        if attention_ref:
            layers = range(9, 17) if options["reference_layers"] == "middle" else range(3, 23)
            pose.update(layout="attention", size=[384, 560], resize="contain_lanczos_white",
                        first_step=int(options["reference_start"] * steps), stop_step=max(1, round(0.9 * steps)),
                        layers=list(layers), noise_seed=seed + 3, method="joint_kv_v1",
                        strength=options["reference_strength"], blend="attention_output")
        elif reference_width:
            pose.update(panel_width=reference_width, layout="left", resize="contain_lanczos_white")
            if options.get("second_reference_job"):
                second_path, secondary = checked_reference(options["second_reference_job"])
                pose.update(layout="left_stacked", split_y=height // 2, secondary=secondary)
        elif options.get("detail_boxes"):
            pose.update(detail_boxes=options["detail_boxes"], sigma=options["detail_sigma"],
                        flow_shift=flow_shift, mask="ellipse", feather_fraction=0.3)
        else:
            pose.update(keep_top=options["keep_top"], latent_transition=24, pixel_transition=8)
        prompts[0]["prisma_pose"] = pose
    refinement = None
    if options.get("hires"):
        output_width, output_height = width * 3 // 2, height * 3 // 2
        refinement = dict(width=output_width, height=output_height, steps=8, sigma=options["hires_sigma"],
                          flow_shift=1.0, seed=seed + 2, interpolation="pixel_bicubic")
        for entry in prompts:
            entry["prisma_refine"] = refinement

    def work(job: object) -> None:
        commit_free = _commit_free_mib()
        blocks_to_swap = _swap_count(commit_free, original)
        task = job.directory
        input_dir = task / "inputs"
        output_dir = task / "trainflow-output"
        output_images = task / "images"
        input_dir.mkdir()
        output_images.mkdir()
        source_config, source_dataset = source_training
        training_config = input_dir / "sampling_training.toml"
        dataset_config = input_dir / "training_dataset.toml"
        prompt_file = input_dir / "comparison_prompts.json"
        copied_bootstrap = task / "anima_sampling_bootstrap.py"
        shutil.copy2(source_dataset, dataset_config)

        prompt_file.write_text(json.dumps(prompts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        text = source_config.read_text(encoding="utf-8")
        text = _set_toml(text, "output_dir", _toml_string(output_dir.as_posix()))
        text = _set_toml(text, "output_name", _toml_string("prisma-anima-lora-weight-comparison"))
        text = _set_toml(text, "max_train_steps", "1")
        text = _set_toml(text, "save_every_n_steps", "2")
        text = _set_toml(text, "vae_chunk_size", str(SAMPLE_VAE_CHUNK_SIZE))
        text = _set_toml(text, "vae_disable_cache", str(SAMPLE_VAE_DISABLE_CACHE).lower())
        text = _set_toml(text, "sample_prompts", _toml_string(prompt_file.as_posix()))
        text = _set_toml(text, "sample_at_first", "true")
        text = _set_toml(text, "blocks_to_swap", str(blocks_to_swap))
        if lora_path is not None:
            text = _set_toml(text, "network_weights", _toml_string(str(lora_path)))
        training_config.write_text(text, encoding="utf-8")

        bootstrap = bootstrap_source.read_text(encoding="utf-8")
        marker = "anima_utils.load_qwen3_text_encoder = load_qwen3_text_encoder_chunked\n"
        if marker not in bootstrap:
            raise ValueError("TrainFlow 的 Qwen 分块加载入口与记录版本不匹配。")
        cpu_model_allocation = '    model.to_empty(device="cpu")\n'
        cpu_tensor_copy = "                target.copy_(tensor.to(dtype=target.dtype))\n"
        if bootstrap.count(cpu_model_allocation) != 1 or bootstrap.count(cpu_tensor_copy) != 1:
            raise ValueError("TrainFlow 的 Qwen 流式加载器与预期版本不匹配，未启动采样。")
        bootstrap = bootstrap.replace(
            cpu_model_allocation, '    model.to_empty(device=device)\n', 1
        ).replace(
            cpu_tensor_copy,
            "                target.copy_(tensor.to(device=target.device, dtype=target.dtype))\n",
            1,
        )
        patch = '''
import networks.lora_anima as _prisma_lora_module
from library import anima_train_utils as _prisma_sampling
# Avoid the Windows mapped-storage access violation in safetensors.get_tensor.
# Only the small adapter is read into CPU memory, never the base model.
_prisma_original_load_weights = _prisma_lora_module.LoRANetwork.load_weights
def _prisma_load_adapter(self, file):
    from pathlib import Path
    path = Path(file)
    if path.suffix.lower() != ".safetensors":
        return _prisma_original_load_weights(self, file)
    from safetensors.torch import load
    weights = load(path.read_bytes())
    print("Prisma LoRA decoded from bytes:", len(weights), "tensors", flush=True)
    return self.load_state_dict(weights, strict=False)
_prisma_lora_module.LoRANetwork.load_weights = _prisma_load_adapter
_prisma_lora_state = {"network": None}
_prisma_create_network = _prisma_lora_module.create_network
def _prisma_capture_network(*args, **kwargs):
    network = _prisma_create_network(*args, **kwargs)
    _prisma_lora_state["network"] = network
    return network
_prisma_lora_module.create_network = _prisma_capture_network
_prisma_create_from_weights = _prisma_lora_module.create_network_from_weights
def _prisma_capture_network_from_weights(*args, **kwargs):
    result = _prisma_create_from_weights(*args, **kwargs)
    _prisma_lora_state["network"] = result[0]
    return result
_prisma_lora_module.create_network_from_weights = _prisma_capture_network_from_weights
_prisma_sample_one = _prisma_sampling._sample_image_inference
_prisma_original_do_sample = _prisma_sampling.do_sample
_prisma_active_sampler = {"name": "euler"}
def _prisma_detail_mask(pose, height, width, stride, device):
    import torch
    yy = (torch.arange(height, device=device).float()[:, None] + 0.5) * stride
    xx = (torch.arange(width, device=device).float()[None, :] + 0.5) * stride
    mask = torch.zeros((height, width), device=device)
    for x0, y0, w, h in pose["detail_boxes"]:
        distance = (((xx - x0) * (2.0/w) - 1.0).square() + ((yy - y0) * (2.0/h) - 1.0).square()).sqrt()
        alpha = ((1 - distance) / pose["feather_fraction"]).clamp(0, 1)
        mask = torch.maximum(mask, alpha.square() * (3 - 2 * alpha))
    return mask[None, None, None]

def _prisma_er_sde_do_sample(height, width, seed, dit, crossattn_emb, steps, dtype, device,
                             guidance_scale=1.0, flow_shift=3.0, neg_crossattn_emb=None,
                             *, initial=None, start_sigma=1.0):
    import torch as _prisma_er_torch
    pose = _prisma_active_sampler.get("pose")
    panel_width = (pose or {}).get("panel_width", 0)
    share = (pose or {}).get("layout") == "attention"
    latent_h = height // 8
    latent_w = (width + panel_width) // 8
    shape = (1, 16, 1, latent_h, latent_w)
    init_generator = _prisma_er_torch.Generator(device="cpu")
    noise_generator = _prisma_er_torch.Generator(device="cpu")
    if seed is None:
        init_generator.seed()
        noise_generator.seed()
    else:
        init_generator.manual_seed(int(seed))
        noise_generator.manual_seed(int(seed) + 1)
    x = _prisma_er_torch.randn(shape, generator=init_generator, device="cpu", dtype=_prisma_er_torch.float32).to(device)
    if pose:
        import os as _pose_os
        import hashlib as _pose_hash
        import io as _pose_io
        import numpy as _pose_np
        from PIL import Image as _PoseImage
        def _load_reference(key, info):
            with open(_pose_os.environ[key], "rb") as stream:
                blob = stream.read()
            if _pose_hash.sha256(blob).hexdigest() != info["sha256"]:
                raise ValueError("Pose reference changed")
            with _PoseImage.open(_pose_io.BytesIO(blob)) as source:
                return source.copy()
        image = _load_reference("PRISMA_POSE_SOURCE", pose)
        if share:
            from PIL import ImageOps as _PanelOps
            image = _PanelOps.pad(image, tuple(pose["size"]), method=_PoseImage.Resampling.LANCZOS, color="white")
        elif panel_width:
            from PIL import ImageOps as _PanelOps
            def _fit(source, h):
                return _PanelOps.pad(source, (panel_width, h), method=_PoseImage.Resampling.LANCZOS, color="white")
            if "secondary" in pose:
                split = pose["split_y"]
                other = _load_reference("PRISMA_SECOND_REFERENCE", pose["secondary"])
                panel = _PoseImage.new("RGB", (panel_width, height), "white")
                panel.paste(_fit(image, split), (0, 0))
                panel.paste(_fit(other, height - split), (0, split))
                image = panel
            else:
                image = _fit(image, height)
        rgb = _prisma_er_torch.from_numpy(_pose_np.array(image)).permute(2, 0, 1)[None, :, None].to(device).float()
        _prisma_active_sampler["rgb"] = rgb
        vae = _prisma_active_sampler["vae"]
        previous_device = vae.device
        _prisma_er_torch.cuda.empty_cache()
        try:
            vae._prisma_probe_state["phase"] = "pose_encode"
            vae.to(device)
            anchor = vae.encode_pixels_to_latents(rgb / 127.5 - 1.0).float()
        finally:
            vae.to(previous_device)
            _prisma_er_torch.cuda.empty_cache()
            vae._prisma_probe_state["phase"] = "sampling"
        if share:
            # The reference noise has its own stream so that the target is a matched text-only run.
            gen = _prisma_er_torch.Generator(device="cpu").manual_seed(pose["noise_seed"])
            anchor_noise = _prisma_er_torch.randn(anchor.shape, generator=gen, device="cpu").to(device)
            anchor_mask = _prisma_er_torch.zeros_like(anchor[:, :1, 0], dtype=dtype)
            blocks = getattr(dit, "blocks", None)
            if blocks is None or len(blocks) <= max(pose["layers"]):
                raise RuntimeError("Unexpected Anima block layout for attention reference")
            shared_layers = [blocks[idx].self_attn for idx in pose["layers"]]
        elif "detail_boxes" in pose:
            editable = _prisma_detail_mask(pose, latent_h, latent_w, 8, device)
            initial, start_sigma, flow_shift = anchor, pose["sigma"], pose["flow_shift"]
        elif not panel_width:
            rows = _prisma_er_torch.arange(latent_h, device=device) * 8 + 4
            editable = ((rows - pose["keep_top"]) / pose["latent_transition"]).clamp(0, 1).view(1,1,1,-1,1)
        print("Prisma pose anchor:", pose, flush=True)
    if initial is not None:
        # Rectified flow interpolates linearly between the clean latent and noise.
        x = initial.float() * (1.0 - start_sigma) + x * start_sigma
    sigmas = _prisma_er_torch.linspace(start_sigma, 0.0, steps + 1, device=device, dtype=_prisma_er_torch.float32)
    flow_shift = float(flow_shift)
    if flow_shift != 1.0:
        sigmas = (sigmas * flow_shift) / (1.0 + (flow_shift - 1.0) * sigmas)
    if sigmas.numel() > 1 and sigmas[0] >= 1.0:
        sigmas = sigmas.clone()
        sigmas[0] = 0.9999
    padding_mask = _prisma_er_torch.zeros(1, 1, latent_h, latent_w, dtype=dtype, device=device)
    use_cfg = guidance_scale > 1.0 and neg_crossattn_emb is not None
    def _predict(state, sigma):
        timestep = sigma.reshape(1).to(device=device, dtype=dtype)
        model_state = state.to(dtype=dtype)
        positive = dit(model_state, timestep, crossattn_emb, padding_mask=padding_mask).float()
        if use_cfg:
            negative = dit(model_state, timestep, neg_crossattn_emb, padding_mask=padding_mask).float()
            return negative + guidance_scale * (positive - negative)
        return positive
    def _velocity(state, sigma, step):
        if not share or pose["strength"] == 0 or not pose["first_step"] <= step < pose["stop_step"]:
            return _predict(state, sigma)
        # Store only rotated K/V for this timestep. Both CFG branches see the same reference.
        cache = {}
        restored = []
        reading = False
        local_only = False
        def _blend(forward):
            def _mixed(*args, **kwargs):
                nonlocal local_only
                if not reading:
                    return forward(*args, **kwargs)
                # Identical layer inputs, with and without reference keys. Scaling values
                # alone would still change the self-attention softmax denominator.
                local_only = True
                try:
                    base = forward(*args, **kwargs)
                finally:
                    local_only = False
                return base.lerp(forward(*args, **kwargs), pose["strength"])
            return _mixed
        def _wrap(original, idx):
            def _compute(*args, **kwargs):
                q, k, v = original(*args, **kwargs)
                if local_only:
                    return q, k, v
                if not reading:
                    cache[idx] = (k.to(dtype=dtype), v.to(dtype=dtype))
                    return q, k, v
                rk, rv = cache[idx]
                return (q, _prisma_er_torch.cat((k, rk.to(k.dtype)), dim=1),
                        _prisma_er_torch.cat((v, rv.to(v.dtype)), dim=1))
            return _compute
        try:
            for idx, layer in enumerate(shared_layers):
                original = layer.compute_qkv
                restored.append((layer, "compute_qkv", vars(layer).get("compute_qkv")))
                layer.compute_qkv = _wrap(original, idx)
                if pose["strength"] < 1:
                    restored.append((layer, "forward", vars(layer).get("forward")))
                    layer.forward = _blend(layer.forward)
            ref_state = anchor.lerp(anchor_noise, sigma).to(dtype=dtype)
            dit(ref_state, sigma.reshape(1).to(dtype=dtype), crossattn_emb, padding_mask=anchor_mask)
            if len(cache) != len(shared_layers):
                raise RuntimeError("Incomplete Anima reference attention capture")
            reading = True
            return _predict(state, sigma)
        finally:
            cache.clear()
            for layer, name, original in reversed(restored):
                if original is None:
                    delattr(layer, name)
                else:
                    setattr(layer, name, original)
    def _noise_scaler(value):
        return value * ((value ** 0.3).exp() + 10.0)
    def _noise_sample():
        return _prisma_er_torch.randn(
            shape, generator=noise_generator, device="cpu", dtype=_prisma_er_torch.float32
        ).to(device)
    lambdas = sigmas / (1.0 - sigmas).clamp_min(1.0e-8)
    points = _prisma_er_torch.arange(200, dtype=_prisma_er_torch.float32, device=device)
    old_denoised = None
    old_denoised_d = None
    for i in range(steps):
        sigma_s, sigma_t = sigmas[i], sigmas[i + 1]
        velocity = _velocity(x, sigma_s, i)
        denoised = x - sigma_s * velocity
        if panel_width:
            # Joint attention sees both views. Constrain only the reference, never the new drawing.
            denoised[..., :panel_width // 8] = anchor
        elif pose and not share:
            # Project clean estimates, leaving the solver's noise trajectory intact.
            denoised = anchor.lerp(denoised, editable)
        stage = min(3, i + 1)
        if float(sigma_t.item()) == 0.0:
            x = denoised
        else:
            lambda_s, lambda_t = lambdas[i], lambdas[i + 1]
            alpha_s, alpha_t = 1.0 - sigma_s, 1.0 - sigma_t
            r_alpha = alpha_t / alpha_s
            r = _noise_scaler(lambda_t) / _noise_scaler(lambda_s)
            x = r_alpha * r * x + alpha_t * (1.0 - r) * denoised
            if stage >= 2:
                dt = lambda_t - lambda_s
                lambda_step_size = -dt / 200.0
                lambda_pos = lambda_t + points * lambda_step_size
                scaled_pos = _noise_scaler(lambda_pos)
                s = (1.0 / scaled_pos).sum() * lambda_step_size
                denoised_d = (denoised - old_denoised) / (lambda_s - lambdas[i - 1])
                x = x + alpha_t * (dt + s * _noise_scaler(lambda_t)) * denoised_d
                if stage >= 3:
                    s_u = ((lambda_pos - lambda_s) / scaled_pos).sum() * lambda_step_size
                    denoised_u = (denoised_d - old_denoised_d) / ((lambda_s - lambdas[i - 2]) / 2.0)
                    x = x + alpha_t * ((dt ** 2) / 2.0 + s_u * _noise_scaler(lambda_t)) * denoised_u
                old_denoised_d = denoised_d
            variance = (lambda_t ** 2 - lambda_s ** 2 * r ** 2).clamp_min(0.0)
            x = x + alpha_t * _noise_sample() * variance.sqrt()
        old_denoised = denoised
    refine = _prisma_active_sampler.get("refine")
    if initial is None and refine:
        print("Prisma Anima refinement:", refine, flush=True)
        # Interpolating latent channels directly can split single ink lines into echoes.
        vae = _prisma_active_sampler["vae"]
        previous_device = vae.device
        _prisma_er_torch.cuda.empty_cache()
        try:
            vae.to(device)
            pixels = vae.decode_to_pixels(x.to(dtype=dtype)).squeeze(2)
            vae._prisma_probe_state["phase"] = "vae_encode"
            pixels = _prisma_er_torch.nn.functional.interpolate(
                pixels.float(), size=(refine["height"], refine["width"]),
                mode="bicubic", align_corners=False).clamp_(-1.0, 1.0)
            # This TrainFlow VAE consumes the same [-1, 1] range that it decodes.
            base = vae.encode_pixels_to_latents(pixels.unsqueeze(2))
            del pixels
        finally:
            vae.to(previous_device)
            _prisma_er_torch.cuda.empty_cache()
            vae._prisma_probe_state["phase"] = "sampling"
        return _prisma_er_sde_do_sample(
            refine["height"], refine["width"], refine["seed"], dit, crossattn_emb,
            refine["steps"], dtype, device, guidance_scale, refine["flow_shift"],
            neg_crossattn_emb, initial=base, start_sigma=refine["sigma"])
    return x[..., panel_width // 8:].contiguous().to(dtype=dtype)
def _prisma_dispatch_do_sample(*args, **kwargs):
    if _prisma_active_sampler["name"] == "er_sde":
        print("Prisma Anima sampler: ER-SDE (stage 3), rectified-flow velocity adapter, flow_shift=3.", flush=True)
        return _prisma_er_sde_do_sample(*args, **kwargs)
    return _prisma_original_do_sample(*args, **kwargs)
_prisma_sampling.do_sample = _prisma_dispatch_do_sample
def _prisma_sample_with_weight(*args, **kwargs):
    prompt_dict = kwargs.get("prompt_dict")
    if prompt_dict is None and len(args) > 8:
        prompt_dict = args[8]
    _prisma_active_sampler["refine"] = (prompt_dict or {}).get("prisma_refine")
    _prisma_active_sampler["pose"] = (prompt_dict or {}).get("prisma_pose")
    if prompt_dict is not None:
        _prisma_active_sampler["name"] = str(prompt_dict.get("prisma_sampler", "euler")).lower()
    vae = kwargs.get("vae")
    if vae is None and len(args) > 4:
        vae = args[4]
    _prisma_active_sampler["vae"] = vae
    if SAMPLE_VAE_KEEP_ON_GPU and vae is not None and not getattr(vae, "_prisma_keep_on_gpu", False):
        original_vae_to = vae.to
        vae_state = {"on_gpu": str(vae.device).startswith("cuda")}
        def _prisma_keep_vae_on_gpu(device, *to_args, **to_kwargs):
            device_type = getattr(device, "type", str(device).split(":", 1)[0])
            if vae_state["on_gpu"] and device_type == "cpu":
                print("Prisma VAE remains on GPU between samples to avoid a host-memory copy.", flush=True)
                return vae
            result = original_vae_to(device, *to_args, **to_kwargs)
            vae_state["on_gpu"] = str(vae.device).startswith("cuda")
            return result
        vae.to = _prisma_keep_vae_on_gpu
        vae._prisma_keep_on_gpu = True
    if vae is not None and not getattr(vae, "_prisma_memory_probe", False):
        original_decode_to_pixels = vae.decode_to_pixels
        _prisma_probe_state = {"phase": "sampling"}
        def _prisma_host_memory():
            try:
                import ctypes as _prisma_ctypes
                from ctypes import wintypes as _prisma_wintypes
                class _PrismaMemoryStatus(_prisma_ctypes.Structure):
                    _fields_ = [("dwLength", _prisma_ctypes.c_ulong),
                                ("dwMemoryLoad", _prisma_ctypes.c_ulong),
                                ("ullTotalPhys", _prisma_ctypes.c_ulonglong),
                                ("ullAvailPhys", _prisma_ctypes.c_ulonglong),
                                ("ullTotalPageFile", _prisma_ctypes.c_ulonglong),
                                ("ullAvailPageFile", _prisma_ctypes.c_ulonglong),
                                ("ullTotalVirtual", _prisma_ctypes.c_ulonglong),
                                ("ullAvailVirtual", _prisma_ctypes.c_ulonglong),
                                ("ullAvailExtendedVirtual", _prisma_ctypes.c_ulonglong)]
                class _PrismaProcessMemoryCounters(_prisma_ctypes.Structure):
                    _fields_ = [("cb", _prisma_wintypes.DWORD),
                                ("PageFaultCount", _prisma_wintypes.DWORD),
                                ("PeakWorkingSetSize", _prisma_ctypes.c_size_t),
                                ("WorkingSetSize", _prisma_ctypes.c_size_t),
                                ("QuotaPeakPagedPoolUsage", _prisma_ctypes.c_size_t),
                                ("QuotaPagedPoolUsage", _prisma_ctypes.c_size_t),
                                ("QuotaPeakNonPagedPoolUsage", _prisma_ctypes.c_size_t),
                                ("QuotaNonPagedPoolUsage", _prisma_ctypes.c_size_t),
                                ("PagefileUsage", _prisma_ctypes.c_size_t),
                                ("PeakPagefileUsage", _prisma_ctypes.c_size_t),
                                ("PrivateUsage", _prisma_ctypes.c_size_t)]
                status = _PrismaMemoryStatus()
                status.dwLength = _prisma_ctypes.sizeof(status)
                ok = _prisma_ctypes.windll.kernel32.GlobalMemoryStatusEx(_prisma_ctypes.byref(status))
                if ok:
                    counters = _PrismaProcessMemoryCounters()
                    counters.cb = _prisma_ctypes.sizeof(counters)
                    get_memory_info = _prisma_ctypes.WinDLL("psapi.dll").GetProcessMemoryInfo
                    get_memory_info.argtypes = [_prisma_wintypes.HANDLE,
                                                _prisma_ctypes.POINTER(_PrismaProcessMemoryCounters),
                                                _prisma_wintypes.DWORD]
                    get_memory_info.restype = _prisma_wintypes.BOOL
                    process = _prisma_ctypes.windll.kernel32.GetCurrentProcess()
                    if get_memory_info(process, _prisma_ctypes.byref(counters), counters.cb):
                        return (status.ullAvailPhys, status.ullTotalPhys, status.dwMemoryLoad,
                                counters.WorkingSetSize, counters.PrivateUsage)
                    return status.ullAvailPhys, status.ullTotalPhys, status.dwMemoryLoad, None, None
            except BaseException:
                pass
            return None, None, None, None, None
        def _prisma_memory_snapshot(label, torch):
            if not torch.cuda.is_available():
                return
            import time as _prisma_time
            free_bytes, total_bytes = torch.cuda.mem_get_info()
            stats = torch.cuda.memory_stats()
            host_free, host_total, host_load, process_working_set, process_private = _prisma_host_memory()
            host_text = ("host_free={:.0f}MiB/{:.0f}MiB".format(
                host_free / 1048576, host_total / 1048576)
                         if host_free is not None and host_total is not None
                         else "host_memory=unavailable")
            if host_load is not None:
                host_text += " host_load={}%, process_ws={:.0f}MiB, process_private={:.0f}MiB".format(
                    host_load,
                    process_working_set / 1048576 if process_working_set is not None else 0,
                    process_private / 1048576 if process_private is not None else 0)
            print(
                "Prisma CUDA probe [{}]: utc={}, phase={}, device={}, global_free={:.0f}MiB/{:.0f}MiB, "
                "allocated={:.0f}MiB, reserved={:.0f}MiB, peak_allocated={:.0f}MiB, "
                "peak_reserved={:.0f}MiB, inactive_split={:.0f}MiB, alloc_retries={}, ooms={}, {}".format(
                    label, _prisma_time.strftime("%Y-%m-%dT%H:%M:%SZ", _prisma_time.gmtime()),
                    _prisma_probe_state["phase"], torch.cuda.current_device(),
                    free_bytes / 1048576, total_bytes / 1048576,
                    torch.cuda.memory_allocated() / 1048576,
                    torch.cuda.memory_reserved() / 1048576,
                    torch.cuda.max_memory_allocated() / 1048576,
                    torch.cuda.max_memory_reserved() / 1048576,
                    stats.get("inactive_split_bytes.all.current", 0) / 1048576,
                    stats.get("num_alloc_retries", 0), stats.get("num_ooms", 0), host_text),
                flush=True)
        def _prisma_periodic_memory_probe(stop_event, torch):
            while not stop_event.wait(1.0):
                try:
                    _prisma_memory_snapshot("periodic", torch)
                except BaseException as probe_error:
                    print("Prisma CUDA probe error: {}: {}".format(
                        type(probe_error).__name__, probe_error), flush=True)
        def _prisma_decode_with_memory_probe(latents, *decode_args, **decode_kwargs):
            import torch as _prisma_probe_torch
            if _prisma_probe_torch.cuda.is_available():
                _prisma_probe_torch.cuda.synchronize()
                _prisma_probe_torch.cuda.reset_peak_memory_stats()
                _prisma_probe_state["phase"] = "vae_decode"
                _prisma_memory_snapshot("before VAE decode", _prisma_probe_torch)
            try:
                decoded = original_decode_to_pixels(latents, *decode_args, **decode_kwargs)
                pose = _prisma_active_sampler.get("pose")
                if pose and "detail_boxes" in pose:
                    fixed = (_prisma_active_sampler["rgb"].to(decoded.device) + 0.25) / 127.5 - 1.0
                    alpha = _prisma_detail_mask(pose, *decoded.shape[-2:], 1, decoded.device)
                    decoded = fixed.lerp(decoded.float(), alpha)
                elif pose and "keep_top" in pose:
                    # TrainFlow truncates to uint8, so target the interior of each quantization bin.
                    fixed = (_prisma_active_sampler["rgb"] + 0.25) / 127.5 - 1.0
                    rows = _prisma_probe_torch.arange(decoded.shape[-2], device=decoded.device)
                    weight = ((rows - pose["keep_top"] + 1) / pose["pixel_transition"]).clamp(0, 1)
                    decoded = fixed.lerp(decoded.float(), weight.view(1,1,1,-1,1))
                if _prisma_probe_torch.cuda.is_available():
                    _prisma_probe_torch.cuda.synchronize()
                    _prisma_memory_snapshot("after VAE decode", _prisma_probe_torch)
                return decoded
            except BaseException as error:
                if _prisma_probe_torch.cuda.is_available():
                    try:
                        _prisma_probe_torch.cuda.synchronize()
                    except BaseException:
                        pass
                    _prisma_memory_snapshot(
                        "VAE decode failed ({})".format(type(error).__name__), _prisma_probe_torch)
                raise
            finally:
                _prisma_probe_state["phase"] = "sampling"
        vae.decode_to_pixels = _prisma_decode_with_memory_probe
        vae._prisma_memory_probe = True
        vae._prisma_probe_state = _prisma_probe_state
        vae._prisma_memory_snapshot = _prisma_memory_snapshot
        vae._prisma_periodic_memory_probe = _prisma_periodic_memory_probe
    if vae is not None and getattr(vae, "_prisma_memory_probe", False):
        _prisma_probe_state = vae._prisma_probe_state
        _prisma_memory_snapshot = vae._prisma_memory_snapshot
        _prisma_periodic_memory_probe = vae._prisma_periodic_memory_probe
    network = _prisma_lora_state["network"]
    if network is not None and prompt_dict is not None:
        weight = float(prompt_dict.get("prisma_lora_weight", 1.0))
        network.set_multiplier(weight)
        print(f"Prisma Anima sample LoRA weight: {weight:g}", flush=True)
    import threading as _prisma_threading
    import torch as _prisma_torch
    _prisma_probe_state["phase"] = "sampling"
    _prisma_probe_stop = _prisma_threading.Event()
    _prisma_probe_thread = _prisma_threading.Thread(
        target=_prisma_periodic_memory_probe, args=(_prisma_probe_stop, _prisma_torch), daemon=True)
    _prisma_probe_thread.start()
    try:
        result = _prisma_sample_one(*args, **kwargs)
    finally:
        _prisma_probe_stop.set()
        _prisma_probe_thread.join(timeout=2)
        _prisma_probe_state["phase"] = "sample exit"
        try:
            _prisma_memory_snapshot("sample exit", _prisma_torch)
        except BaseException as probe_error:
            print("Prisma CUDA probe exit error: {}: {}".format(
                type(probe_error).__name__, probe_error), flush=True)
    import gc as _prisma_gc
    _prisma_gc.collect()
    if _prisma_torch.cuda.is_available():
        _prisma_torch.cuda.empty_cache()
    return result
_prisma_sampling._sample_image_inference = _prisma_sample_with_weight
'''
        patch = patch.replace(
            "if SAMPLE_VAE_KEEP_ON_GPU and",
            "if " + repr(blocks_to_swap > 0) + " and",
            1,
        )
        bootstrap = bootstrap.replace(marker, marker + patch, 1)
        if prompts:
            run_marker = '    runpy.run_path(str(train_script), run_name="__main__")'
            run_replacement = '''    import anima_train_network as _prisma_train_module
    from library import train_util as _prisma_train_util
    from library import qwen_image_autoencoder_kl as _prisma_vae_module
    from library import anima_models as _prisma_anima_models
    from library import strategy_base as _prisma_strategy_base
    import torch as _prisma_adapter_torch
    _prisma_llm_adapter_forward = _prisma_anima_models.LLMAdapter.forward
    def _prisma_compact_llm_adapter(self, source_hidden_states, target_input_ids, target_attention_mask=None, source_attention_mask=None):
        def _prefix_length(mask, width):
            if mask is None or mask.ndim != 2 or mask.shape[0] != 1:
                return width
            active = mask[0].to(dtype=_prisma_adapter_torch.bool)
            positions = _prisma_adapter_torch.nonzero(active, as_tuple=False).flatten()
            if positions.numel() == 0:
                return width
            length = int(positions[-1].item()) + 1
            if not bool(active[:length].all().item()):
                return width
            return length
        source_width = source_hidden_states.shape[1]
        target_width = target_input_ids.shape[1]
        source_length = _prefix_length(source_attention_mask, source_width)
        target_length = _prefix_length(target_attention_mask, target_width)
        if source_length == source_width and target_length == target_width:
            return _prisma_llm_adapter_forward(
                self, source_hidden_states, target_input_ids, target_attention_mask, source_attention_mask)
        print(
            f"Prisma adapter: trim masked padding source {source_width}->{source_length}, "
            f"target {target_width}->{target_length}; restore zero padding.", flush=True)
        compact = _prisma_llm_adapter_forward(
            self,
            source_hidden_states[:, :source_length],
            target_input_ids[:, :target_length],
            target_attention_mask[:, :target_length] if target_attention_mask is not None else None,
            source_attention_mask[:, :source_length] if source_attention_mask is not None else None,
        )
        if target_length == target_width:
            return compact
        restored = compact.new_zeros((compact.shape[0], target_width, compact.shape[2]))
        restored[:, :target_length] = compact
        return restored
    _prisma_anima_models.LLMAdapter.forward = _prisma_compact_llm_adapter
    parser = _prisma_train_module.setup_parser()
    args = parser.parse_args()
    _prisma_train_util.verify_command_line_training_args(args)
    args = _prisma_train_util.read_config_from_file(args, parser)
    if args.attn_mode == "sdpa":
        args.attn_mode = "torch"
    trainer = _prisma_train_module.AnimaNetworkTrainer()
    def _prisma_load_cached_models(args, weight_dtype, accelerator):
        trainer.is_swapping_blocks = args.blocks_to_swap is not None and args.blocks_to_swap > 0
        print("Prisma sampling: streaming Qwen directly to {} for prompt encoding.".format(
            accelerator.device), flush=True)
        qwen, _ = load_qwen3_text_encoder_chunked(
            args.qwen3, dtype=weight_dtype, device=accelerator.device)
        qwen.eval()
        vae = _prisma_vae_module.load_vae(
            args.vae, device="cpu", disable_mmap=True,
            spatial_chunk_size=args.vae_chunk_size, disable_cache=args.vae_disable_cache)
        vae.to(weight_dtype)
        vae.enable_tiling(
            tile_sample_min_height=128,
            tile_sample_min_width=128,
            tile_sample_stride_height=64,
            tile_sample_stride_width=64)
        print("Prisma sampling: tiled VAE decoding enabled (128px tiles, 64px stride).", flush=True)
        vae.eval()
        free_bytes, total_bytes = _prisma_adapter_torch.cuda.mem_get_info(accelerator.device)
        print("Prisma Qwen GPU probe: allocated={:.0f}MiB, global_free={:.0f}MiB/{:.0f}MiB.".format(
            _prisma_adapter_torch.cuda.memory_allocated(accelerator.device) / 1048576,
            free_bytes / 1048576, total_bytes / 1048576), flush=True)
        return "anima", [qwen], vae, None
    trainer.load_target_model = _prisma_load_cached_models
    def _prisma_cache_sample_prompts_on_gpu(args, accelerator, unet, vae, text_encoders, dataset, weight_dtype):
        if not text_encoders or text_encoders[0] is None:
            raise RuntimeError("Qwen was not loaded; refusing to create prompt embeddings.")
        qwen = text_encoders[0]
        tokenize_strategy = _prisma_strategy_base.TokenizeStrategy.get_strategy()
        text_encoding_strategy = _prisma_strategy_base.TextEncodingStrategy.get_strategy()
        cached = {}
        prompt_data = _prisma_train_util.load_prompts(args.sample_prompts)
        texts = list(dict.fromkeys(
            text for item in prompt_data
            for text in (item.get("prompt", ""), item.get("negative_prompt", ""))
        ))
        with _prisma_adapter_torch.inference_mode(), accelerator.autocast():
            for index, text in enumerate(texts, 1):
                tokens = tokenize_strategy.tokenize(text)
                outputs = text_encoding_strategy.encode_tokens(
                    tokenize_strategy, [qwen], tokens)
                if any(not _prisma_adapter_torch.isfinite(value).all().item()
                       for value in outputs if value.dtype.is_floating_point):
                    raise RuntimeError("Qwen produced non-finite prompt embeddings.")
                cached[text] = tuple(value.detach().cpu() for value in outputs)
                print("Prisma Qwen GPU encoding: {}/{} prompts cached.".format(
                    index, len(texts)), flush=True)
                del tokens, outputs
        _prisma_adapter_torch.cuda.synchronize(accelerator.device)
        free_bytes, total_bytes = _prisma_adapter_torch.cuda.mem_get_info(accelerator.device)
        print("Prisma Qwen GPU probe after prompt encoding: allocated={:.0f}MiB, global_free={:.0f}MiB/{:.0f}MiB.".format(
            _prisma_adapter_torch.cuda.memory_allocated(accelerator.device) / 1048576,
            free_bytes / 1048576, total_bytes / 1048576), flush=True)
        trainer.sample_prompts_te_outputs = cached
        text_encoders[0] = None
        del qwen
        import gc as _prisma_cache_gc
        _prisma_cache_gc.collect()
        _prisma_adapter_torch.cuda.empty_cache()
        print("Prisma Qwen GPU encoder released before full-GPU DiT load.", flush=True)
    trainer.cache_text_encoder_outputs_if_needed = _prisma_cache_sample_prompts_on_gpu
    class _PrismaSamplingComplete(Exception):
        pass
    _prisma_original_sample_images = trainer.sample_images
    def _prisma_sample_once_then_stop(*sample_args, **sample_kwargs):
        _prisma_original_sample_images(*sample_args, **sample_kwargs)
        global_step = sample_args[3] if len(sample_args) > 3 else sample_kwargs.get("global_step")
        if args.sample_at_first and global_step == 0:
            raise _PrismaSamplingComplete()
    trainer.sample_images = _prisma_sample_once_then_stop
    try:
        trainer.train(args)
    except _PrismaSamplingComplete:
        print("Prisma sample-only job: initial images are complete; skipped the training step.", flush=True)'''
            if run_marker not in bootstrap:
                raise ValueError("TrainFlow 的采样启动入口与记录版本不匹配。")
            bootstrap = bootstrap.replace(run_marker, run_replacement, 1)
        copied_bootstrap.write_text(bootstrap, encoding="utf-8")

        job.phase(f"Anima TrainFlow 采样 · {len(weights)} 档权重 · RTX 2060")
        lora_identity = images.identity(lora_path) if lora_path is not None else None
        trainer_identity = images.identity(trainer_root / "training" / "sd-scripts" / "anima_train_network.py")
        inputs = {
            "source_training_job": source_record["id"],
            "base_model": model_record,
            "model_paths": {key: str(path) for key, path in model_paths.items()},
            "lora": {"id": lora_id or None, "label": lora_label,
                     "loader": "safetensors.torch.load(bytes)" if lora_path and lora_path.suffix.lower() == ".safetensors" else None,
                     "file": lora_identity, "source_training_job": lora_id.split(":", 1)[0] if ":" in lora_id else None},
            "trainer": {"repository": env_info.get("trainer", {}).get("repository"),
                        "revision": env_info.get("trainer", {}).get("revision"),
                        "python": env_info.get("python", {}).get("version"),
                        "python_executable": str(python),
                        "packages_path": env_info.get("python", {}).get("site_packages"),
                        "torch": env_info.get("packages", {}).get("torch"),
                        "cuda_runtime": env_info.get("hardware", {}).get("cuda_runtime"),
                        "gpu": env_info.get("hardware", {}).get("gpu"),
                        "sampler_source": trainer_identity},
            "generation": {"prompt": prompt, "negative": negative, "width": width, "height": height,
                           "steps": steps, "guidance": cfg, "sampler": sampler,
                           "er_sde_max_stage": 3 if sampler == "er_sde" else None,
                           "flow_shift": flow_shift, "seed": seed,
                           **({"refinement": refinement} if refinement else {}),
                           **({("reference_attention" if attention_ref else "reference_panel" if reference_width else "pose"): pose} if pose else {}),
                           "weights": [float(weight) for weight in weights]},
            "sampling_files": {"training_config": images.identity(training_config),
                               "dataset_config": images.identity(dataset_config),
                               "prompt_file": images.identity(prompt_file),
                               "bootstrap": images.identity(copied_bootstrap),
                               "workflow": images.identity(Path(__file__))},
        }
        images.record_inputs(job, inputs, original)
        job.update(trainer={"repository": inputs["trainer"]["repository"],
                            "revision": inputs["trainer"]["revision"],
                            "launch_route": ("Windows CUDA sampling with GPU Qwen prompt encoding and full-GPU DiT"
                                             if blocks_to_swap == 0 else
                                             f"Windows CUDA sampling with GPU Qwen prompt encoding and {28 - blocks_to_swap} GPU-resident DiT blocks"),
                            "bootstrap": copied_bootstrap.name,
                            "source_training_job": source_record["id"]},
                   runtime={"hardware": env_info.get("hardware"),
                            "torch": env_info.get("packages", {}).get("torch"),
                            "weights": [float(weight) for weight in weights],
                            "qwen_mode": "Qwen streamed directly to CUDA for prompt encoding; embeddings moved to CPU; encoder released before DiT sampling",
                            "qwen_prompt_encoder_device": "cuda:0",
                            "qwen_prompt_embeddings_device": "cpu",
                            "qwen_encoder_released_before_dit_load": True,
                            "vae_kept_on_gpu_between_samples": blocks_to_swap > 0,
                            "sample_prompt_count": len({text for item in prompts
                                                         for text in (item["prompt"], item.get("negative_prompt", ""))}),
                            "negative_prompt_encoded": bool(negative and cfg > 1.0),
                            "cfg_mode": "negative_prompt" if negative and cfg > 1.0 else "unconditional",
                            "sampler": sampler,
                            "sampler_implementation": ("ER-SDE stage-3 port adapted from denoised prediction to TrainFlow rectified-flow velocity"
                                                       if sampler == "er_sde" else "TrainFlow rectified-flow Euler"),
                            "er_sde_max_stage": 3 if sampler == "er_sde" else None,
                            "adapter_masked_padding_trim": True,
                            "flow_shift": flow_shift,
                            "host_commit_free_mib_at_start": commit_free,
                            "async_dit_block_swap": blocks_to_swap > 0,
                            "blocks_to_swap": blocks_to_swap,
                            "vae_chunk_size": SAMPLE_VAE_CHUNK_SIZE,
                            "vae_disable_cache": SAMPLE_VAE_DISABLE_CACHE,
                            "vae_tiled_decode": True,
                            "vae_tile_size": SAMPLE_VAE_TILE_SIZE,
                            "vae_tile_stride": SAMPLE_VAE_TILE_STRIDE,
                            "cuda_probe_interval_seconds": 1,
                            "cuda_probe_host_memory": True,
                            "cuda_probe_allocator_stats": True})
        command = [str(python), str(copied_bootstrap), "--config_file", str(training_config),
                   "--dataset_config", str(dataset_config)]
        job.update(command=command)
        env = {"CUDA_VISIBLE_DEVICES": "0", "ACCELERATE_USE_CPU": "False",
               "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True", "PYTHONFAULTHANDLER": "1",
               "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "OMP_NUM_THREADS": "1",
               "MKL_NUM_THREADS": "1"}
        if pose_path:
            env["PRISMA_POSE_SOURCE"] = str(pose_path)
        if second_path:
            env["PRISMA_SECOND_REFERENCE"] = str(second_path)
        run_error: BaseException | None = None
        try:
            job.run(command, cwd=trainer_root, env=env)
        except BaseException as error:
            run_error = error
        finally:
            produced = sorted((output_dir / "sample").glob("*.png")) if (output_dir / "sample").is_dir() else []
            registered = []
            for index, source in enumerate(produced):
                if pose and "detail_boxes" in pose:
                    from PIL import ImageChops
                    with Image.open(source) as result, Image.open(pose_path) as reference:
                        if result.size != (width, height) or result.mode != "RGB":
                            raise ValueError("局部细化输出格式异常。")
                        diff = ImageChops.difference(result, reference)
                        for x0, y0, w, h in pose["detail_boxes"]:
                            diff.paste((0, 0, 0), (x0, y0, x0+w, y0+h))
                        if diff.getbbox():
                            raise ValueError("局部细化区域以外的像素发生变化。")
                elif pose and "keep_top" in pose:
                    with Image.open(source) as result, Image.open(pose_path) as reference:
                        box = (0, 0, width, pose["keep_top"])
                        if result.size != (width, height) or result.crop(box).tobytes() != reference.crop(box).tobytes():
                            raise ValueError("换姿保留区域像素校验失败。")
                if refinement or reference_width or attention_ref:
                    with Image.open(source) as result:
                        if result.size != (output_width, output_height):
                            raise ValueError(f"Anima 输出尺寸异常：{result.size}")
                weight = float(weights[index]) if index < len(weights) else None
                name = f"anima-lora-{weight:.2f}-seed-{seed}.png" if weight is not None else source.name
                destination = output_images / name
                shutil.copy2(source, destination)
                pixel_std = _sample_image_variation(destination)
                registered.append({"name": name,
                                   "label": f"{lora_label} · LoRA {weight:g}" if weight is not None else lora_label,
                                   "weight": weight, "seed": seed, "pixel_std": round(pixel_std, 4),
                                   "sha256": images.identity(destination)["sha256"]})
            if registered:
                job.update(images=registered,
                           note=f"Anima Base · {len(registered)} 张 · {output_width}×{output_height} · seed {seed}")
            if output_dir.exists():
                shutil.rmtree(output_dir)
        if run_error is not None:
            raise run_error
        if len(produced) != len(weights):
            raise ValueError(f"TrainFlow 只返回了 {len(produced)}/{len(weights)} 张采样图；请查看任务日志。")
        low_variation = [
            image["name"] for image in registered if image["pixel_std"] < 5.0
        ]
        if low_variation:
            raise ValueError(
                "采样图疑似空白或近乎纯色，未通过图像有效性检查："
                + ", ".join(low_variation)
            )

    return work
