# Move Herdr terminal-app (CLI) sessions into Herdr Desktop

A repeatable way to move running Claude Code sessions from the Herdr terminal app
(`herdr`) into Herdr Desktop (`herdr-app`), one conversation at a time, without losing a
conversation, its folder or its history. A person does every `/exit` and approves each
step; an agent can prepare the map and check each move (see
[the prompt at the end](#ready-to-paste-prompt)).

The outcome: every conversation that was open in the terminal app is open in Desktop,
under the same conversation id, in the same folder, in a space with the same name, and
nothing is left running twice.

## Two programs, not two windows

- The terminal app (`herdr`, panes like `w2:p1`) and Herdr Desktop (the `herdr-app`
  window plus the `herdr-core` core, also called `hc`, with terminals like `t8`) are
  separate programs. Neither shows the other's sessions. Moving a session means ending it
  in one and resuming the same conversation in the other.
- Quitting the Desktop window (Herdr.app) leaves its sessions running in the core.
  `herdr-core server stop` ends them; `herdr-core server restart` keeps the programs alive.
- Desktop shows sessions from a connected machine as `machine/tN` (spaces as
  `machine/sp…`). They belong to that machine: never count them and never move them.
- If your shell starts `herdr` automatically (for example on SSH login), a Desktop
  terminal can open the terminal app inside itself. Desktop then shows that terminal as
  "Herdr terminal app" and cannot manage the agents inside it. Check this before the move
  and make the shell skip the auto-start inside Desktop (where `HC_TERMINAL_ID` is set).

## Before you move anything

1. **Take safety copies of both apps.** From any terminal:

       python3 -B <skill>/scripts/inventory.py pre-restart --app both

   This writes the terminal app's `session.json` copy and a Desktop manifest
   (`~/.cache/herdr-session-manager/desktop-pre-restart/`). Keep the paths it prints.
2. **Map every session.** From a terminal-app pane:

       python3 -B <skill>/scripts/inventory.py --backend tui list --all --json
       python3 -B <skill>/scripts/inventory.py recent --limit 100

   Write one row per session: space, tab, folder, Claude session id, status (idle,
   working, blocked, done) and whether it is a coordinating session (a supervisor, or a
   monitor that watches the others). The `--json` list carries the folder and the
   session id (`cwd`, `agent_session_id`); `recent` confirms the id, title and the
   conversation's own folder. Plain shells need no move.
3. **Check every session for background work.** `/exit` ends the conversation's
   background jobs: background shells, running sub-agents, watchers, dev servers. Ask
   each session what it has running in the background and let it finish or stop it
   first. A session that is `working` or `blocked` waits.
4. **Note sign-ins and tool approvals** each session relies on (GitHub CLI, MCP servers),
   so you can check them after the move.

## Step 1: move one session as a test

Pick one idle session with no background work.

1. The person types `/exit` in that terminal-app pane.
2. Confirm the process ended. The pane is back at a shell prompt, and no running Claude
   still holds the id (each file in `~/.claude/sessions/` is named after a running
   Claude's pid, so this prints nothing once it has ended):

       grep -l <session-id> ~/.claude/sessions/*.json

3. In Desktop, create a space with the session's original name. In its terminal:

       cd <original folder> && claude --resume <session-id>

   Run Claude in the space's first terminal instead of opening a new tab, or an extra
   empty SHELL tab is left behind. Name the tab in ALL CAPS.
4. Check, from a Desktop terminal:

       python3 -B <skill>/scripts/inventory.py --backend desktop list --all --json
       python3 -B <skill>/scripts/inventory.py recent --limit 20

   The new terminal's `agent_session_id` is the same id, and `recent` lists that id as
   running with the original folder. Take the folder from `recent`: the list's `cwd` can
   be the folder the terminal started in rather than the conversation's. Scroll back in
   the conversation: the history is there.
5. The person checks the moved session and says go before the next one.

The engine's `inventory.py --backend desktop resume claude:<id> --apply` also resumes a
session, but in a new tab of an existing space, which leaves an extra empty shell tab
that can hide the conversation. The manual path above is the one this guide's moves used.

## Step 2: move the rest in batches of 3 or 4

- Idle and done sessions first, then the ones that finished their work since the map.
- For each batch: check background work, `/exit` each one, confirm each process ended,
  resume each in Desktop, check each id, folder and history. Stop the batch at the first
  surprise.
- Recount after each batch. Sessions from a connected machine (`machine/tN`) are not in
  the count.

## Step 3: coordinating sessions last

Supervisor and monitor sessions move last, after every session they watch is in Desktop.
Keep at most one of each across both apps at all times: close the old one in the terminal
app (`/exit`, confirm it ended) before you open the new one in Desktop. Two at once can
make a monitor report on, or send to, the wrong one.

Start a fresh conversation for a long-running monitor instead of resuming it. A monitor
that has run for a long time can drift from its instructions; a new one re-reads them.

## After the move

- `gh auth status` in a moved session's folder. Sign in again if it fails.
- `/mcp` in each moved Claude session. An MCP server may need approval again after a
  resume.
- Close any empty extra SHELL tab, after checking it holds nothing.
- Take a new Desktop safety copy: `inventory.py pre-restart --app desktop`.
- Anything that watched sessions in the terminal app only (status helpers, dashboards,
  scripts calling `herdr`) does not see Desktop until it is updated to read Desktop too.

## Problems we hit

| What you see | Why | What to do |
|---|---|---|
| An extra empty SHELL tab in the new space | A new space opens with a shell; Claude was started in a second tab | Start Claude in the first terminal; close the empty tab |
| Sessions you never opened, as `machine/tN` | A connected machine's sessions | Leave them; do not count or move them |
| Desktop re-created a space, but no Claude in it | Desktop restores an agent only if it registered a resume command; one already exited in the terminal app has nothing to restart | Resume it by id (`claude --resume <id>` in its folder) |
| A status tool or monitor still sees only the terminal app | It reads `herdr` only | Update it to read Desktop too before moving the monitor |
| `gh` commands fail in a moved session | Sign-in not available there | `gh auth status`, then sign in |
| An MCP server's tools are missing | It needs approval again after the resume | Approve it in `/mcp` |
| A monitor stops reporting some checks | Long-running conversation drifted | Start a fresh one after the move |
| A session resumed in the wrong folder | A new space defaults to the focused terminal's folder | `/exit` it and resume it again from the right folder; it kept writing to its own transcript |
| After a Desktop restart every tab is back, but as a shell | Claude registers no resume command with Desktop | Resume each one in its own terminal (see below) |

## Restarting Desktop after the move

Verified on one Mac on 2026-12-19 (herdr-app 0.1.21, hc 0.1.23, Claude Code 2.1.353):
Cmd+Q on the window, then `herdr-core server stop`, then `open -a Herdr`.

1. Before quitting, wait until no agent is `working`, then take a safety copy:
   `inventory.py pre-restart --app both`. It lists every space, tab, terminal address and
   Claude session id, and warns about panes with no id; those cannot be resumed.
2. After reopening, every space and tab was back under its own name, each terminal at a
   shell in its folder. No Claude came back by itself.
3. Resume each one **in its own terminal**, so its names stay: type
   `cd <folder> && claude --resume <id>` there (an agent can use `hc send <terminal> "…"`
   once the terminal shows a shell). Take the folder from where the transcript lives,
   `~/.claude/projects/<folder with / as ->/<id>.jsonl`, not from the manifest, whose
   folder can be the terminal's start folder (often `~`).
4. Check each one shows its history (or its recap line), then take a new safety copy.

`restore --select` and `resume --apply` also work but open a new tab, leaving the
original named tab as an empty shell.

## Rollback

- **One session:** `/exit` it in Desktop, confirm it ended, then in a terminal-app pane
  `cd <folder> && claude --resume <session-id>` (or `inventory.py --backend tui resume
  claude:<id> --apply`). The conversation is the same one; it just runs in the other app.
- **Layout:** the terminal app's copy from `pre-restart` restores its spaces and tabs
  (`herdr server stop`, keep the current `session.json`, copy the backup over it, run
  `herdr`). The Desktop manifest lists every space, tab, folder and session id to rebuild
  by hand or with `restore --select claude:<id>`.
- Never resume one id in both apps at once: two writers on one conversation.

## Not verified

Codex sessions (no Codex session id is read in Desktop), recovery after a real reboot
(only a core stop was tested), and the engine's `restore`/`resume` path for this move.

## Ready-to-paste prompt

Paste this into a Claude Code session running in a **Herdr Desktop** terminal, with the
herdr-session-manager skill installed. Replace `<skill>` if the skill lives elsewhere.

```text
Help me move my Herdr terminal-app sessions into Herdr Desktop, following
<skill>/references/cli-to-desktop-move.md. Read it first. I do every /exit myself;
you prepare, check and report. Do not type into or close any other session, do not
stop either Herdr, and do not move sessions from another machine (machine/tN).

1. Safety copies: run `python3 -B <skill>/scripts/inventory.py pre-restart --app both`
   and show me the paths it printed.
2. Map: ask me to run `python3 -B <skill>/scripts/inventory.py --backend tui list --all --json`
   in a terminal-app pane and paste the result (it refuses outside the terminal app).
   Also run `python3 -B <skill>/scripts/inventory.py recent --limit 100`. Build one table:
   space, tab, folder, Claude session id, status, coordinating (yes/no). Plain shells are
   not moved. Label anything you could not match as unknown; never guess an id.
3. Order: one idle test session, then batches of 3-4, idle and done first; supervisor
   and monitor sessions last. Show me the order and wait for my go.
4. For each session, one at a time:
   a. Tell me to ask it what it has running in the background (shells, sub-agents,
      watchers, servers) and to finish or stop that first. Wait for me.
   b. Tell me to type /exit in its pane. Wait until I say done.
   c. Run `grep -l <session-id> ~/.claude/sessions/*.json`. It must print nothing. If it
      prints a file, the process is still running: stop and tell me.
   d. Tell me to create a Desktop space named <space>, and in its first terminal (not a
      new tab) run `cd <folder> && claude --resume <session-id>`, then name the tab in
      ALL CAPS. Wait until I say done.
   e. Run `python3 -B <skill>/scripts/inventory.py --backend desktop list --all --json`
      and `python3 -B <skill>/scripts/inventory.py recent --limit 20`. Confirm the same
      session id (`agent_session_id`), and that `recent` shows it running with the
      original folder. Ask me to confirm the history is there.
   After the test session, wait for my go before the batches. After each batch, recount
   and wait for my go.
5. Coordinating sessions: the old one is exited and confirmed ended before the new one
   starts; never two at once. For a long-running monitor, suggest a fresh conversation
   instead of a resume.
6. After the last move: tell me to run `gh auth status` and `/mcp` in the moved sessions,
   to close any empty extra SHELL tab, and run
   `python3 -B <skill>/scripts/inventory.py pre-restart --app desktop`. List anything
   that still reads only the terminal app.
7. If anything is off (wrong id, wrong folder, missing history, a session still running
   after /exit, a space with no Claude in it), stop and give me the rollback from the
   guide for that session. Never resume one id in both apps.

End with a table: session, old pane, new terminal, id matched, folder matched, history
confirmed by me, open issues.
```
