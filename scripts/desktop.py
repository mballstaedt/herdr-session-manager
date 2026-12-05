"""Herdr Desktop backend: the same client surface as ``LiveHerdr``, over ``herdr-app`` + ``hc``.

Herdr Desktop (``herdr-app``, with herdr-core ``hc`` running every terminal) is a different
program from the Herdr terminal app (``herdr``). Its model is spaces → tabs → panes, each
pane showing one core terminal (``t3``, or ``machine/t3`` on another machine). This module
translates the handful of ``herdr`` CLI calls the engine makes into Desktop commands and
returns the TUI's JSON shapes, so the engine's logic stays shared.

Mapping (verified against herdr-app 0.1.20 / hc 0.1.23):

- workspace ↔ space, tab ↔ tab, pane ↔ pane; ``terminal_id`` is the core address, which is
  stable for a terminal's whole life (including moves between tabs).
- caller identity: ``HC_TERMINAL_ID`` (set in every Desktop terminal; ``HERDR_ENV`` is not).
- agent status: ``hc get`` ``status.state``; agent kind from ``status.app`` / foreground name.
- Claude session id: ``~/.claude/sessions/<foreground pid>.json`` (pid + sessionId only).
- move to a new tab: ``terminal.park`` → wait until the pane is gone → label the terminal
  ``herdr.space``/``herdr.tab`` (a fresh tab id) → Desktop adopts it as a new tab and turns
  core keep back on → ``tab.rename``. Relabelling a terminal that still has a pane does
  nothing, and ``terminal.keep`` straight after ``park`` races the pending park.
"""
from __future__ import annotations

import glob
import json
import os
import shlex
import subprocess
import time
import uuid

from errors import HerdrError, NoContext

AGENT_APPS = {"claude-code": "claude", "claude": "claude", "codex": "codex"}


def _run_cli(argv: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


class DesktopHerdr:
    """Herdr Desktop client with the ``LiveHerdr`` interface (``call``, ``read``, ``env``)."""

    backend = "desktop"

    def __init__(self, app_bin: str | None = None, hc_bin: str | None = None, timeout: float = 20.0,
                 runner=None, env: dict | None = None, sessions_dir: str | None = None, poll: float = 0.3):
        self.app = app_bin or os.environ.get("HERDR_APP_BIN") or "herdr-app"
        self.hc = hc_bin or os.environ.get("HC_BIN") or "hc"
        self.timeout = timeout
        self.env = dict(os.environ if env is None else env)
        self._runner = runner or _run_cli
        self.sessions_dir = sessions_dir or os.path.join(
            os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"), "sessions")
        self.poll = poll

    # ------------------------------------------------------------------ raw CLIs
    def _exec(self, argv: list[str]) -> subprocess.CompletedProcess:
        try:
            return self._runner(argv, self.timeout)
        except FileNotFoundError as e:
            raise NoContext(f"{argv[0]} not found; is Herdr Desktop installed?") from e
        except subprocess.TimeoutExpired as e:
            raise HerdrError(f"{' '.join(argv[:3])} timed out") from e

    def _json(self, argv: list[str]):
        cp = self._exec(argv)
        out = (cp.stdout or "").strip()
        data = None
        if out:
            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                data = None
        if cp.returncode != 0 or (isinstance(data, dict) and data.get("error")):
            msg = (data or {}).get("error") if isinstance(data, dict) else (cp.stderr or out).strip()
            raise HerdrError(f"{' '.join(argv[:3])} failed (exit {cp.returncode}): {str(msg)[:300]}", data)
        return data if data is not None else {}

    def _do(self, command: str, **args) -> dict:
        argv = [self.app, "do", command]
        for k, v in args.items():
            if v is None:
                continue
            argv += [f"--{k}", json.dumps(v) if isinstance(v, (bool, list, dict)) else str(v)]
        return self._json(argv)

    # ------------------------------------------------------------------ model
    def _spaces(self) -> list[dict]:
        return self._json([self.app, "ls"]).get("spaces", [])

    def _status(self) -> dict:
        try:
            return self._json([self.app, "status"])
        except HerdrError:
            return {}

    def _term(self, address: str) -> dict:
        try:
            return self._json([self.hc, "get", address, "--json"])
        except HerdrError:
            return {}

    def _claude_session(self, pid) -> str | None:
        """Reads ONLY ``<pid>.json`` and ONLY its sessionId (``*.key`` files are never opened)."""
        if not isinstance(pid, int):
            return None
        try:
            with open(os.path.join(self.sessions_dir, f"{pid}.json")) as fh:
                return json.load(fh).get("sessionId")
        except (OSError, json.JSONDecodeError, AttributeError):
            return None

    def _rows(self, space_id: str | None = None) -> list[tuple[dict, dict, dict]]:
        out = []
        for sp in self._spaces():
            if space_id and sp["id"] != space_id:
                continue
            for tb in sp.get("tabs", []):
                for t in tb.get("terminals", []):
                    out.append((sp, tb, t))
        return out

    def _pane(self, sp: dict, tb: dict, t: dict, focused_pane: str | None, with_proc: bool = True) -> dict:
        info = self._term(t["terminal"]) if with_proc else {}
        fg = info.get("foreground") or {}
        status = info.get("status") or {}
        app = (status.get("app") or t.get("app") or "").lower()
        kind = AGENT_APPS.get(app) or (AGENT_APPS.get((fg.get("name") or "").lower()) if app == "" else app)
        state = status.get("state") or t.get("status")
        pane = {
            "pane_id": t["pane"], "tab_id": tb["id"], "workspace_id": sp["id"], "terminal_id": t["terminal"],
            "cwd": info.get("cwd") or fg.get("cwd") or sp.get("folder"), "foreground_cwd": fg.get("cwd"),
            "agent": kind or None, "agent_status": state if kind else None,
            "terminal_title_stripped": (info.get("title") or "").strip(),
            "focused": t["pane"] == focused_pane, "name": t.get("name"), "machine": sp.get("machine"),
            "display": t["terminal"],          # the short handle a person types (t8, machine/t3)
            # the Herdr terminal app running inside this terminal: its agents live in its own server
            "nested_herdr": not kind and (fg.get("name") or "").lower() == "herdr",
        }
        sid = self._claude_session(fg.get("pid")) if kind == "claude" and not sp.get("machine") else None
        if sid:
            pane["agent_session"] = {"value": sid}
        return pane

    def _find(self, pane_id: str | None = None, terminal: str | None = None):
        for sp, tb, t in self._rows():
            if (pane_id and t["pane"] == pane_id) or (terminal and t["terminal"] == terminal):
                return sp, tb, t
        raise HerdrError(f"pane_not_found: {pane_id or terminal}", {"error": {"code": "pane_not_found"}})

    def _tab_row(self, sp: dict, tb: dict, number: int) -> dict:
        states = [t.get("status") for t in tb.get("terminals", []) if t.get("status")]
        return {"tab_id": tb["id"], "workspace_id": sp["id"], "label": tb.get("name"), "focused": bool(tb.get("active")),
                "number": number, "settled": bool(tb.get("settled")), "pane_count": len(tb.get("terminals", [])),
                "agent_status": _urgent(states)}

    # ------------------------------------------------------------------ the LiveHerdr surface
    def call(self, *args: str) -> dict:
        a = list(args)

        def opt(name):
            return a[a.index(name) + 1] if name in a else None

        if a[:2] == ["workspace", "list"]:
            st = self._status()
            out = []
            for i, sp in enumerate(self._spaces(), 1):
                states = [t.get("status") for tb in sp.get("tabs", []) for t in tb.get("terminals", []) if t.get("status")]
                out.append({"workspace_id": sp["id"], "label": sp.get("name"), "number": i,
                            "focused": sp["id"] == st.get("space"), "machine": sp.get("machine"),
                            "tab_count": len(sp.get("tabs", [])),
                            "pane_count": sum(len(tb.get("terminals", [])) for tb in sp.get("tabs", [])),
                            "agent_status": _urgent(states)})
            return {"result": {"type": "workspace_list", "workspaces": out}}
        if a[:2] == ["tab", "list"]:
            ws = opt("--workspace")
            tabs = [self._tab_row(sp, tb, i) for sp in self._spaces() if not ws or sp["id"] == ws
                    for i, tb in enumerate(sp.get("tabs", []), 1)]
            return {"result": {"type": "tab_list", "tabs": tabs}}
        if a[:2] == ["tab", "get"]:
            for sp in self._spaces():
                for i, tb in enumerate(sp.get("tabs", []), 1):
                    if tb["id"] == a[2]:
                        return {"result": {"type": "tab_info", "tab": self._tab_row(sp, tb, i)}}
            raise HerdrError(f"tab_not_found: {a[2]}", {"error": {"code": "tab_not_found"}})
        if a[:2] == ["pane", "list"]:
            focused = self._status().get("focused_pane")
            return {"result": {"type": "pane_list", "panes": [self._pane(sp, tb, t, focused) for sp, tb, t in self._rows(opt("--workspace"))]}}
        if a[:2] == ["pane", "get"]:
            sp, tb, t = self._find(pane_id=a[2])
            return {"result": {"type": "pane_info", "pane": self._pane(sp, tb, t, self._status().get("focused_pane"))}}
        if a[:2] == ["pane", "current"]:
            me = self.env.get("HC_TERMINAL_ID")
            if not me:
                raise HerdrError("no current pane (HC_TERMINAL_ID is not set)")
            sp, tb, t = self._find(terminal=me)
            return {"result": {"type": "pane_current", "pane": self._pane(sp, tb, t, self._status().get("focused_pane"))}}
        if a[:2] == ["agent", "list"]:
            agents = []
            for sp, tb, t in self._rows():
                if t.get("app") or t.get("status"):
                    agents.append({"pane_id": t["pane"], "tab_id": tb["id"], "workspace_id": sp["id"],
                                   "name": t.get("name"), "app": t.get("app"), "status": t.get("status")})
            return {"result": {"type": "agent_list", "agents": agents}}
        if a[:2] == ["pane", "process-info"]:
            sp, tb, t = self._find(pane_id=opt("--pane"))
            info = self._term(t["terminal"])
            fg = info.get("foreground") or {}
            procs = [{"pid": fg.get("pid"), "name": fg.get("name"), "argv0": (fg.get("argv") or [None])[0],
                      "argv": fg.get("argv") or []}] if fg else []
            return {"result": {"type": "pane_process_info", "process_info": {
                "pane_id": t["pane"], "shell_pid": info.get("pid"), "foreground_process_group_id": fg.get("pid"),
                "foreground_processes": procs}}}
        if a[:2] == ["tab", "rename"]:
            self._do("tab.rename", id=a[2], name=a[3])
            return self.call("tab", "get", a[2])
        if a[:2] == ["tab", "focus"]:
            self._do("tab.select", id=a[2])
            return {"result": {"type": "ok"}}
        if a[:2] == ["tab", "create"]:
            r = self._do("tab.new", space=opt("--workspace"), folder=opt("--cwd"), name=opt("--label"), focus="--focus" in a)
            return self._created(r)
        if a[:2] == ["workspace", "create"]:
            r = self._do("space.new", name=opt("--label"), folder=opt("--cwd"), focus="--focus" in a)
            return {"result": {"type": "workspace_created", "workspace": {"workspace_id": r["space"]}, **self._created(r)["result"]}}
        if a[:2] == ["pane", "run"]:
            _, _, t = self._find(pane_id=a[2])
            self._json([self.hc, "send", t["terminal"], a[3]])
            return {"result": {"type": "ok"}}
        if a[:2] == ["agent", "start"]:
            # agent start <title> --kind <k> --pane <p> -- <args...>: type the command into the
            # new tab's shell (Desktop has no agent-start verb; the tab was made by this skill).
            _, _, t = self._find(pane_id=opt("--pane"))
            rest = a[a.index("--") + 1:] if "--" in a else []
            self._json([self.hc, "send", t["terminal"], shlex.join([opt("--kind"), *rest])])
            return {"result": {"type": "ok"}}
        if a[:2] == ["pane", "move"]:
            return self._move(a)
        raise HerdrError(f"Herdr Desktop backend does not support: herdr {' '.join(a[:2])}")

    def _created(self, r: dict) -> dict:
        sp, tb, t = self._wait_for(lambda: self._find(terminal=r["terminal"]))
        return {"result": {"type": "tab_created", "tab": self._tab_row(sp, tb, sp["tabs"].index(tb) + 1),
                           "root_pane": self._pane(sp, tb, t, None, with_proc=False)}}

    def _wait_for(self, fn, attempts: int = 20):
        last = None
        for _ in range(attempts):
            try:
                got = fn()
                if got:
                    return got
            except HerdrError as e:
                last = e
            time.sleep(self.poll)
        raise HerdrError(f"Herdr Desktop did not settle: {last or 'timed out'}")

    def _move(self, a: list[str]) -> dict:
        pane_id = a[2]
        if "--new-tab" not in a:
            raise HerdrError("Herdr Desktop backend only moves a pane into a new tab")
        sp, tb, t = self._find(pane_id=pane_id)
        ws = a[a.index("--workspace") + 1] if "--workspace" in a else sp["id"]
        if ws != sp["id"]:
            raise HerdrError("Herdr Desktop backend never moves a pane to another space")
        if "/" in ws:
            raise HerdrError("Herdr Desktop backend does not move panes in another machine's space")
        label = a[a.index("--label") + 1] if "--label" in a else None
        term = t["terminal"]
        self._do("terminal.park", terminal=term)

        def parked():
            info = self._term(term)
            if info.get("state") != "live":
                raise HerdrError(f"terminal {term} is no longer live after park")
            return not info.get("keep") and not any(x["terminal"] == term for _, _, x in self._rows())
        new_tab = "tb" + uuid.uuid4().hex
        try:
            self._wait_for(parked)
            self._json([self.hc, "label", term, f"herdr.space={sp['id']}", f"herdr.tab={new_tab}"])
            sp2, tb2, t2 = self._wait_for(lambda: next(((s, b, x) for s, b, x in self._rows()
                                                        if x["terminal"] == term and b["id"] == new_tab), None))
        except HerdrError as e:
            raise HerdrError(f"move of {term} did not complete ({e}); {self._unpark(term, sp['id'], tb['id'])}") from e
        if label:
            self._do("tab.rename", id=new_tab, name=label)
            tb2 = dict(tb2, name=label)
        return {"result": {"type": "pane_move", "move_result": {
            "type": "pane_moved", "pane": self._pane(sp2, tb2, t2, None),
            "created_tab": self._tab_row(sp2, tb2, len(sp2.get("tabs", []))),
            "previous_pane_id": pane_id, "previous_tab_id": tb["id"], "previous_workspace_id": sp["id"]}}}

    def _unpark(self, term: str, space_id: str, tab_id: str) -> str:
        """After a failed move, put a parked terminal back on screen. Never kills or retries the move."""
        def shown():
            return next((b["id"] for _, b, x in self._rows() if x["terminal"] == term), None)
        try:
            if shown():
                return "it is still on screen"
            self._json([self.hc, "label", term, f"herdr.space={space_id}", f"herdr.tab={tab_id}"])
            try:
                return f"restored to tab {self._wait_for(shown, attempts=10)}"
            except HerdrError:
                self._do("terminal.keep", terminal=term, place="tab")
                return f"given a new tab in its space ({self._wait_for(shown, attempts=10)})"
        except HerdrError as e:
            return f"could NOT put it back on screen ({e}); it is still running: `hc attach {term}` or `herdr-app do terminal.keep --terminal {term}`"

    def read(self, pane_id: str, lines: int) -> str:
        _, _, t = self._find(pane_id=pane_id)
        cp = self._exec([self.hc, "read", t["terminal"], "--lines", str(lines)])
        if cp.returncode != 0:
            raise HerdrError(f"hc read {t['terminal']} failed: {(cp.stderr or '').strip()[:200]}")
        return cp.stdout


def _urgent(states: list) -> str:
    for s in ("blocked", "error", "done", "working", "idle"):
        if s in states:
            return "blocked" if s == "error" else s
    return "unknown"


# ---------------------------------------------------------------------- backend choice

def choose_backend(requested: str | None, env: dict | None = None) -> str:
    """``tui`` or ``desktop``. Explicit choice wins; else HERDR_ENV=1 (a Herdr TUI pane, even one
    running inside a Desktop terminal) → tui; else HC_TERMINAL_ID (a Desktop terminal) → desktop."""
    env = os.environ if env is None else env
    choice = (requested or env.get("HSM_BACKEND") or "auto").lower()
    if choice in ("tui", "desktop"):
        return choice
    if choice != "auto":
        raise ValueError(f"unknown backend {choice!r} (use auto, tui or desktop)")
    if env.get("HERDR_ENV") == "1":
        return "tui"
    if env.get("HC_TERMINAL_ID"):
        return "desktop"
    return "tui"


# ---------------------------------------------------------------------- pre-restart manifest

def prerestart_manifest(h: DesktopHerdr, out_dir: str, keep: int = 10) -> dict:
    """Record every Desktop space/tab/pane and each agent's resume id, before a restart.

    Read-only toward Herdr Desktop. Writes one 0600 JSON file in a 0700 directory and prunes
    only files this function wrote. Desktop's core keeps terminals while the window is closed;
    a terminal lost to a reboot comes back as the program's own resume command when it
    registered one (OSC 7577), else as a shell in its last folder. This manifest is the
    fallback: the exact ids for ``restore --select``.
    """
    import datetime as dt
    try:
        spaces = h._spaces()
    except (HerdrError, NoContext) as e:
        return {"ok": False, "app": "desktop", "error": f"Herdr Desktop not reachable: {e}"}
    rows, warnings = [], []
    for sp in spaces:
        for tb in sp.get("tabs", []):
            for t in tb.get("terminals", []):
                p = h._pane(sp, tb, t, None)
                info_keep = h._term(t["terminal"]).get("keep")
                row = {"space": sp.get("name"), "space_id": sp["id"], "machine": sp.get("machine"),
                       "tab": tb.get("name"), "tab_id": tb["id"], "terminal": t["terminal"], "cwd": p.get("foreground_cwd") or p.get("cwd"),
                       "agent": p.get("agent"), "status": p.get("agent_status"), "keep": bool(info_keep),
                       "session_id": (p.get("agent_session") or {}).get("value")}
                rows.append(row)
                where = f"{row['space']} / {row['tab']} ({row['terminal']})"
                if row["agent"] and row["status"] in ("working", "blocked"):
                    warnings.append(f"{where}: agent is {row['status']}; its in-flight turn will be lost")
                if row["agent"] == "claude" and not row["session_id"] and not row["machine"]:
                    warnings.append(f"{where}: Claude session id not found; note it before restarting")
                if not row["keep"]:
                    warnings.append(f"{where}: core keep is off; this terminal will not come back")
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    os.makedirs(out_dir, mode=0o700, exist_ok=True)
    os.chmod(out_dir, 0o700)
    path = os.path.join(out_dir, f"desktop-{stamp}.json")
    n = 1
    while os.path.exists(path):
        path = os.path.join(out_dir, f"desktop-{stamp}-{n}.json")
        n += 1
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump({"schema": "herdr-session-manager/desktop-prerestart/v1", "created": stamp, "panes": rows}, fh, indent=1)
    mine = sorted(glob.glob(os.path.join(out_dir, "desktop-*.json")))
    for old in mine[:-max(1, keep)]:
        os.remove(old)
    agents = [r for r in rows if r["agent"]]
    return {"ok": True, "app": "desktop", "manifest": path, "spaces": len(spaces), "panes": len(rows),
            "agents": len(agents), "resumable": [f"{r['agent']}:{r['session_id']}" for r in agents if r["session_id"]],
            "warnings": warnings}


def render_prerestart(r: dict) -> str:
    if not r.get("ok"):
        return f"Herdr Desktop — no manifest: {r.get('error')}"
    lines = [f"Herdr Desktop — manifest saved: {r['manifest']}",
             f"  {r['spaces']} spaces, {r['panes']} panes, {r['agents']} agents."]
    if r["resumable"]:
        lines.append("  Resume ids (for `restore --select`, if an agent does not come back by itself):")
        lines += [f"    {x}" for x in r["resumable"]]
    lines += [f"  ⚠ {w}" for w in r["warnings"]]
    lines.append("  Desktop keeps terminals running while its window is closed. After a reboot, kept "
                 "terminals return as their program's own resume command when it registered one, else as a "
                 "shell in the same folder; restore anything missing from the ids above.")
    return "\n".join(lines)
