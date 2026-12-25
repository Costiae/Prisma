"""Standalone Qwen3-TTS Base renderer. Run in the model environment, not in Studio."""
import argparse
import hashlib
import json
import re
import time
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan', type=Path)
    p.add_argument('model', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--device', choices=('cuda', 'cpu'), default='cuda')
    p.add_argument('--mode', choices=('icl', 'speaker', 'both'), default='both')
    p.add_argument('--cpu-decode', action='store_true', help='offload the codec after reference extraction')
    args = p.parse_args()
    import torch
    import numpy as np
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel
    plan = json.loads(args.plan.read_text('utf-8-sig'))
    ref = Path(plan['ref'])
    audio, sr = sf.read(ref, dtype='float32')
    if audio.ndim != 1 or sr != 24000 or not plan['ref_text'].strip():
        raise ValueError('Expected mono 24 kHz reference with transcript')
    ids = set()
    for row in plan['lines']:
        ident = row['id']
        if (not re.fullmatch(r'[\w-]+', ident) or ident.casefold() in ids
                or ident == plan['reference_id'] or not row['text'].strip()):
            raise ValueError(f'Invalid, duplicate or reference line: {ident}')
        ids.add(ident.casefold())
    args.output.mkdir(parents=True, exist_ok=False)
    use_cuda = args.device == 'cuda'
    model = Qwen3TTSModel.from_pretrained(
        str(args.model.resolve(strict=True)), local_files_only=True,
        dtype=torch.bfloat16 if use_cuda and torch.cuda.is_bf16_supported(including_emulation=False) else torch.float32,
        device_map=args.device, attn_implementation='sdpa')
    prompts = {}
    for mode in (['icl', 'speaker'] if args.mode == 'both' else [args.mode]):
        prompts[mode] = model.create_voice_clone_prompt(
            ref_audio=(audio, sr), ref_text=plan['ref_text'] if mode == 'icl' else None,
            x_vector_only_mode=mode == 'speaker')
        (args.output / mode).mkdir()
    if use_cuda and args.cpu_decode:
        codec = model.model.speech_tokenizer
        codec.model.to(device='cpu', dtype=torch.float32)
        codec.device = torch.device('cpu')
        torch.set_num_threads(min(4, torch.get_num_threads()))
        torch.cuda.empty_cache()
    print('Loaded', args.model.name, torch.__version__, flush=True)
    for row in plan['lines']:
        for mode, prompt in prompts.items():
            start = time.perf_counter()
            torch.manual_seed(row['seed'])
            if use_cuda:
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
            opts = dict(max_new_tokens=min(384, max(100, 6*len(row['text']))), temperature=.8)
            waves, rate = model.generate_voice_clone(
                text=row['text'], language=plan['language'], voice_clone_prompt=prompt, **opts)
            wav = waves[0]
            if not np.isfinite(wav).all() or len(wav) < rate * .25 or np.max(np.abs(wav)) < .005:
                raise ValueError(f"Invalid waveform {mode}: {row['id']}")
            dest = args.output / mode / (row['id']+'.wav')
            sf.write(dest, wav, rate, subtype='FLOAT')
            metrics = dict(**row, mode=mode, cpu_decode=args.cpu_decode, elapsed=round(time.perf_counter()-start, 3),
                           duration=round(len(wav)/rate, 3), options=opts,
                           peak_mb=round(torch.cuda.max_memory_allocated()/1e6) if use_cuda else None,
                           sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
            with (args.output/'renders.jsonl').open('a', encoding='utf8') as out:
                print(json.dumps(metrics, ensure_ascii=False), file=out)
            print(row['id'], mode, metrics['duration'], metrics['elapsed'], metrics['peak_mb'], flush=True)


if __name__ == '__main__':
    main()
