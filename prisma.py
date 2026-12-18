"""Compatibility API and catalog-backed CLI. Use python -m prisma_toolkit for plain files."""

from pathlib import Path
from secrets import token_hex

from prisma_toolkit import cli
from prisma_toolkit.renpy import (  # noqa: F401
    asset_destination,
    build_project,
    project_resolution,
    quoted,
    render_script,
    reserved_windows_name,
    write_project,
)
from prisma_toolkit.scenario import (  # noqa: F401
    CHAPTER,
    CHAPTER_ID,
    DIALOGUE,
    IDENTIFIER,
    LINE_CUES,
    LINE_ID,
    LINE_MARKER,
    NAME,
    RAW_QUOTE,
    RAW_SCENE,
    SCENARIO_VERSION,
    SCENE_MARKERS,
    UNKNOWN,
    VIEWPOINT,
    Line,
    Scene,
    anchor_scenario,
    decode_mapping,
    draft_scenario,
    normalize_scenario,
    parse_scenario,
    read_json_scenario,
    read_legacy_scenario,
    read_mapping,
    resolve_cues,
    scenario_document,
)


class Catalog:
    def __init__(self, workspace):
        from image_toolkit import ImageToolkit
        from prisma_workflow import StudioWorkflow

        self.toolkit = ImageToolkit(Path(__file__).resolve().parent, workspace=workspace)
        self.draft = StudioWorkflow(self.toolkit.resources).draft

    def record_build(self, output, text, cues, files):
        resources = self.toolkit.resources
        _, links = resources.snapshot(dict(scenario=text, cues=cues))
        for file in dict.fromkeys(files.values()):
            links.append(("uses_asset", "asset", resources.record_local_asset(file)))
        self.toolkit.record_export(token_hex(8), output.resolve(), "renpy", links=links)


def main():
    cli.main(workspace_factory=Catalog)


if __name__ == "__main__":
    main()
