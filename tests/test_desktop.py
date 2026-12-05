"""Herdr Desktop backend: translation to the engine's shapes, and the verified move sequence.

A fake ``herdr-app`` / ``hc`` keeps an in-memory Desktop world. Shapes mirror what
herdr-app 0.1.20 and hc 0.1.23 print.
"""
import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import desktop as dk  # noqa: E402
import inventory as inv  # noqa: E402
from errors import HerdrError, NoContext  # noqa: E402

SID = "00000000-0000-4000-8000-0000000000d1"


class FakeDesktop:
    """``herdr-app ls/status/do`` and ``hc get/read/send/label`` over one in-memory world."""

    def __init__(self, sessions_dir):
        self.calls = []
        self.focused_pane = "pA"
        self.spaces = [{
            "id": "spONE", "name": "DEMO SPACE", "folder": "/repo", "machine": None, "active": True,
            "tabs": [{"id": "tb1", "name": "WORK", "active": True, "settled": False, "terminals": [
                {"terminal": "t1", "pane": "pA", "status": None, "app": None, "name": None, "sub_agents": []},
                {"terminal": "t2", "pane": "pB", "status": "idle", "app": "claude-code", "name": None, "sub_agents": []}]}]}]
        self.terms = {
            "t1": {"address": "t1", "pid": 100, "cwd": "/repo", "keep": True, "state": "live", "title": "",
                   "foreground": {"argv": ["/bin/zsh", "-l"], "cwd": "/repo", "name": "zsh", "pid": 100},
                   "status": None, "labels": {"herdr.space": "spONE", "herdr.tab": "tb1"}},
            "t2": {"address": "t2", "pid": 200, "cwd": "/repo", "keep": True, "state": "live", "title": "Fix the login bug",
                   "foreground": {"argv": ["claude"], "cwd": "/repo", "name": "claude", "pid": 201},
                   "status": {"app": "claude-code", "state": "idle"}, "labels": {"herdr.space": "spONE", "herdr.tab": "tb1"}},
        }
        self.parked = {}
        self.park_pending = 0           # polls before a park settles (it acknowledges with pending: true)
        self.refuse_adoption = False
        self.sent = []
        Path(sessions_dir, "201.json").write_text(json.dumps({"pid": 201, "sessionId": SID}))
        Path(sessions_dir, "201.abc.key").write_text("never read")

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        prog, rest = os.path.basename(argv[0]), argv[1:]
        try:
            out = self._app(rest) if prog == "herdr-app" else self._hc(rest)
        except KeyError as e:
            return subprocess.CompletedProcess(argv, 1, json.dumps({"error": f"no such {e}"}), "")
        return subprocess.CompletedProcess(argv, 0, out if isinstance(out, str) else json.dumps(out), "")

    def _settle(self):
        if self.park_pending:
            self.park_pending -= 1
            return
        for term, (sp, tb) in list(self.parked.items()):
            if sp is None:
                continue
            self._tab(tb)["terminals"] = [t for t in self._tab(tb)["terminals"] if t["terminal"] != term]
            self.parked[term] = (None, None)
            self.terms[term]["keep"] = False

    def _tab(self, tid):
        for sp in self.spaces:
            for tb in sp["tabs"]:
                if tb["id"] == tid:
                    return tb
        raise KeyError(tid)

    def _app(self, rest):
        if rest == ["ls"]:
            self._settle()
            return {"spaces": copy.deepcopy(self.spaces), "recent": []}
        if rest == ["status"]:
            return {"space": "spONE", "focused_pane": self.focused_pane, "errors": []}
        assert rest[0] == "do", rest
        cmd, args = rest[1], dict(zip(rest[2::2], rest[3::2]))
        if cmd == "tab.rename":
            self._tab(args["--id"])["name"] = args["--name"]
            return {"ok": True}
        if cmd == "terminal.park":
            term = args["--terminal"]
            sp, tb = next((s, b) for s in self.spaces for b in s["tabs"] for t in b["terminals"] if t["terminal"] == term)
            self.parked[term] = (sp["id"], tb["id"])
            return {"pending": True, "terminal": term}
        if cmd == "tab.new":
            n = len(self.terms) + 1
            term, pane, tid = f"t{n}", f"pnew{n}", f"tbnew{n}"
            sp = next(s for s in self.spaces if s["id"] == args["--space"])
            sp["tabs"].append({"id": tid, "name": args.get("--name") or str(len(sp["tabs"]) + 1), "active": False,
                               "settled": False, "terminals": [{"terminal": term, "pane": pane, "status": None, "app": None, "name": None}]})
            self.terms[term] = {"address": term, "pid": 900 + n, "cwd": args["--folder"], "keep": True, "state": "live", "title": "",
                                "foreground": {"argv": ["/bin/zsh"], "cwd": args["--folder"], "name": "zsh", "pid": 900 + n}, "status": None}
            return {"space": sp["id"], "tab": tid, "terminal": term}
        if cmd == "terminal.keep":
            term = args["--terminal"]
            sp = self.spaces[0]
            sp["tabs"].append({"id": "tbkept", "name": "kept", "active": False, "settled": False,
                               "terminals": [{"terminal": term, "pane": f"pk{term}", "status": None, "app": None, "name": None}]})
            self.parked.pop(term, None)
            self.terms[term]["keep"] = True
            return {"pane": f"pk{term}"}
        if cmd == "tab.select":
            return {"ok": True}
        raise AssertionError(f"unexpected herdr-app do {cmd}")

    def _hc(self, rest):
        if rest[0] == "get":
            self._settle()
            return self.terms[rest[1]]
        if rest[0] == "read":
            return "line one\nline two\n"
        if rest[0] == "send":
            self.sent.append((rest[1], rest[2]))
            return {"started": None}
        if rest[0] == "label":
            term = rest[1]
            labels = dict(kv.split("=", 1) for kv in rest[2:])
            self.terms[term].setdefault("labels", {}).update(labels)
            if self.parked.get(term) == (None, None) and not self.refuse_adoption:   # only a pane-less terminal is adopted
                sp = next(s for s in self.spaces if s["id"] == labels["herdr.space"])
                sp["tabs"].append({"id": labels["herdr.tab"], "name": str(len(sp["tabs"]) + 1), "active": False, "settled": False,
                                   "terminals": [{"terminal": term, "pane": f"adopt:p:{term}", "status": None, "app": None, "name": None}]})
                self.terms[term]["keep"] = True
                del self.parked[term]
            return {}
        raise AssertionError(f"unexpected hc {rest}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeDesktop(self.tmp.name)
        self.h = dk.DesktopHerdr(runner=self.fake, env={"HC_TERMINAL_ID": "t1", "HC_SCOPE": "s"},
                                 sessions_dir=self.tmp.name, poll=0)

    def tearDown(self):
        self.tmp.cleanup()


class ShapeTests(Base):
    def test_workspaces_tabs_panes(self):
        ws = self.h.call("workspace", "list")["result"]["workspaces"]
        self.assertEqual([(w["workspace_id"], w["label"], w["focused"], w["pane_count"]) for w in ws], [("spONE", "DEMO SPACE", True, 2)])
        tabs = self.h.call("tab", "list", "--workspace", "spONE")["result"]["tabs"]
        self.assertEqual((tabs[0]["tab_id"], tabs[0]["label"], tabs[0]["agent_status"]), ("tb1", "WORK", "idle"))
        panes = {p["terminal_id"]: p for p in self.h.call("pane", "list", "--workspace", "spONE")["result"]["panes"]}
        self.assertIsNone(panes["t1"]["agent"])
        self.assertTrue(panes["t1"]["focused"])
        agent = panes["t2"]
        self.assertEqual((agent["agent"], agent["agent_status"], agent["terminal_title_stripped"]), ("claude", "idle", "Fix the login bug"))
        self.assertEqual(agent["agent_session"], {"value": SID})

    def test_current_pane_is_hc_terminal_id(self):
        self.assertEqual(self.h.call("pane", "current", "--current")["result"]["pane"]["pane_id"], "pA")
        self.h.env.pop("HC_TERMINAL_ID")
        with self.assertRaises(HerdrError):
            self.h.call("pane", "current", "--current")

    def test_process_info_and_read(self):
        info = self.h.call("pane", "process-info", "--pane", "pB")["result"]["process_info"]
        self.assertEqual((info["shell_pid"], info["foreground_processes"][0]["name"]), (200, "claude"))
        self.assertIn("line two", self.h.read("pB", 5))
        self.assertIn(["hc", "read", "t2", "--lines", "5"], self.fake.calls)

    def test_rename_goes_through_tab_rename(self):
        got = self.h.call("tab", "rename", "tb1", "LOGIN FIX")["result"]["tab"]["label"]
        self.assertEqual(got, "LOGIN FIX")
        self.assertIn(["herdr-app", "do", "tab.rename", "--id", "tb1", "--name", "LOGIN FIX"], self.fake.calls)

    def test_unsupported_command_is_an_error_not_a_guess(self):
        with self.assertRaises(HerdrError):
            self.h.call("pane", "close", "pA")

    def test_missing_binary_is_no_context(self):
        def missing(argv, timeout):
            raise FileNotFoundError(argv[0])
        with self.assertRaises(NoContext):
            dk.DesktopHerdr(runner=missing, env={}).call("workspace", "list")


class MoveTests(Base):
    def test_move_parks_waits_then_adopts_into_a_new_tab(self):
        self.fake.park_pending = 2
        mr = self.h.call("pane", "move", "pB", "--new-tab", "--workspace", "spONE", "--label", "LOGIN FIX", "--no-focus")["result"]["move_result"]
        self.assertEqual(mr["pane"]["terminal_id"], "t2")
        self.assertEqual(mr["pane"]["workspace_id"], "spONE")
        self.assertNotEqual(mr["pane"]["tab_id"], "tb1")
        self.assertEqual(mr["created_tab"]["label"], "LOGIN FIX")
        self.assertEqual(mr["previous_tab_id"], "tb1")
        self.assertTrue(self.fake.terms["t2"]["keep"])
        cmds = [c[2] if c[:2] == ["herdr-app", "do"] else c[1] for c in self.fake.calls if c[1] in ("do", "label")]
        self.assertEqual(cmds, ["terminal.park", "label", "tab.rename"])

    def test_failed_adoption_puts_the_terminal_back_on_screen(self):
        self.fake.refuse_adoption = True
        with self.assertRaises(HerdrError) as cm:
            self.h.call("pane", "move", "pB", "--new-tab", "--workspace", "spONE", "--label", "X", "--no-focus")
        self.assertIn("given a new tab", str(cm.exception))
        self.assertTrue(any(t["terminal"] == "t2" for tb in self.fake.spaces[0]["tabs"] for t in tb["terminals"]))
        self.assertTrue(self.fake.terms["t2"]["keep"])

    def test_move_refuses_another_space(self):
        with self.assertRaises(HerdrError):
            self.h.call("pane", "move", "pB", "--new-tab", "--workspace", "spOTHER", "--label", "X", "--no-focus")
        self.assertFalse(any(c[1] == "do" for c in self.fake.calls))

    def test_organize_end_to_end_keeps_process_and_session(self):
        ctx = inv.verify_context(self.h)
        before = inv.inventory_l1(self.h, ctx)
        plan = inv.plan_organize(before)
        res = inv.apply_organize(self.h, ctx, plan, None)
        self.assertEqual(res["moved"], 1, res)
        self.assertTrue(res["checks"]["process_continuity"], res["checks"])
        self.assertTrue(res["checks"]["one_pane_per_tab"])


class ContextTests(Base):
    def test_verify_context_uses_hc_terminal_id(self):
        ctx = inv.verify_context(self.h)
        self.assertEqual((ctx["self_pane"], ctx["workspace_id"]), ("pA", "spONE"))
        self.h.env.pop("HC_TERMINAL_ID")
        with self.assertRaises(NoContext):
            inv.verify_context(self.h)

    def test_list_renders(self):
        ctx = inv.verify_context(self.h)
        text = inv.render_list(inv.inventory_l1(self.h, ctx))
        self.assertIn("Fix the login bug", text)

    def test_terminal_running_the_herdr_terminal_app_is_named_as_such(self):
        self.fake.terms["t1"]["foreground"] = {"argv": ["herdr"], "cwd": "/repo", "name": "herdr", "pid": 101}
        ctx = inv.verify_context(self.h)
        inv_ = inv.inventory_l1(self.h, ctx)
        row = next(s for s in inv_["workspaces"][0]["sessions"] if s["pane"] == "t1")
        self.assertTrue(row["nested_herdr"])
        self.assertEqual(inv.state_word(row), "Herdr terminal app")
        self.assertIn("ask from a pane inside it", inv.render_list(inv_))

    def test_choose_backend(self):
        self.assertEqual(dk.choose_backend(None, {"HERDR_ENV": "1", "HC_TERMINAL_ID": "t1"}), "tui")   # TUI inside Desktop
        self.assertEqual(dk.choose_backend(None, {"HC_TERMINAL_ID": "t1"}), "desktop")
        self.assertEqual(dk.choose_backend(None, {}), "tui")
        self.assertEqual(dk.choose_backend(None, {"HSM_BACKEND": "desktop"}), "desktop")
        self.assertEqual(dk.choose_backend("tui", {"HC_TERMINAL_ID": "t1"}), "tui")
        with self.assertRaises(ValueError):
            dk.choose_backend("both", {})

    def test_tui_only_modes_refuse_under_desktop(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = inv.main(["--backend", "desktop", "diagnose-context"])
        self.assertEqual(code, inv.EXIT_NO_CONTEXT)
        self.assertEqual(json.loads(out.getvalue())["error_code"], "unsupported_backend")


class RecoveryTests(Base):
    def test_tab_create_and_agent_start_type_into_the_new_shell(self):
        r = self.h.call("tab", "create", "--workspace", "spONE", "--cwd", "/repo", "--label", "RESUMED", "--no-focus")["result"]
        pane = r["root_pane"]["pane_id"]
        self.assertEqual(r["tab"]["label"], "RESUMED")
        self.h.call("agent", "start", "RESUMED", "--kind", "claude", "--pane", pane, "--", "--resume", SID)
        self.assertEqual(self.fake.sent, [(r["root_pane"]["terminal_id"], f"claude --resume {SID}")])


class PreRestartTests(Base):
    def test_manifest_is_private_and_lists_resume_ids(self):
        out = Path(self.tmp.name, "mf")
        r = dk.prerestart_manifest(self.h, str(out), keep=2)
        self.assertTrue(r["ok"])
        self.assertEqual(r["resumable"], [f"claude:{SID}"])
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(Path(r["manifest"]).stat().st_mode), 0o600)
        data = json.loads(Path(r["manifest"]).read_text())
        self.assertEqual({p["terminal"] for p in data["panes"]}, {"t1", "t2"})
        for _ in range(3):
            dk.prerestart_manifest(self.h, str(out), keep=2)
        self.assertEqual(len(list(out.glob("desktop-*.json"))), 2)
        self.assertIn("Resume ids", dk.render_prerestart(r))

    def test_warns_on_busy_agent_and_keep_off(self):
        self.fake.terms["t2"]["status"]["state"] = "working"
        self.fake.terms["t1"]["keep"] = False
        r = dk.prerestart_manifest(self.h, str(Path(self.tmp.name, "mf")))
        self.assertTrue(any("working" in w for w in r["warnings"]))
        self.assertTrue(any("keep is off" in w for w in r["warnings"]))

    def test_unreachable_desktop_is_reported_not_raised(self):
        def down(argv, timeout):
            return subprocess.CompletedProcess(argv, 1, "", "herdr-app is not running")
        r = dk.prerestart_manifest(dk.DesktopHerdr(runner=down, env={}), str(Path(self.tmp.name, "mf")))
        self.assertFalse(r["ok"])
        self.assertFalse(Path(self.tmp.name, "mf").exists())


if __name__ == "__main__":
    unittest.main()
