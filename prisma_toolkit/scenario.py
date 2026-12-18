"""Parse and anchor Scenario documents and stage directions."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

CHAPTER = re.compile(r"#\s+(.+)")
RAW_SCENE = re.compile(r"[ \t\u3000]{2,}[0-9０-９]+[ \t\u3000]*")
SCENE_MARKERS = {"---", "◇◇◇"}
VIEWPOINT = re.compile(r"\$\[[^\[\]]+\]")
NAME = r"[\w·・？-]+"
DIALOGUE = re.compile(rf"(?P<name>{NAME})(?:\s*(?:（[^（）]*）|\([^()]*\)))?\s*[：:]\s*(?P<text>\S.*)")
RAW_QUOTE = re.compile(r"「[^「」]*(?:「[^「」]*」[^「」]*)*」")
UNKNOWN = "？"
LINE_MARKER = "<!-- prisma:line"
IDENTIFIER = r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}"
LINE_ID = re.compile(rf"<!-- prisma:line ({IDENTIFIER}) -->")
CHAPTER_ID = re.compile(r"[1-9][0-9]*")
LINE_CUES = "by_line_id"
SCENARIO_VERSION = 1


@dataclass
class Line:
    text: str
    source: int | None
    speaker: str | None = None
    id: str | None = None
    source_kind: str | None = None
    viewpoint: str | None = None
    direction: str | None = None


@dataclass
class Scene:
    chapter: str
    id: str
    lines: list[Line] = field(default_factory=list)


def draft_scenario(raw: str, speakers: dict, from_heading: str | None, *, previous=None) -> tuple[dict, list[int]]:
    """Use raw line numbers for speaker assignments, including after skipping a preface."""
    scenes = []
    chapter = scene_number = 1
    scene = Scene("正文", "1:1")
    heading_seen = False
    pending = []
    used = set()
    active = from_heading is None
    quote = []
    viewpoint = None
    checksum = hashlib.sha256(raw.encode()).hexdigest()[:16]

    def add_paragraph(number: int, line: str) -> None:
        speaker = None
        if RAW_QUOTE.fullmatch(line) and line[1:-1].strip():
            speaker = speakers.get(str(number), UNKNOWN)
            used.add(str(number))
            if speaker is not None:
                if not isinstance(speaker, str) or not re.fullmatch(NAME, speaker):
                    raise ValueError(f"raw line {number}: invalid speaker name")
                if speaker == UNKNOWN:
                    pending.append(number)
                line = line[1:-1]
        scene.lines.append(Line(line, number, speaker, f"line-{checksum}-{number}",
                                source_kind="raw", viewpoint=viewpoint))

    for number, raw_line in enumerate(raw.splitlines(), 1):
        line = raw_line.strip()
        if not active:
            if line != from_heading:
                continue
            active = True

        scene_break = line in SCENE_MARKERS or RAW_SCENE.fullmatch(raw_line) is not None
        if quote:
            if line and not line.startswith("「") and not CHAPTER.fullmatch(line) and not scene_break:
                quote.append((number, line))
                combined = "\n".join(part for _, part in quote)
                if combined.count("「") > combined.count("」"):
                    continue
                add_paragraph(quote[0][0], combined)
                quote.clear()
                continue
            for start, part in quote:
                add_paragraph(start, part)
            quote.clear()

        if not line:
            continue
        if match := CHAPTER.fullmatch(line):
            if scene.lines:
                scenes.append(scene)
            if heading_seen or scene.lines or scene_number > 1:
                chapter += 1
            heading_seen = True
            scene_number = 1
            scene = Scene(match[1], f"{chapter}:1")
        elif scene_break:
            if scene.lines:
                scenes.append(scene)
                scene_number += 1
                scene = Scene(scene.chapter, f"{chapter}:{scene_number}")
        elif VIEWPOINT.fullmatch(line):
            viewpoint = line[2:-1]
        elif line.startswith("「") and line.count("「") > line.count("」"):
            quote.append((number, line))
        else:
            add_paragraph(number, line)

    for number, part in quote:
        add_paragraph(number, part)
    if not active:
        raise ValueError(f"raw heading not found: {from_heading}")
    if unused := speakers.keys() - used:
        raise ValueError(f"speaker assignments do not match quoted dialogue on raw lines: {', '.join(sorted(unused))}")
    if scene.lines:
        scenes.append(scene)
    if not scenes:
        raise ValueError("raw text contains no playable text")
    if previous is not None:
        _reuse_lines(scenes, parse_scenario(previous, allow_unresolved=True), speakers)
        pending = [line.source for scene in scenes for line in scene.lines if line.speaker == UNKNOWN]
    return scenario_document(scenes), pending


def _reuse_lines(scenes, previous, speakers):
    """Keep anchors for exact matches. Never guess across scenes or ambiguous repetitions."""
    prior = {(scene.id, scene.chapter): scene.lines for scene in previous}
    ids = set()
    for scene in scenes:
        old = prior.get((scene.id, scene.chapter), [])
        texts = [line.text for line in scene.lines]
        if texts == [line.text for line in old]:
            pairs = zip(scene.lines, old)
        else:
            counts = Counter(texts)
            old_counts = Counter(line.text for line in old)
            unique = {line.text: line for line in old if old_counts[line.text] == counts[line.text] == 1}
            pairs = ((line, unique[line.text]) for line in scene.lines if line.text in unique)
        for line, match in pairs:
            line.id = match.id
            if line.speaker == UNKNOWN and str(line.source) not in speakers and match.speaker:
                line.speaker = match.speaker
        for line in scene.lines:
            if line.id in ids:
                raise ValueError(f"line ID collision while reusing previous Scenario: {line.id}")
            ids.add(line.id)


def read_legacy_scenario(source: str) -> list[Scene]:
    scenes = []
    chapter = 1
    scene = Scene("正文", "1:1")
    scene_number = 1
    heading_seen = False
    continuation = None
    pending_id = None
    line_ids = set()
    viewpoint = None

    for number, raw_line in enumerate(source.splitlines(), 1):
        line = raw_line.strip()
        if pending_id and (
            not line or line.startswith(LINE_MARKER) or line == "---"
            or CHAPTER.fullmatch(line) or VIEWPOINT.fullmatch(line)
        ):
            raise ValueError(f"Scenario line {number - 1}: line ID must immediately precede a text item")
        if not line:
            continuation = None
            continue
        if continuation is not None and raw_line.startswith("  "):
            continuation.text += "\n" + line
            continue
        continuation = None
        if line.startswith(LINE_MARKER):
            match = LINE_ID.fullmatch(line)
            if not match:
                raise ValueError(f"Scenario line {number}: malformed line ID")
            pending_id = match[1]
            if pending_id in line_ids:
                raise ValueError(f"Scenario line {number}: duplicate line ID {pending_id}")
            line_ids.add(pending_id)
        elif match := CHAPTER.fullmatch(line):
            if scene.lines:
                scenes.append(scene)
            if heading_seen or scene.lines or scene_number > 1:
                chapter += 1
            heading_seen = True
            scene_number = 1
            scene = Scene(match[1], f"{chapter}:1")
        elif line == "---":
            if not scene.lines:
                raise ValueError(f"Scenario line {number}: empty scene before separator")
            scenes.append(scene)
            scene_number += 1
            scene = Scene(scene.chapter, f"{chapter}:{scene_number}")
        elif VIEWPOINT.fullmatch(line):
            viewpoint = line[2:-1]
        elif match := DIALOGUE.fullmatch(line):
            end_of_speaker = line[match.end("name"):match.start("text")].rstrip()
            direction = end_of_speaker[:-1].strip() if end_of_speaker else ""
            continuation = Line(match["text"], number, match["name"], pending_id,
                                direction=direction[1:-1] if direction else None)
        else:
            if line.startswith("\\"):
                escaped = line[1:]
                if escaped.startswith(("\\", LINE_MARKER)) or escaped == "---" or any(
                    rule.fullmatch(escaped) for rule in (CHAPTER, VIEWPOINT, DIALOGUE)
                ):
                    line = escaped
            continuation = Line(line, number, id=pending_id)
        if continuation is not None:
            continuation.source_kind = "legacy"
            continuation.viewpoint = viewpoint
            scene.lines.append(continuation)
            pending_id = None

    if pending_id:
        raise ValueError(f"Scenario line {number}: line ID must immediately precede a text item")
    if scene.lines:
        scenes.append(scene)
    if not scenes:
        raise ValueError("Scenario contains no playable text")
    return scenes


def read_json_scenario(document: dict) -> list[Scene]:
    if type(document.get("version")) is not int or document["version"] != SCENARIO_VERSION:
        raise ValueError("Scenario JSON version must be 1")
    chapters = document.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("Scenario JSON must contain chapters")
    scenes = []
    chapter_ids, scene_ids = set(), set()
    for chapter in chapters:
        if not isinstance(chapter, dict):
            raise ValueError("Scenario chapter must be an object")
        ident, title, chapters_scenes = chapter.get("id"), chapter.get("title"), chapter.get("scenes")
        if (not isinstance(ident, str) or not CHAPTER_ID.fullmatch(ident) or ident in chapter_ids
                or not isinstance(title, str) or not title.strip()
                or not isinstance(chapters_scenes, list) or not chapters_scenes):
            raise ValueError("Scenario chapter needs a unique numeric id, title and scenes")
        chapter_ids.add(ident)
        for item in chapters_scenes:
            if not isinstance(item, dict):
                raise ValueError("Scenario scene must be an object")
            scene_id, lines = item.get("id"), item.get("lines")
            if (not isinstance(scene_id, str) or not re.fullmatch(rf"{ident}:[1-9][0-9]*", scene_id)
                    or scene_id in scene_ids or not isinstance(lines, list) or not lines):
                raise ValueError(f"chapter {ident}: each scene needs a unique id and text items")
            scene_ids.add(scene_id)
            scene = Scene(title, scene_id)
            for index, entry in enumerate(lines, 1):
                context = f"scene {scene_id}, item {index}"
                if not isinstance(entry, dict):
                    raise ValueError(f"{context}: text item must be an object")
                text, speaker, line_id = entry.get("text"), entry.get("speaker"), entry.get("id")
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"{context}: text is empty")
                if speaker is not None and (not isinstance(speaker, str) or not speaker.strip()):
                    raise ValueError(f"{context}: invalid speaker")
                if line_id is not None and (not isinstance(line_id, str) or not re.fullmatch(IDENTIFIER, line_id)):
                    raise ValueError(f"{context}: invalid line id")
                source = entry.get("source")
                if source is not None and (not isinstance(source, dict) or source.get("kind") not in ("raw", "legacy")
                        or type(source.get("line")) is not int or source["line"] < 1):
                    raise ValueError(f"{context}: invalid source reference")
                annotations = {key: entry.get(key) for key in ("viewpoint", "direction")}
                if any(value is not None and not isinstance(value, str) for value in annotations.values()):
                    raise ValueError(f"{context}: invalid viewpoint or direction")
                scene.lines.append(Line(text, source["line"] if source else None, speaker, line_id,
                                        source_kind=source["kind"] if source else None, **annotations))
            scenes.append(scene)
    return scenes


def parse_scenario(source, *, allow_unresolved: bool = False) -> list[Scene]:
    if isinstance(source, str):
        source = source.lstrip("\ufeff")
        if source.lstrip().startswith(("{", "[")):
            source = decode_mapping(source, "Scenario")
    if isinstance(source, dict):
        scenes = read_json_scenario(source)
        legacy = False
    elif isinstance(source, str):
        scenes = read_legacy_scenario(source)
        legacy = True
    else:
        raise ValueError("Scenario must be a JSON object or legacy text")
    ids = set()
    checksum = None
    for scene in scenes:
        for index, line in enumerate(scene.lines, 1):
            context = f"scene {scene.id}, item {index}"
            if line.id is None:
                if checksum is None:
                    value = source if legacy else json.dumps(source, sort_keys=True, ensure_ascii=False)
                    checksum = hashlib.sha256(value.encode()).hexdigest()[:16]
                suffix = line.source if legacy else f"{scene.id.replace(':', '-')}-{index}"
                line.id = f"line-{checksum}-{suffix}"
            if line.id in ids:
                raise ValueError(f"{context}: duplicate line ID {line.id}")
            ids.add(line.id)
            if line.speaker == UNKNOWN and not allow_unresolved:
                raise ValueError(f"{context}: fill in the speaker name")
    return scenes


def scenario_document(scenes: list[Scene]) -> dict:
    chapters = {}
    for scene in scenes:
        ident = scene.id.split(":", 1)[0]
        chapter = chapters.setdefault(ident, {"id": ident, "title": scene.chapter, "scenes": []})
        lines = []
        for line in scene.lines:
            item = {"id": line.id, "speaker": line.speaker, "text": line.text}
            if line.source is not None:
                item["source"] = {"kind": line.source_kind, "line": line.source}
            for key in ("viewpoint", "direction"):
                if value := getattr(line, key):
                    item[key] = value
            lines.append(item)
        chapter["scenes"].append({"id": scene.id, "lines": lines})
    return {"version": SCENARIO_VERSION, "chapters": list(chapters.values())}


def normalize_scenario(source) -> dict:
    return scenario_document(parse_scenario(source, allow_unresolved=True))


def anchor_scenario(source, cues: dict) -> tuple[dict, dict]:
    """Convert positional cues to stable IDs and return the canonical JSON Scenario."""
    scenes = parse_scenario(source, allow_unresolved=True)
    positions = resolve_cues(scenes, cues)
    bindings = {}
    for scene in scenes:
        for index, line in enumerate(scene.lines, 1):
            if str(index) in positions[scene.id]:
                commands = positions[scene.id][str(index)]
                if not isinstance(commands, list):
                    raise ValueError(f"scene {scene.id}, item {index}: expected a cue list")
                bindings[line.id] = commands
    return scenario_document(scenes), {LINE_CUES: bindings} if bindings else {}


def decode_mapping(text: str, label: str) -> dict:
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{label}: duplicate key {key!r}")
            result[key] = value
        return result

    data = json.loads(text, object_pairs_hook=unique_keys)
    if not isinstance(data, dict):
        raise ValueError(f"{label}: expected a JSON object")
    return data


def read_mapping(path: Path) -> dict:
    return decode_mapping(path.read_text(encoding="utf-8-sig"), str(path))


def resolve_cues(scenes: list[Scene], cues: dict) -> dict:
    if unknown := cues.keys() - {LINE_CUES, *(scene.id for scene in scenes)}:
        raise ValueError(f"unknown scene in cues: {', '.join(sorted(unknown))}")
    positions = {}
    identifiers = {}
    for scene in scenes:
        scene_cues = cues.get(scene.id, {})
        if not isinstance(scene_cues, dict):
            raise ValueError(f"scene {scene.id}: expected an object of cue lists")
        if unknown := scene_cues.keys() - {str(index) for index in range(1, len(scene.lines) + 1)}:
            raise ValueError(f"scene {scene.id}: unknown text item in cues: {', '.join(sorted(unknown))}")
        positions[scene.id] = scene_cues.copy()
        for index, line in enumerate(scene.lines, 1):
            if line.id is not None:
                identifiers[line.id] = (scene.id, str(index))

    anchored = cues.get(LINE_CUES, {})
    if not isinstance(anchored, dict):
        raise ValueError(f"{LINE_CUES}: expected an object of cue lists")
    if unknown := anchored.keys() - identifiers.keys():
        raise ValueError(f"unknown line ID in cues: {', '.join(sorted(unknown))}")
    for identifier, commands in anchored.items():
        scene, index = identifiers[identifier]
        if index in positions[scene]:
            raise ValueError(f"scene {scene}, item {index}: cues use both a position and line ID {identifier}")
        positions[scene][index] = commands
    return positions
