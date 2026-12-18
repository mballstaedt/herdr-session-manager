# Changelog

## Unreleased

### Added
- Herdr Desktop backend (`scripts/desktop.py`): the engine now drives either the Herdr
  terminal app (`herdr`) or Herdr Desktop (`herdr-app` + `hc`), chosen by where it runs or
  by the global `--backend tui|desktop` flag. See `references/herdr-desktop.md`.
- `pre-restart --app both|tui|desktop`: with Desktop installed, also writes a Desktop
  manifest (spaces, tabs, panes, agent status, Claude session ids).
- `scripts/errors.py`: exceptions shared by the engine and its Herdr clients.
- `references/cli-to-desktop-move.md`: a step-by-step guide, with a ready-to-paste
  prompt, for moving running Claude sessions from the terminal app into Herdr Desktop.

## v1.1.0 — 2026-11-26

### Added
- `pre-restart`: a safety copy of Herdr's saved layout (`session.json`) before a computer
  restart or Herdr shutdown. Writes a 0600, sha256-verified copy to
  `<session dir>/pre-restart-backups/`, keeps the newest 10, and warns about agents
  mid-turn, disabled agent resume, or an old Claude integration. Needs no verified Herdr
  context and never stops Herdr.
- `scripts/grid.py`: a standard-library box-drawing table renderer for multi-session reports.

## v1.0.0 — 2026-11-24

- Initial public release.
