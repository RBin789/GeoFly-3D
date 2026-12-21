# CLAUDE.md

Working rules for this repository (a fork of GeoFly-QGIS, a QGIS plugin).

## Git

- Do the work on a feature branch (the English translation lives on `english`), never directly on `main`.
- Commit after each logical step, and only once the checks for that step pass. Use clear, descriptive commit messages.
- Push only to `origin` (this fork). Never push to `upstream` (the original GeoFly-QGIS repository).
- Never force-push.

## Code style

- Use a single space on each side of `=` in assignments, e.g. `var1 = var2`. Do not align `=` across lines with extra spaces.

## Plugin symlink (macOS)

- QGIS loads the plugin from a symlink to this repository:
  `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/geofly_qgis` → this repo.
- If a real folder already exists at that path, move it to `~/Desktop` as a backup before creating the symlink. Never delete it.

## Behaviour to preserve

- Do not change flight maths (grid, spacing, GSD, terrain following) or the structure/content of the exported DJI Fly KMZ files.
- Keep the GPL-2.0 licence and the original author credit.
