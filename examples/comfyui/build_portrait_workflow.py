"""Create a ComfyUI API graph from a reviewed Prisma portrait prompt plan."""

import argparse
import json
from pathlib import Path
import re


TEMPLATE = Path(__file__).with_name('portrait-r5-144-api.json')


def read_prompt(path: Path, label: str, *, required: bool) -> str:
    value = path.read_text(encoding='utf-8-sig').strip()
    if required and not value:
        raise ValueError(f'{label} cannot be empty')
    if len(value) > 4000:
        raise ValueError(f'{label} exceeds 4,000 characters')
    if re.search(r'<\s*lora\s*[:>]', value, re.IGNORECASE):
        raise ValueError(f'{label} must not contain a LoRA tag; the graph selects the LoRA node')
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--positive-style-file', required=True, type=Path,
                        help='UTF-8 file with model-tuning positive prompt')
    parser.add_argument('--positive-image-file', required=True, type=Path,
                        help='UTF-8 file with image-specific positive requirements')
    parser.add_argument('--negative-style-file', required=True, type=Path,
                        help='UTF-8 file with model-tuning negative prompt')
    parser.add_argument('--negative-image-file', required=False, type=Path,
                        help='Optional UTF-8 file with image-specific negative constraints')
    parser.add_argument('--seed', type=int, default=314202)
    parser.add_argument('--count', type=int, default=1)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()

    if not 0 <= args.seed <= 2_147_483_647:
        parser.error('--seed must be between 0 and 2,147,483,647')
    if not 1 <= args.count <= 4:
        parser.error('--count must be between 1 and 4')

    graph = json.loads(TEMPLATE.read_text(encoding='utf-8'))
    graph['9']['inputs']['value'] = read_prompt(args.positive_style_file, 'positive model-tuning prompt', required=True)
    graph['10']['inputs']['value'] = read_prompt(args.positive_image_file, 'positive image requirements', required=True)
    graph['12']['inputs']['value'] = read_prompt(args.negative_style_file, 'negative model-tuning prompt', required=False)
    if args.negative_image_file is not None:
        graph['13']['inputs']['value'] = read_prompt(args.negative_image_file, 'negative image-specific constraints', required=False)
    graph['5']['inputs']['batch_size'] = args.count
    graph['6']['inputs']['seed'] = args.seed

    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + '.part')
    temporary.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(output)
    print(output)


if __name__ == '__main__':
    main()
