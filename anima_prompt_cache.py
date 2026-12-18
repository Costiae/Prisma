"""Encode Anima prompts on CPU for Windows low-VRAM sampling."""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import sys
from pathlib import Path

import numpy as np
import torch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", action="append", required=True)
    parser.add_argument("--qwen3-max-length", type=int, default=128)
    parser.add_argument("--t5-max-length", type=int, default=512)
    parser.add_argument("--t5-tokenizer-path", default="")
    args = parser.parse_args()

    sys.argv = [str(args.bootstrap), "--validate-only"]
    print("Prisma prompt cache: bootstrapping Qwen on CPU.", flush=True)
    loaded = runpy.run_path(str(args.bootstrap), run_name="__main__")
    print("Prisma prompt cache: Qwen is ready.", flush=True)
    # Float32 avoids non-finite Qwen states on longer CFG prompts on CPU.
    model = loaded["model"].to(dtype=torch.float32).eval()
    qwen_tokenizer = loaded["tokenizer"]
    sys.path.insert(0, str(loaded["TRAIN_DIR"]))

    from library import anima_utils
    from library.strategy_anima import AnimaTextEncodingStrategy, AnimaTokenizeStrategy

    print("Prisma prompt cache: loading T5 tokenizer.", flush=True)
    t5_tokenizer = anima_utils.load_t5_tokenizer(args.t5_tokenizer_path or None)
    tokenize_strategy = AnimaTokenizeStrategy(
        qwen3_tokenizer=qwen_tokenizer,
        t5_tokenizer=t5_tokenizer,
        qwen3_max_length=args.qwen3_max_length,
        t5_max_length=args.t5_max_length,
    )
    encoding = AnimaTextEncodingStrategy()

    def array_at_zero(tensor: torch.Tensor) -> np.ndarray:
        value = tensor.detach().cpu().numpy()
        return value[0] if value.ndim > 0 and value.shape[0] == 1 else value

    args.output_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for index, prompt in enumerate(dict.fromkeys(args.prompt), start=1):
        print(f"Prisma prompt cache: encoding text {index} of {len(set(args.prompt))}.", flush=True)
        tokens = tokenize_strategy.tokenize(prompt)
        with torch.inference_mode():
            outputs = encoding.encode_tokens(tokenize_strategy, [model], tokens)

        if not bool(torch.isfinite(outputs[0]).all().item()):
            raise ValueError(f"Qwen produced non-finite prompt embeddings for: {prompt[:120]}")
        prompt_embeds = outputs[0].to(dtype=torch.float16)
        if not bool(torch.isfinite(prompt_embeds).all().item()):
            raise ValueError(f"Qwen prompt embeddings overflowed the cache dtype for: {prompt[:120]}")

        path = args.output_dir / f"prompt-{hashlib.sha256(prompt.encode('utf-8')).hexdigest()[:16]}_anima_te.npz"
        np.savez(
            path,
            prompt_embeds=array_at_zero(prompt_embeds),
            attn_mask=array_at_zero(outputs[1]),
            t5_input_ids=array_at_zero(outputs[2]).astype(np.int32),
            t5_attn_mask=array_at_zero(outputs[3]).astype(np.int32),
        )
        paths[prompt] = str(path)
        print(f"Prisma prompt embedding saved: {path}", flush=True)
        print(f"prompt_embeds={tuple(outputs[0].shape)}, dtype={outputs[0].dtype}", flush=True)
        del tokens, outputs

    print(json.dumps(paths, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
