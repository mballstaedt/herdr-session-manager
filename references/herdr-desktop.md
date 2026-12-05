# Herdr Desktop backend

Herdr Desktop (`herdr-app`, with herdr-core `hc` running every terminal) is a separate
program from the Herdr terminal app (`herdr`). Each has its own sessions, and neither
shows the other's. The skill drives either one with the same engine: `scripts/desktop.py`
translates the engine's `herdr` calls into Desktop commands and returns the same shapes.

## Which Herdr a run uses

| Where the skill runs | Backend |
|---|---|
| A Herdr terminal-app pane (`HERDR_ENV=1`), including the terminal app running inside a Desktop terminal | `tui` |
| A Herdr Desktop terminal (`HC_TERMINAL_ID` set, no `HERDR_ENV`) | `desktop` |
| Neither | `tui`, which then reports "no verified Herdr context" |

Override with `--backend tui|desktop` (a global flag, before the mode) or `HSM_BACKEND`.
Desktop runs use their own cache scope, so summaries, acks and renames never mix
between the two apps.

## Model mapping (verified against herdr-app 0.1.20 / hc 0.1.23)

| Engine (TUI word) | Desktop | Source |
|---|---|---|
| workspace | space (`sp…`; another machine's: `machine/sp…`) | `herdr-app ls` |
| tab | tab (`tb…`) | `herdr-app ls` |
| pane | pane (`p…`); shown and targeted by its terminal address `t8` | `herdr-app ls` |
| `terminal_id` | core address `t8`, stable for the terminal's life, including moves | `herdr-app ls` |
| caller | `HC_TERMINAL_ID` | environment |
| agent kind / status | `status.app` (`claude-code` → claude) / `status.state` | `hc get <t> --json` |
| session title | `title` | `hc get` |
| Claude session id | `~/.claude/sessions/<foreground pid>.json` (pid and sessionId only) | file |
| Codex session id | not available; identity falls back to the terminal address | — |
| recent output | `hc read <t> --lines N` | `hc` |
| focus | `focused_pane` | `herdr-app status` |

Long Desktop ids are shortened for display (`tb0a1b2c`); full ids stay in `--json`.

## What each mode does in Desktop

| Mode | Desktop behavior |
|---|---|
| list, status, update grid, remaining, review, watch, remember, ack, flag | Same as the terminal app. |
| rename, titles | `herdr-app do tab.rename`. |
| organize | Same plan. Each move is: `terminal.park` → wait until the pane is gone and core keep is off → `hc label <t> herdr.space=<same space> herdr.tab=<new id>` → Desktop adopts it as a new tab and turns keep back on → `tab.rename`. The process, pid, terminal address and session id are unchanged; the engine verifies all of them. Moves never leave the space and never touch another machine's space. |
| files | `tab.new` in the caller's space, then Yazi typed into that new shell (`hc send`). |
| restore / resume | `tab.new` (or `space.new`) named in ALL CAPS, then `claude --resume <id>` / `codex resume <id>` typed into that new shell. Same selection and live-session refusals as the terminal app. |
| open-project, open-gui | Unchanged: they use the pane's folder. |
| pre-restart | See below. |
| diagnose-context, reconcile-context, move-self-space, move-selected-space | Terminal app only; refused with `unsupported_backend`. Use organize in Desktop. |

Why park first: relabeling a terminal that still has a pane does nothing, and
`terminal.keep` straight after `terminal.park` races the pending park (the park wins and
the terminal is left without a pane). If adoption fails, the move puts the terminal back
in its original tab, falling back to `terminal.keep`, and the error says where it went.
For the second or so between park and adoption, core keep is off.

## Before a restart

`pre-restart` covers both apps by default (`--app both|tui|desktop`):

- **Terminal app:** the existing byte-for-byte `session.json` safety copy.
- **Desktop:** a manifest at `~/.cache/herdr-session-manager/desktop-pre-restart/desktop-<stamp>.json`
  (0600 in a 0700 folder, newest 10 kept). It records every space, tab, pane and folder,
  plus each agent's status, core keep flag and Claude session id. It warns about agents
  still working or blocked, Claude panes with no session id, and terminals with keep off.

Desktop recovers differently from the terminal app. The core keeps terminals running
while the window is closed or updating. If a terminal is lost (reboot, logout, crash),
the core brings it back with the program's own resume command when the program
registered one (OSC 7577). Otherwise it starts a shell in the same folder, and the agent
does not come back by itself. Restore any missing ones with
`restore --select claude:<id>` using the ids in the manifest.

## What has been verified

Exercised against a live Herdr Desktop (herdr-app 0.1.20 / hc 0.1.23) in a scratch space
holding a shell, a split shell and an idle Claude, run from a Desktop terminal: list,
organize (process, pid, terminal address and Claude session id all unchanged after each
move), status, rename by terminal address, titles, files (Yazi), `pre-restart --app
desktop` and `--app both`, and `resume --apply` (the resumed tab reported the same Claude
session id).

Not yet verified: Codex in Desktop, spaces on another machine (read-only listing works;
moves there are refused), and recovery of a kept terminal after a real reboot.
