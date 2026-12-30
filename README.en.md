# Prisma · Visual Novel Production Pipeline

[简体中文](README.md) · **English**

Prisma provides reusable tools for scripting, staging, reviewing and exporting visual novels. Each work lives in a separate directory. Agents can work directly on files. Studio adds visual editing and media management.

## Resume a portable work

Point `direction/edition.json` at the approved Scenario, for example `{"version":1,"scenario":"scenario/main.json"}`. Optionally add cues, cast, media and a handoff note. Run from the toolkit root with Python 3.11+. Outputs go to a fresh run directory printed as `output`.

```sh
python -B -m prisma_toolkit --project works/my-novel edition both
python -B -m prisma_toolkit --project works/my-novel edition pack
```

For a private handoff, run `python -B -m prisma_toolkit --project works/my-novel edition portable --next "Review scene two"`. Extract the resulting .prisma file as ZIP, open START.html, then run `python go.py verify` before editing. This includes tools, candidate assets, reviews and decisions. Check the file list before sharing. Use `python go.py pack --delta --next "Check dialogue"` for a recipient with the unchanged base. Run `python go.py compare UPDATE` and `python go.py restore UPDATE --to NEW_FOLDER` from that base. Keep both copies if revisions diverge.

Use `edition assets` for an offline image inspector with unused registered expressions, side-by-side comparison and per-asset notes. The regular reader opens its on-stage image list with I.

The first command builds an offline HTML reader and a Ren’Py project. The second writes an editable ZIP containing declared inputs and dependencies. Extract into a new directory, then run `python -B -m prisma_toolkit --project PATH edition verify` before editing. Keep full backups separately. [Portable editions and handoff](docs/portable-edition.md)

Use [voice review and dataset preparation](docs/voice-lab.md) to compare alternate recordings with the scene music, export blind votes, and prepare a single-speaker dataset.

## Agent work directories

Initialize a separate work with `python -B -m prisma_toolkit init works/my-novel`. Add `--project works/my-novel` before draft, review or build to isolate outputs by run. Use `status`, `runs`, `inspect --untracked` and `clean --dry-run` to audit it. Back up the entire work including its hidden `.prisma` folder separately from Git. [Storage and cleanup](docs/storage-standard.md#agent-作品目录与清理)

## Try the standalone toolkit

With Python 3.11+ you can draft, inspect and build a two-scene story from a clean clone. The toolkit uses only the standard library and runs without Studio, a workspace or any models.

```sh
python -m prisma_toolkit draft examples/crossing/raw.md build/v1.json --speakers examples/crossing/speakers.json
python -m prisma_toolkit review build/v1.json > build/review.json
python -m prisma_toolkit build build/v1.json build/crossing
```

Edit the Scenario in place, keeping line IDs. Run `python -m prisma_toolkit review build/v1.json --before build/review.json --changes-only` to see affected lines. Pass the same `--cues` and `--font` to review and build. Use `draft --previous build/v1.json` to reuse exact matches when importing revised prose. The MCP equivalent is `script_review`. Use the workspace CLI or Studio below for project history.

## Quick start

Run this command from the repository root. The WebUI, CLI, and MCP server require Python 3.11 or later. The base workflow uses the standard library.

```sh
python webui.py
```

1. Open the [Project Library](http://127.0.0.1:8765/#project-manager) and create a project. Import a UTF-8 text or Markdown file at the Source Text node and approve it.
2. Open the Scenario node on the roadmap, generate or import a draft, and review the speakers. Stable line IDs keep staging cues attached to their lines when you reorder the draft.
3. Generate or import media at the relevant nodes. Edit staging, story choices, and jumps in the Script IDE. Approve a script version and export a Ren’Py ZIP. Extract it and open the project in a separately installed Ren’Py SDK.

Open **Appearance** in the top-right corner to select Browser default, Simplified Chinese, or English. The browser remembers your selection. If the port is taken, use `python webui.py --port 8766`.

## Production tools

- **Workflows** — Open **Project Workflow** to edit nodes, connect named ports, group nodes, and exchange templates. Open **Run Usage** to inspect model calls and media output.
- **Text and images** — Configure online models in **Model Providers**. In **Project Settings**, choose separate defaults for text, image generation, and training. Scenario can use local parsing rules, the project LLM, or a task override.
- **Local generation and training** — Enable the relevant plugins in **Plugin Manager**. Connect an existing ComfyUI server or use the local image toolkit to install models and tools, save datasets, and train or import LoRAs. Online APIs are available independently.
- **History and reruns** — Restore previous project versions and trace runs back to input versions, parameters, and outputs. The WebUI and MCP share one workspace and backend.

## CLI and MCP

```sh
python prisma.py draft path/to/novel.txt build/scenario.json
# Review the Scenario in the WebUI before building
python prisma.py build build/scenario.json build/novel
```

Use `--cues cues.json` to include staging and media, and `--font path/to/font.ttf` to supply a font that covers the script. Choose a new output folder for the build. The command can build a text-only project by itself.

With the WebUI running, connect your MCP client to `http://127.0.0.1:8765/mcp` or configure it to launch `python mcp_stdio.py` as its stdio bridge. Both transports support projects, Scenario, prompts, model setup, datasets, training, generation, review, and export. See the [setup and reproducible workflow guide](docs/reproducible-workflow.md).

## Documentation

The detailed guides are currently in Simplified Chinese.

- [Scenario, staging JSON, and CLI reference](docs/scenario-and-cli.md)
- [Workflows, resources, and delivery](docs/resource-library.md)
- [Local images and LoRA](docs/local-image-plugin.md) · [ComfyUI](docs/comfyui-local-image.md) · [LoRA transfer](docs/lora-transfer.md)
- [Storage standard](docs/storage-standard.md) · [Development roadmap](docs/development-roadmap.md)

`Reference/` and `build/` hold local reference files and working data. A clean clone starts without preinstalled models or previous artifacts.
