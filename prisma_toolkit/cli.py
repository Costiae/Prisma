"""Draft, inspect and build a visual novel directly from files."""

import argparse
import json
import os
import sys
from pathlib import Path

from .edition import DEFAULT_SPEC, TARGETS, run_edition
from .renpy import build_project, render_script
from .review import review
from .scenario import draft_scenario, parse_scenario, read_mapping
from .workspace import Work, child


def main(*, workspace_factory=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    if workspace_factory:
        parser.add_argument("--workspace", type=Path, help="Prisma workspace for cataloging source and outputs")
    parser.add_argument('--project', type=Path, default=os.environ.get('PRISMA_PROJECT'),
                        help='managed work directory, independent of the Studio catalog')
    parser.add_argument('--run', default=os.environ.get('PRISMA_RUN'), help='join a running Agent session')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser('init', help='create an empty work directory').add_argument('directory', type=Path)
    start = commands.add_parser('start', help='allocate an isolated run for multiple steps or external tools')
    start.add_argument('--input', action='append', default=[], help='project-relative file to retain')
    end = commands.add_parser('finish', help='seal a run after its tools have exited')
    end.add_argument('id')
    end.add_argument('--failed', action='store_true')
    commands.add_parser('status', help='show storage use and active runs')
    commands.add_parser('runs', help='list current and completed runs')
    edition = commands.add_parser('edition', help='check, play, build or transfer an editable work')
    edition.add_argument('target', choices=TARGETS, nargs='?', default='check')
    edition.add_argument('--spec', default=DEFAULT_SPEC, help='project-relative edition JSON')
    edition.add_argument('--voices', help='portable: include this listening spec')
    edition.add_argument('--summary', help='portable: progress summary')
    edition.add_argument('--next', help='portable: next action on the receiving computer')
    inspect = commands.add_parser('inspect', help='audit untracked files or read a single manifest')
    inspect.add_argument('id', nargs='?')
    inspect.add_argument('--untracked', action='store_true')
    clean = commands.add_parser('clean', help='preview or apply a verified cleanup')
    clean.add_argument('--intermediate', action='store_true', help='also include reviewed intermediate files')
    group = clean.add_mutually_exclusive_group()
    group.add_argument('--dry-run', action='store_true', help='list files and return a token (default)')
    group.add_argument('--apply', metavar='TOKEN', help='apply an unchanged preview')
    draft = commands.add_parser("draft", help="prepare an editable Scenario from raw text")
    draft.add_argument("raw", type=Path)
    draft.add_argument("output", type=Path, nargs="?")
    draft.add_argument("--speakers", type=Path, help="JSON mapping raw line numbers to speaker names")
    draft.add_argument("--previous", type=Path, help="reuse IDs and known speakers from matching text")
    draft.add_argument("--from-heading", help="start at this exact heading, including '# '")
    draft.add_argument("--line-ids", action="store_true", help="compatibility option; JSON always includes line IDs")
    build = commands.add_parser("build", help="turn a reviewed Scenario into a Ren'Py project")
    build.add_argument("scenario", type=Path)
    build.add_argument("output", type=Path, nargs="?")
    build.add_argument("--cues", type=Path, help="JSON stage directions and selected files")
    build.add_argument("--font", type=Path, help="font file covering the script's language")
    check = commands.add_parser("review", help="inspect stage state and compare against a previous review")
    check.add_argument("scenario", type=Path)
    check.add_argument("--cues", type=Path)
    check.add_argument("--font", type=Path, help="use the same font as build for script line mapping")
    check.add_argument("--before", type=Path, help="JSON from a previous review")
    check.add_argument("--changes-only", action="store_true", help="omit timeline, requires --before")
    args = parser.parse_args()
    if args.command == 'review' and args.changes_only and not args.before:
        parser.error('--changes-only requires --before')

    try:
        if args.command == 'init':
            emit(Work.init(args.directory).inspect())
            return
        if args.command in ('draft', 'review', 'build'):
            if args.project:
                if getattr(args, 'workspace', None):
                    parser.error('use --project or --workspace separately')
                emit(managed(Work(args.project), args))
                return
            if args.run:
                parser.error('--run requires --project')
            if args.command != 'review' and not args.output:
                parser.error('specify an output or use --project for isolated output')
            workspace = workspace_factory(args.workspace) if workspace_factory and args.command != 'review' else None
            result = produce(args, workspace)
            if args.command == 'review':
                emit(result)
            elif args.command == 'build':
                print(f"Script: {args.output / 'game' / 'script.rpy'}")
            else:
                print(f"Scenario: {args.output}")
                if pending := result['pending']:
                    preview = ", ".join(map(str, pending[:20])) + (", ..." if len(pending) > 20 else "")
                    print(f"Speaker review needed for {len(pending)} quotes (raw lines: {preview})")
            return
        work = Work(args.project or Path.cwd())
        if args.command == 'edition':
            emit(run_edition(work, args.target, args.spec, args.run, voices=args.voices,
                             summary=args.summary, next_action=args.next))
        elif args.command == 'start':
            emit(work.start(args.input))
        elif args.command == 'finish':
            emit(work.finish(args.id, failed=args.failed))
        elif args.command == 'clean':
            emit(work.clean(args.apply, intermediate=args.intermediate))
        elif args.command == 'inspect':
            if args.id and args.untracked:
                parser.error('use a run ID or --untracked separately')
            emit(work.inspect('inspect', args.id))
        else:
            emit(work.inspect(args.command))
    except (OSError, ValueError) as error:
        parser.exit(2, f"prisma: {error}\n")


def emit(value):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(value, ensure_ascii=False, indent=2))


def managed(work, args):
    """Use a fresh run by default, never acquire the global Studio workspace."""
    automatic = not args.run
    ident = args.run or work.start()['id']
    try:
        inputs = {k: v for k, v in vars(args).items() if k in
                  ('raw', 'speakers', 'previous', 'scenario', 'cues', 'before', 'font')}
        options = {k: v for k, v in vars(args).items() if k in ('from_heading', 'line_ids', 'changes_only')}
        with work.step(ident, args.command, inputs, options) as step:
            bucket, default = {'review': ('review', 'review.json'), 'draft': ('candidates', 'scenario.json'),
                               'build': ('candidates', 'renpy')}[args.command]
            folder = child(work.folder(ident), bucket)
            args.output = child(folder, getattr(args, 'output', None) or default)
            step['output'] = args.output.relative_to(work.root).as_posix()
            result = produce(args, None, work=work, step=step)
            if args.command == 'review':
                write_new(args.output, result)
                result = dict(lines=result['lines'], issues=result['issues'], changes=len(result.get('changes', [])))
            result.update(run_id=ident, output=str(args.output))
    except BaseException:
        if automatic:
            work.finish(ident, failed=True)
        raise
    if automatic:
        result['run'] = work.finish(ident)
    return result


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def produce(args, workspace, *, work=None, step=None):
    if args.command == "draft":
        speakers = read_mapping(args.speakers) if args.speakers else {}
        raw = args.raw.read_text(encoding="utf-8-sig")
        previous = read_mapping(args.previous) if args.previous else None
        if workspace:
            result = workspace.draft(dict(raw=raw, speakers=speakers, heading=args.from_heading or "",
                                          line_ids=args.line_ids, previous=previous))
            scenario, pending = result["scenario"], result["pending"]
        else:
            scenario, pending = draft_scenario(raw, speakers, (args.from_heading or "").strip() or None,
                                               previous=previous)
        write_new(args.output, scenario)
        return {'pending': pending}

    text = args.scenario.read_text(encoding="utf-8-sig")
    scenes = parse_scenario(text)
    cues = read_mapping(args.cues) if args.cues else {}
    assets_dir = args.cues.parent if args.cues else args.scenario.parent
    points, assets = [], {}
    checking = args.command == 'review'
    script, files = render_script(scenes, cues, assets_dir, args.font,
                                  source_map=points if checking else None, asset_map=assets if checking else None)
    if work:
        for key, path in files.items():
            step['inputs'][key] = work.input(path)
    if checking:
        return review(points, assets, read_mapping(args.before) if args.before else None,
                      changes_only=args.changes_only)
    build_project(args.output, script, files)
    if workspace:
        workspace.record_build(args.output, text, cues, files)
    return {'assets': len(files)}
