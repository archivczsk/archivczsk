# ArchivCZSK Agent Instructions

This repository is an Enigma2 plugin written in Python for browsing and playing Czech/Slovak video archives.

## What this project is

- Plugin root: `archivczsk`
- Primary source code: `src/`
- Plugin entry point: `src/plugin.py`
- Main implementation: `src/archivczsk.py`
- Plugin configuration and paths: `src/settings.py`
- Enigma2-specific code and lifecycle conventions are important.

## Important workflow and tooling

- Packaging is not a standard Python package.
- Build/release scripts live in `build/`:
  - `build/build_ipk.sh` creates the `.ipk` package
  - `build/make_release.sh` prepares release metadata and moves built IPKs
  - `build/install_ipk.sh` uploads and installs an IPK on an Enigma2 box
  - `build/rebuild_lang.sh` regenerates translation templates
- Build artifacts and generated packages appear under `build/ipk/`.

## What agents should know

- This is an Enigma2 plugin, so fixes should preserve plugin descriptors, plugin startup flow, and the plugin folder layout expected by Enigma2.
- The codebase uses Enigma2 runtime APIs and runtime config objects (e.g. `config.plugins.archivCZSK`).
- The repository is multilingual and uses `locale/*.po` files for translations.
- There is no obvious standard Python test harness in the repo; manual verification on a compatible Enigma2 environment is expected.

## Recommended files to inspect first

- `README.md` — project overview
- `src/plugin.py` — plugin registration points
- `src/archivczsk.py` — main application logic
- `src/settings.py` — configuration and plugin path constants
- `build/build_ipk.sh` — package creation flow
- `build/make_release.sh` — release preparation
- `build/rebuild_lang.sh` — translation extraction
- `locale/*.po` — translation strings

## Guidance for code changes

- Prefer minimal, safe edits that preserve the Enigma2 plugin lifecycle.
- Avoid changing generated package files under `build/ipk/` directly.
- Use the repository’s existing shell scripts for packaging or language updates rather than inventing new build flows.
- When modifying user-facing text, update both the source string and the matching `locale/*.po` translations where appropriate.

## If you need more help

The repo is described in the GitHub wiki: https://github.com/archivczsk/archivczsk/wiki

---

### Suggested next customization

Consider adding a skill for Enigma2 packaging and release support, such as:
- `create-skill enigma2-package` for validating `.ipk` build flow and release scripts
- `create-skill localization` for handling `.po` string changes and language extraction
