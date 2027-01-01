"""Opt-in listening tests and single-speaker data preparation. Never packaged by edition web."""
import base64
import hashlib
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path

from .palette import css_vars
from .scenario import read_mapping
from .transfer import member
from .workspace import child


def _ffmpeg(path, *args):
    if path.suffix.lower() not in {'.wav', '.flac', '.ogg', '.mp3', '.opus'}:
        raise ValueError(f'unsupported audio: {path.name}')
    proc = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-protocol_whitelist', 'file',
                           '-i', str(path), '-map', '0:a:0', '-vn', *args],
                          capture_output=True, timeout=90)
    if proc.returncode:
        raise ValueError(f'cannot decode {path.name}: {proc.stderr.decode("utf8","replace")[-200:]}')
    return proc


def _encode(path):
    # Use a static gain, preserving breathing and dynamics within the performance.
    report = _ffmpeg(path, '-af', 'loudnorm=I=-18:TP=-2:LRA=10:print_format=json', '-f', 'null', '-')
    text = report.stderr.decode('utf8', 'replace')
    levels, _ = json.JSONDecoder().raw_decode(text[text.rindex('{'):])
    loudness, peak = float(levels['input_i']), float(levels['input_tp'])
    if not all(map(math.isfinite, [loudness, peak])):
        raise ValueError(f'cannot measure loudness: {path.name}')
    gain = min(-18-loudness, -2-peak)
    stream = _ffmpeg(path, '-map_metadata', '-1', '-af', f'volume={gain}dB', '-ac', '1', '-ar', '48000',
                     '-c:a', 'libmp3lame', '-b:a', '160k', '-f', 'mp3', 'pipe:1')
    return dict(audio='data:audio/mpeg;base64,'+base64.b64encode(stream.stdout).decode(),
                lufs=round(loudness+gain, 1), gain=round(gain, 2),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', 'utf8')


def _listen(work, config, source, step, out):
    from .edition import compile_edition
    doc, title, report, _, files = compile_edition(work, config['edition'], step)
    rows = report['timeline']
    meta = doc.get('player', {}).get('lines', {})
    methods = config['methods']
    if (not isinstance(methods, dict) or not 2 <= len(methods) <= 8
            or not all(k.strip() and isinstance(v, str) and v.strip() for k, v in methods.items())):
        raise ValueError('expected 2 to 8 named methods')
    tests = config['tests']
    if not isinstance(tests, dict) or not tests:
        raise ValueError('expected tests by line ID')
    lookup = {r['id']: i for i, r in enumerate(rows)}
    def spoken(key):
        if key not in lookup:
            raise ValueError(f'unknown line: {key}')
        row = rows[lookup[key]]
        if not row['speaker'] or row['direction'] == 'thought' or meta.get(key, {}).get('thought'):
            raise ValueError(f'expected spoken dialogue: {key}')
        return row
    reference = None
    if ref := config.get('reference'):
        if ref in tests:
            raise ValueError('reference cannot be in listening test')
        row = spoken(ref)
        if not row['voice']:
            raise ValueError('reference has no voice')
        reference = _encode(files[row['files'][row['voice']]])
        reference.update(id=ref, text=meta.get(ref, {}).get('alternate') or row['text'])
    samples, tracks = [], {}
    for key, choices in tests.items():
        row = spoken(key)
        if not isinstance(choices, dict) or choices.keys() != methods.keys():
            raise ValueError(f'{key}: provide one recording per method')
        variants = []
        for label, name in choices.items():
            if name == '@edition':
                if not row['voice']:
                    raise ValueError(f'{key}: missing baseline')
                path = files[row['files'][row['voice']]]
            else:
                path = source(name)
            take = _encode(path)
            if reference and take['sha256'] == reference['sha256']:
                raise ValueError(f'{key}: reference recording cannot be a candidate')
            variants.append(dict(method=label, **take))
        if len({v['sha256'] for v in variants}) != len(variants):
            raise ValueError(f'{key}: duplicate take')
        track = row['music']
        if isinstance(track, dict):
            track = track['file']
        if track:
            track = row['files'][track]
            if track not in tracks:
                from .web import TYPES
                f = files[track]
                tracks[track] = 'data:'+TYPES[f.suffix.lower()]+';base64,'+base64.b64encode(f.read_bytes()).decode()
        i = lookup[key]
        samples.append(dict(id=key, speaker=row['speaker'], text=row['text'], scene=row['scene'],
                            before=rows[i-1]['text'] if i and rows[i-1]['scene']==row['scene'] else '',
                            alternate=meta.get(key, {}).get('alternate', ''), track=track, variants=variants))
    payload = dict(title=title, project=work.project['id'], methods=methods, samples=samples,
                   tracks=tracks, reference=reference)
    view = Path(__file__).with_name('voice_lab.html').read_text('utf8').replace('/*palette.css*/', css_vars(doc))
    (out/'index.html').write_text(view.replace('__DATA__', json.dumps(
        payload, ensure_ascii=False, allow_nan=False).replace('<',r'\u003c')), 'utf8')
    return dict(lines=len(samples), recordings=len(samples)*len(methods))


def _corpus(config, source, out):
    """Explicitly selected recordings only. Separate reference and held-out text."""
    if config.get('training_allowed') is not True:
        raise ValueError('training_allowed must be explicitly true for a cleared dataset')
    speaker = config['speaker']
    if not isinstance(speaker, str) or not speaker.strip():
        raise ValueError('expected a speaker name')
    groups = {'train': [], 'eval': [], 'reference': []}
    manifest, ids, hashes, texts = [], set(), set(), {}
    (out/'audio').mkdir()
    for n, r in enumerate(config['records']):
        ident, split, text = r['id'], r['split'], r['text'].strip()
        if (not isinstance(ident, str) or not ident.strip() or ident in ids or not text or
                r['speaker'] != speaker or split not in groups):
            raise ValueError(f'invalid single-speaker record: {ident}')
        ids.add(ident)
        cleaned = ''.join(c for c in text.casefold() if c.isalnum())
        if not cleaned or texts.setdefault(cleaned, split) != split:
            raise ValueError(f'text crosses splits or is blank: {ident}')
        filename = f'audio/{n:05d}.wav'
        path = source(r['file'])
        _ffmpeg(path, '-map_metadata', '-1', '-t', '31', '-ac', '1', '-ar', '24000',
                '-c:a', 'pcm_s16le', '-f', 'wav', str(out/filename))
        with wave.open(str(out/filename)) as wav:
            seconds = wav.getnframes()/24000
            pcm = wav.readframes(wav.getnframes())
        digest = hashlib.sha256(pcm).hexdigest()
        peak = max(map(abs, memoryview(pcm).cast('h')), default=0)
        if digest in hashes or not .5 <= seconds <= 30 or peak < 128 or peak >= 32767:
            raise ValueError(f'duplicate, duration, silence or overload: {ident}')
        hashes.add(digest)
        sample = dict(audio=filename, text=text)
        groups[split].append(sample)
        manifest.append(dict(**sample, id=ident, split=split, seconds=round(seconds,3), pcm_sha256=digest))
    if len(groups['reference']) != 1 or not groups['train'] or not groups['eval']:
        raise ValueError('need one reference, train and eval recordings')
    for split in ('train','eval'):
        with (out/f'{split}_raw.jsonl').open('w', encoding='utf8') as f:
            for record in groups[split]:
                print(json.dumps(dict(**record, ref_audio=groups['reference'][0]['audio']),ensure_ascii=False),file=f)
    _write_json(out/'manifest.json', dict(version=1, speaker=speaker, records=manifest))
    return dict(lines=len(manifest), train=len(groups['train']), eval=len(groups['eval']))


def build_lab(work, target, spec, run_id):
    ident = run_id or work.start()['id']
    try:
        with work.step(ident, 'edition', {}, {'target':target}) as step:
            def source(name):
                path = member(work.root, name)
                step['inputs'][name] = work.input(path)
                return path
            config = read_mapping(source(spec))
            if config.get('version') != 1:
                raise ValueError('expected v1 voice spec')
            bucket = child(work.folder(ident), 'candidates')
            output = child(bucket, 'edition-'+target)
            if output.exists():
                raise ValueError(f'output already exists: {output}')
            with tempfile.TemporaryDirectory(dir=bucket) as folder:
                temp = Path(folder)/'result'
                temp.mkdir()
                try:
                    result = (_listen(work, config, source, step, temp) if target == 'voices'
                              else _corpus(config, source, temp))
                except (KeyError, AttributeError, TypeError) as e:
                    raise ValueError(f'invalid {target} spec: {e}') from e
                temp.rename(output)
            step['output'] = output.relative_to(work.root).as_posix()
            result.update(run_id=ident, output=str(output))
    except BaseException:
        if not run_id:
            work.finish(ident, failed=True)
        raise
    if not run_id:
        work.finish(ident)
    return result
